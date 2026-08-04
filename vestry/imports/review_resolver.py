"""User-triggered, non-mutating resolutions for selected CSV Review rows."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel

from vestry.imports.analysis import CsvImportAnalysisContext
from vestry.imports.contracts import (
    MAX_CSV_REVIEW_RESOLUTION_ROWS,
    CsvImportRow,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
)
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.recurring import (
    recurring_candidate_entries,
    recurring_review_confirmed_fields,
    recurring_review_is_complete,
    suggested_recurring_review,
    with_recurring_review,
)
from vestry.imports.review_resolution_agent import (
    CSV_RESOLUTION_AGENT_PROMPT_VERSION,
    ConfiguredCsvResolutionRuntime,
    CsvResolutionAgentDecision,
    CsvResolutionCoordinator,
    CsvResolutionRuntime,
)
from vestry.imports.row_readiness import compute_row_readiness


class ReviewResolutionCapacityError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionResult:
    items: tuple[CsvReviewResolutionItem, ...]
    row_statuses: dict[str, str]
    trajectory: tuple[dict[str, Any], ...]
    prompt_version: str = CSV_RESOLUTION_AGENT_PROMPT_VERSION

    def __iter__(self):
        # Preserve the established two-value resolver contract for callers that
        # do not need the audit trajectory.
        yield self.items
        yield self.row_statuses


def row_basis_fingerprint(row: CsvImportRow) -> str:
    payload = {
        "row_id": str(row.id),
        "decision": row.decision,
        "normalized": row.normalized_data,
        "issues": list(row.issues),
        "relationship": row.relationship,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _category_catalog(
    context: CsvImportAnalysisContext,
) -> tuple[list[list[str]], dict[str, Any]]:
    by_id = {item.category_id: item for item in context.categories}
    parent_ids = {item.parent_id for item in context.categories if item.parent_id}
    leaves = [item for item in context.categories if item.category_id not in parent_ids]

    def path_for(category_id: str) -> str:
        names: list[str] = []
        current = by_id.get(category_id)
        visited: set[str] = set()
        while current is not None and current.category_id not in visited:
            visited.add(current.category_id)
            names.append(current.name)
            current = by_id.get(current.parent_id or "")
        return " / ".join(reversed(names))

    aliases: dict[str, Any] = {}
    catalog: list[list[str]] = []
    for index, category in enumerate(sorted(leaves, key=lambda item: item.category_id)):
        alias = f"c{index}"
        aliases[alias] = category
        catalog.append([alias, path_for(category.category_id), category.category_type])
    return catalog, aliases


def _mapped_source_value(
    row: CsvImportRow,
    mapping: Mapping[str, Any] | None,
    canonical_field: str,
) -> str | None:
    if not isinstance(mapping, Mapping):
        return None
    fields = mapping.get("fields")
    if not isinstance(fields, Sequence) or isinstance(fields, (str, bytes)):
        return None
    for field in fields:
        if not isinstance(field, Mapping):
            continue
        if str(field.get("canonical_field") or "") != canonical_field:
            continue
        columns = field.get("source_columns")
        if not isinstance(columns, Sequence) or isinstance(columns, (str, bytes)):
            continue
        for column in columns:
            value = row.raw_data.get(str(column))
            normalized = str(value or "").strip()
            if normalized:
                return normalized
    return None


def _mapped_source_evidence(
    row: CsvImportRow,
    mapping: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Return only source values needed to resolve direction and amount.

    The resolver must not receive the arbitrary raw row as prompt context. This
    projection records the active mapping column and its source value so the
    model can reason from the same evidence as deterministic normalization.
    """

    if not isinstance(mapping, Mapping):
        return {}
    evidence: dict[str, Any] = {}
    fields = mapping.get("fields")
    if isinstance(fields, Sequence) and not isinstance(fields, (str, bytes)):
        allowed_fields = {
            "amount",
            "debit_amount",
            "credit_amount",
            "transaction_type",
        }
        for field in fields:
            if not isinstance(field, Mapping):
                continue
            canonical = str(field.get("canonical_field") or "")
            if canonical not in allowed_fields:
                continue
            columns = field.get("source_columns")
            if not isinstance(columns, Sequence) or isinstance(columns, (str, bytes)):
                continue
            sources = []
            for column in columns:
                column_name = str(column)
                value = row.raw_data.get(column_name)
                normalized = str(value or "").strip()
                if normalized:
                    sources.append({"column": column_name, "value": normalized})
            if sources:
                evidence[canonical] = {
                    "sources": sources,
                    "strategy": str(field.get("strategy") or "identity"),
                }

    direction = mapping.get("direction")
    if isinstance(direction, Mapping):
        column = str(direction.get("column") or "").strip()
        source_value = str(row.raw_data.get(column) or "").strip() if column else ""
        if source_value:
            values = direction.get("values")
            mapped_value = (
                values.get(source_value) if isinstance(values, Mapping) else None
            )
            evidence["direction"] = {
                "column": column,
                "value": source_value,
                "mapped_value": str(mapped_value) if mapped_value is not None else None,
                "amount_sign": str(direction.get("amount_sign") or ""),
            }
    return evidence


def _current_category_summary(row: CsvImportRow) -> dict[str, Any] | None:
    category = row.normalized_data.get("category")
    if not isinstance(category, Mapping):
        return None
    summary: dict[str, Any] = {}
    for key in ("id", "name", "path", "source_value", "type"):
        value = category.get(key)
        if value is not None and value != "":
            summary[key] = value
    return summary


def _row_category_match_hints(
    row: CsvImportRow,
    *,
    mapping: Mapping[str, Any] | None,
    category_matches: Sequence[Mapping[str, Any]],
    category_aliases: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Expose upstream category evidence without allowing arbitrary ids."""

    alias_by_category_id = {
        str(category.category_id): alias for alias, category in category_aliases.items()
    }
    current = row.normalized_data.get("category")
    current_id = str(current.get("id") or "") if isinstance(current, Mapping) else ""
    current_name = (
        str(current.get("name") or "").strip().casefold()
        if isinstance(current, Mapping)
        else ""
    )
    source_values = {
        value
        for value in (
            _mapped_source_value(row, mapping, "category"),
            str(current.get("source_value") or "").strip()
            if isinstance(current, Mapping)
            else None,
        )
        if value
    }
    for match in category_matches:
        match_id = str(match.get("entity_id") or "")
        match_name = str(match.get("entity_name") or "").strip().casefold()
        if (current_id and match_id == current_id) or (
            current_name and match_name == current_name
        ):
            source_value = str(match.get("source_value") or "").strip()
            if source_value:
                source_values.add(source_value)

    hints: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for match in category_matches:
        source_value = str(match.get("source_value") or "").strip()
        if not source_value or source_value not in source_values:
            continue
        category_id = str(match.get("entity_id") or "")
        category_alias = alias_by_category_id.get(category_id)
        if category_alias is None:
            continue
        category = category_aliases[category_alias]
        key = (source_value, category_alias)
        if key in seen:
            continue
        seen.add(key)
        hints.append(
            {
                "source": source_value,
                "category": category_alias,
                "type": category.category_type,
                "confidence": match.get("confidence"),
                "matched_via": match.get("matched_via"),
            }
        )
    return sorted(
        hints,
        key=lambda hint: (
            str(hint["source"]).casefold(),
            str(hint["type"]),
            str(hint["category"]),
        ),
    )


def _account_catalog(
    context: CsvImportAnalysisContext,
) -> tuple[list[list[str]], dict[str, Any]]:
    aliases: dict[str, Any] = {}
    catalog: list[list[str]] = []
    for index, account in enumerate(
        sorted(context.accounts, key=lambda item: item.account_id)
    ):
        alias = f"a{index}"
        aliases[alias] = account
        catalog.append([alias, account.name, account.currency])
    return catalog, aliases


def _confirmed_source_currency(
    row: CsvImportRow,
    *,
    context: CsvImportAnalysisContext,
    account_matches: Sequence[dict[str, Any]],
) -> str | None:
    account = row.normalized_data.get("account")
    if not isinstance(account, Mapping):
        return None
    account_id = str(account.get("id") or "").strip()
    if not account_id:
        return None
    existing = next(
        (item for item in context.accounts if item.account_id == account_id),
        None,
    )
    if existing is not None:
        return existing.currency.upper()
    for match in account_matches:
        if str(match.get("entity_id") or "").strip() != account_id:
            continue
        currency = str(match.get("currency") or "").strip().upper()
        if len(currency) == 3:
            return currency
    snapshot = str(account.get("currency") or "").strip().upper()
    return snapshot if len(snapshot) == 3 else None


def _checklist_state(
    row: CsvImportRow,
    *,
    account_matches: Sequence[dict[str, Any]],
) -> dict[str, bool]:
    readiness = compute_row_readiness(
        row,
        account_matches=list(account_matches),
    )
    return {str(item["id"]): bool(item["done"]) for item in readiness["checklist"]}


def _pending_recurring_entry_for_row(
    row: CsvImportRow,
    mapping: Mapping[str, Any] | None,
) -> tuple[str, Mapping[str, Any] | None] | None:
    if not isinstance(mapping, Mapping):
        return None
    for candidate_id, _kind, candidate, review in recurring_candidate_entries(mapping):
        if recurring_review_is_complete(review):
            continue
        row_numbers: list[int] = []
        for value in candidate.get("row_indexes", []):
            try:
                row_number = int(value) + 1
            except (TypeError, ValueError):
                continue
            if row_number > 0 and row_number not in row_numbers:
                row_numbers.append(row_number)
        if row_numbers and row_numbers[0] == row.row_number:
            return candidate_id, review
    return None


def _row_review_complete(
    row: CsvImportRow,
    *,
    mapping: Mapping[str, Any] | None,
    account_matches: Sequence[dict[str, Any]],
) -> bool:
    readiness = compute_row_readiness(
        row,
        account_matches=list(account_matches),
    )
    return (
        readiness["complete"] and _pending_recurring_entry_for_row(row, mapping) is None
    )


def _final_row_statuses(
    rows: Sequence[CsvImportRow],
    items: Sequence[CsvReviewResolutionItem],
    *,
    mapping: Mapping[str, Any] | None,
    account_matches: Sequence[dict[str, Any]],
) -> dict[str, str]:
    """Project proposals through reconcile before calling a row resolved.

    Checklist ids are intentionally coarse: several independent FX issues all
    roll up to ``fx``. Merely seeing one proposal for that id can therefore
    produce a false green state while another FX blocker remains. The resolver
    status must match what accepting the proposals would actually do.
    """

    rows_by_id = {row.id: row for row in rows}
    items_by_row: dict[uuid.UUID, list[CsvReviewResolutionItem]] = {}
    for item in items:
        row = rows_by_id.get(item.row_id)
        if (
            row is not None
            and item.status is CsvReviewResolutionItemStatus.RESOLVED
            and item.basis_fingerprint == row_basis_fingerprint(row)
        ):
            items_by_row.setdefault(item.row_id, []).append(item)

    statuses: dict[str, str] = {}
    field_order = {
        "currency": 0,
        "transaction_type": 0,
        "category": 1,
        "counter_account": 1,
        "settlement_confirmation": 2,
    }
    for row in rows:
        row_items = items_by_row.get(row.id, [])
        if not row_items:
            statuses[str(row.id)] = "needs_user"
            continue

        projected = row
        projected_mapping: Mapping[str, Any] = dict(mapping or {})
        for item in sorted(
            row_items,
            key=lambda value: (field_order.get(value.field, 99), str(value.id)),
        ):
            data = dict(projected.normalized_data)
            if item.field == "recurring_review":
                try:
                    projected_mapping = with_recurring_review(
                        projected_mapping,
                        candidate_id=str(item.proposed_value.get("candidate_id") or ""),
                        classification=str(
                            item.proposed_value.get("classification") or ""
                        ),
                        details=(
                            item.proposed_value.get("details")
                            if isinstance(item.proposed_value.get("details"), Mapping)
                            else {}
                        ),
                        confirmed_fields=(
                            item.proposed_value.get("confirmed_fields")
                            if isinstance(
                                item.proposed_value.get("confirmed_fields"), list
                            )
                            else []
                        ),
                    )
                except ValueError:
                    continue
            elif item.field == "currency":
                value = str(item.proposed_value.get("value") or "").upper()
                if len(value) == 3:
                    data["currency"] = value
                    data["currency_confirmed"] = True
            elif item.field == "transaction_type":
                value = str(item.proposed_value.get("value") or "")
                if value not in {"expense", "income", "transfer"}:
                    continue
                data["transaction_type"] = value
                amount = data.get("amount")
                if isinstance(amount, (int, float)) and not isinstance(amount, bool):
                    data["amount"] = abs(float(amount))
                if value == "transfer":
                    data.pop("category", None)
                else:
                    data.pop("counter_account", None)
                    category = data.get("category")
                    if isinstance(category, Mapping) and category.get("type") not in {
                        None,
                        "",
                        value,
                    }:
                        data.pop("category", None)
            elif item.field in {"category", "counter_account"}:
                data[item.field] = dict(item.proposed_value)
            elif (
                item.field == "settlement_confirmation"
                and item.proposed_value.get("confirmed") is True
            ):
                data["settlement_confirmed"] = True
            projected = replace(projected, normalized_data=data)

        projected = reconcile_row_issues(
            projected,
            account_matches=tuple(account_matches),
        )
        statuses[str(row.id)] = (
            "ready"
            if _row_review_complete(
                projected,
                mapping=projected_mapping,
                account_matches=account_matches,
            )
            else "needs_user"
        )
    return statuses


def _row_text(row: CsvImportRow) -> str:
    description = str(row.normalized_data.get("description") or "").strip()
    if description:
        return description
    return " ".join(
        str(value).strip() for value in row.raw_data.values() if str(value).strip()
    )[:500]


def _new_item(
    *,
    run_id: uuid.UUID,
    session_id: uuid.UUID,
    row: CsvImportRow,
    checklist_id: str,
    field: str,
    proposed_value: dict[str, Any],
    source: str,
    confidence: float | None,
    evidence: str | None,
) -> CsvReviewResolutionItem:
    now = datetime.now(timezone.utc)
    relationship = row.relationship if isinstance(row.relationship, Mapping) else {}
    atomic_group = relationship.get("group_id") or relationship.get("atomic_group_id")
    if not atomic_group:
        related_numbers = sorted(
            {
                row.row_number,
                *(
                    int(value)
                    for value in relationship.get("related_row_numbers") or []
                    if isinstance(value, int)
                ),
            }
        )
        if len(related_numbers) > 1:
            atomic_group = "transfer-rows:" + ":".join(map(str, related_numbers))
    return CsvReviewResolutionItem(
        # One run owns at most one accepted proposal for a row/checklist/field.
        # A deterministic id makes provider retries and worker redelivery
        # idempotent at the persistence boundary as well as in memory.
        id=uuid.uuid5(run_id, f"{row.id}:{checklist_id}:{field}"),
        run_id=run_id,
        session_id=session_id,
        row_id=row.id,
        checklist_id=checklist_id,
        field=field,
        proposed_value=proposed_value,
        source=source,
        confidence=confidence,
        evidence=evidence,
        basis_fingerprint=row_basis_fingerprint(row),
        atomic_group_id=str(atomic_group) if atomic_group else None,
        status=CsvReviewResolutionItemStatus.RESOLVED,
        created_at=now,
        updated_at=now,
    )


def _decision_values(
    decision: CsvResolutionAgentDecision | Mapping[str, Any],
) -> dict[str, Any]:
    if isinstance(decision, BaseModel):
        return decision.model_dump()
    return dict(decision)


def _validate_resolution_decision(
    *,
    row: CsvImportRow,
    decision: CsvResolutionAgentDecision | Mapping[str, Any],
    requested: tuple[bool, bool, bool],
    category_aliases: Mapping[str, Any],
    account_aliases: Mapping[str, Any],
) -> dict[str, Any]:
    values = _decision_values(decision)
    needs_type, needs_category, needs_destination = requested
    errors: list[str] = []
    current_type = str(row.normalized_data.get("transaction_type") or "")
    proposed_type = str(values.get("transaction_type") or "")
    resolved_type = proposed_type if needs_type else current_type
    if needs_type and proposed_type not in {"expense", "income", "transfer"}:
        errors.append("transaction_type_not_resolved")

    category_alias = str(values.get("category") or "")
    if needs_category and resolved_type != "transfer":
        category = category_aliases.get(category_alias)
        if category is None:
            errors.append("category_candidate_not_resolved")
        elif category.category_type != resolved_type:
            errors.append("category_type_mismatch")

    destination_alias = str(values.get("destination_account") or "")
    if needs_destination:
        destination = account_aliases.get(destination_alias)
        source_account = row.normalized_data.get("account")
        source_id = (
            str(source_account.get("id") or "")
            if isinstance(source_account, Mapping)
            else ""
        )
        if destination is None:
            errors.append("destination_account_not_resolved")
        elif destination.account_id == source_id:
            errors.append("destination_matches_source_account")
    return {"valid": not errors, "errors": errors}


def _items_for_resolution_decision(
    *,
    run_id: uuid.UUID,
    session_id: uuid.UUID,
    row: CsvImportRow,
    decision: CsvResolutionAgentDecision | Mapping[str, Any],
    requested: tuple[bool, bool, bool],
    category_aliases: Mapping[str, Any],
    account_aliases: Mapping[str, Any],
    source: str,
    provider: str,
) -> tuple[CsvReviewResolutionItem, ...]:
    values = _decision_values(decision)
    confidence = float(values.get("confidence") or 0.0)
    needs_type, needs_category, needs_destination = requested
    current_type = str(row.normalized_data.get("transaction_type") or "")
    resolved_type = (
        str(values.get("transaction_type") or "") if needs_type else current_type
    )
    output: list[CsvReviewResolutionItem] = []
    if needs_type:
        output.append(
            _new_item(
                run_id=run_id,
                session_id=session_id,
                row=row,
                checklist_id="type",
                field="transaction_type",
                proposed_value={"value": resolved_type},
                source=source,
                confidence=confidence,
                evidence=(
                    f"{provider} selected one allowed transaction type from "
                    "mapped row evidence."
                ),
            )
        )
    if needs_category and resolved_type != "transfer":
        category = category_aliases[str(values.get("category") or "")]
        output.append(
            _new_item(
                run_id=run_id,
                session_id=session_id,
                row=row,
                checklist_id="category",
                field="category",
                proposed_value={
                    "id": category.category_id,
                    "name": category.name,
                    "type": category.category_type,
                },
                source=source,
                confidence=confidence,
                evidence=f"{provider} selected one confirmed leaf category.",
            )
        )
    if needs_destination:
        destination = account_aliases[str(values.get("destination_account") or "")]
        output.append(
            _new_item(
                run_id=run_id,
                session_id=session_id,
                row=row,
                checklist_id="destination",
                field="counter_account",
                proposed_value={
                    "id": destination.account_id,
                    "name": destination.name,
                    "currency": destination.currency,
                },
                source=source,
                confidence=confidence,
                evidence=f"{provider} selected one existing destination account.",
            )
        )
        source_currency = str(row.normalized_data.get("currency") or "").upper()
        if destination.currency.upper() == source_currency:
            output.append(
                _new_item(
                    run_id=run_id,
                    session_id=session_id,
                    row=row,
                    checklist_id="fx",
                    field="settlement_confirmation",
                    proposed_value={"confirmed": True},
                    source="deterministic",
                    confidence=1.0,
                    evidence=(
                        "The selected destination account uses the source "
                        "currency, so the received amount equals the source amount."
                    ),
                )
            )
    return tuple(output)


def _transfer_group_observations(
    *,
    alias_to_row: Mapping[str, CsvImportRow],
) -> dict[str, tuple[dict[str, Any], ...]]:
    alias_by_number = {row.row_number: alias for alias, row in alias_to_row.items()}
    output: dict[str, tuple[dict[str, Any], ...]] = {}
    for alias, row in alias_to_row.items():
        relationship = row.relationship if isinstance(row.relationship, Mapping) else {}
        related_aliases = [
            alias_by_number[value]
            for value in relationship.get("related_row_numbers") or []
            if isinstance(value, int) and value in alias_by_number
        ]
        members = []
        for member_alias in (alias, *related_aliases):
            member = alias_to_row[member_alias]
            account = member.normalized_data.get("account")
            members.append(
                {
                    "row": member_alias,
                    "row_number": member.row_number,
                    "account_id": (
                        str(account.get("id") or "")
                        if isinstance(account, Mapping)
                        else ""
                    ),
                    "account_name": (
                        str(account.get("name") or "")
                        if isinstance(account, Mapping)
                        else ""
                    ),
                    "amount": member.normalized_data.get("amount"),
                    "currency": member.normalized_data.get("currency"),
                    "current_type": member.normalized_data.get("transaction_type"),
                    "decision": member.decision,
                }
            )
        output[alias] = tuple(members)
    return output


def _transfer_group_decision_errors(
    *,
    decisions: Mapping[str, CsvResolutionAgentDecision],
    alias_to_row: Mapping[str, CsvImportRow],
    requested_fields: Mapping[str, tuple[bool, bool, bool]],
    account_aliases: Mapping[str, Any],
) -> dict[str, str]:
    alias_by_number = {row.row_number: alias for alias, row in alias_to_row.items()}
    errors: dict[str, str] = {}
    for alias, decision in decisions.items():
        row = alias_to_row[alias]
        needs_type, _needs_category, needs_destination = requested_fields[alias]
        values = _decision_values(decision)
        resolved_type = (
            str(values.get("transaction_type") or "")
            if needs_type
            else str(row.normalized_data.get("transaction_type") or "")
        )
        if resolved_type != "transfer" or not needs_destination:
            continue
        relationship = row.relationship if isinstance(row.relationship, Mapping) else {}
        related_alias = next(
            (
                alias_by_number[value]
                for value in relationship.get("related_row_numbers") or []
                if isinstance(value, int) and value in alias_by_number
            ),
            None,
        )
        if related_alias is None:
            continue
        if related_alias not in decisions:
            errors[alias] = "transfer_group_missing_mirrored_decision"
            errors.setdefault(
                related_alias,
                "transfer_group_contains_incomplete_decision",
            )
            continue
        related_account = alias_to_row[related_alias].normalized_data.get("account")
        expected_id = (
            str(related_account.get("id") or "")
            if isinstance(related_account, Mapping)
            else ""
        )
        destination = account_aliases.get(str(values.get("destination_account") or ""))
        if expected_id and (
            destination is None or destination.account_id != expected_id
        ):
            errors[alias] = "transfer_destination_not_mirrored_to_related_row"
            errors.setdefault(
                related_alias,
                "transfer_group_contains_inconsistent_destination",
            )
    return errors


async def resolve_selected_review_rows(
    *,
    run_id: uuid.UUID,
    session_id: uuid.UUID,
    rows: Sequence[CsvImportRow],
    context: CsvImportAnalysisContext,
    runtime: CsvResolutionRuntime,
    account_matches: Sequence[dict[str, Any]] = (),
    category_matches: Sequence[Mapping[str, Any]] = (),
    mapping: Mapping[str, Any] | None = None,
    min_confidence: float | None = None,
    on_row_resolution: Callable[
        [uuid.UUID, tuple[CsvReviewResolutionItem, ...], str], Awaitable[None]
    ]
    | None = None,
) -> CsvReviewResolutionResult:
    """Return proposals for exactly the selected rows; never mutate them."""

    from vestry.config import settings

    confidence_gate = (
        settings.csv_review_resolution_min_confidence
        if min_confidence is None
        else min_confidence
    )
    if len(rows) > MAX_CSV_REVIEW_RESOLUTION_ROWS:
        raise ReviewResolutionCapacityError(
            f"Select at most {MAX_CSV_REVIEW_RESOLUTION_ROWS} reviews per AI run"
        )

    category_catalog, category_aliases = _category_catalog(context)
    account_catalog, account_aliases = _account_catalog(context)
    alias_to_row: dict[str, CsvImportRow] = {}
    requested_fields: dict[str, tuple[bool, bool, bool]] = {}
    row_requests: list[dict[str, Any]] = []
    items: list[CsvReviewResolutionItem] = []
    selected_row_numbers = {row.row_number for row in rows}

    for index, row in enumerate(rows):
        checklist = _checklist_state(row, account_matches=account_matches)
        needs_type = checklist.get("type") is False
        needs_category = checklist.get("category") is False
        needs_destination = checklist.get("destination") is False

        recurring_entry = _pending_recurring_entry_for_row(row, mapping)
        if recurring_entry is not None and mapping is not None:
            candidate_id, existing_review = recurring_entry
            suggested_review = suggested_recurring_review(
                mapping,
                candidate_id=candidate_id,
            )
            if set(recurring_review_confirmed_fields(suggested_review)) != set(
                recurring_review_confirmed_fields(existing_review)
            ):
                items.append(
                    _new_item(
                        run_id=run_id,
                        session_id=session_id,
                        row=row,
                        checklist_id="recurring",
                        field="recurring_review",
                        proposed_value={
                            "candidate_id": candidate_id,
                            **suggested_review,
                        },
                        source="deterministic",
                        confidence=1.0,
                        evidence=(
                            "Uses the recurring detector values already presented "
                            "to the user when they explicitly requested a fix."
                        ),
                    )
                )

        issue_codes = {
            str(issue.get("code") or "")
            for issue in row.issues
            if isinstance(issue, Mapping)
        }
        if "currency_confirmation_required" in issue_codes:
            confirmed_currency = _confirmed_source_currency(
                row,
                context=context,
                account_matches=account_matches,
            )
            if confirmed_currency is not None:
                items.append(
                    _new_item(
                        run_id=run_id,
                        session_id=session_id,
                        row=row,
                        checklist_id="currency",
                        field="currency",
                        proposed_value={"value": confirmed_currency},
                        source="deterministic",
                        confidence=1.0,
                        evidence=(
                            "Uses the native currency of the account confirmed "
                            "by the user, not the system reporting currency."
                        ),
                    )
                )

        relationship = row.relationship if isinstance(row.relationship, Mapping) else {}
        related_numbers = {
            int(value)
            for value in relationship.get("related_row_numbers") or []
            if isinstance(value, int)
        }
        if needs_destination and related_numbers - selected_row_numbers:
            # A transfer pair is one review unit. Never offer a suggestion for
            # only one side when its related row was not selected.
            needs_destination = False

        if (
            any(
                str(issue.get("code") or "") == "settlement_confirmation_required"
                for issue in row.issues
            )
            and row.normalized_data.get("settled_amount") is not None
            and row.normalized_data.get("settled_currency")
        ):
            items.append(
                _new_item(
                    run_id=run_id,
                    session_id=session_id,
                    row=row,
                    checklist_id="fx",
                    field="settlement_confirmation",
                    proposed_value={"confirmed": True},
                    source="deterministic",
                    confidence=1.0,
                    evidence=(
                        "The received amount and currency are already derived "
                        "from validated source and account facts."
                    ),
                )
            )

        if not (needs_type or needs_category or needs_destination):
            continue
        alias = f"r{index}"
        alias_to_row[alias] = row
        requested_fields[alias] = (needs_type, needs_category, needs_destination)
        account = row.normalized_data.get("account")
        account_name = (
            str(account.get("name") or "") if isinstance(account, Mapping) else ""
        )
        account_id = (
            str(account.get("id") or "") if isinstance(account, Mapping) else ""
        )
        account_alias = next(
            (
                alias
                for alias, candidate in account_aliases.items()
                if candidate.account_id == account_id
            ),
            None,
        )
        category_hints = _row_category_match_hints(
            row,
            mapping=mapping,
            category_matches=category_matches,
            category_aliases=category_aliases,
        )
        row_requests.append(
            {
                "r": alias,
                "text": _row_text(row),
                "amount": row.normalized_data.get("amount"),
                "currency": row.normalized_data.get("currency"),
                "account": account_name,
                "account_alias": account_alias,
                "current_type": row.normalized_data.get("transaction_type"),
                "current_category": _current_category_summary(row),
                "mapped_evidence": _mapped_source_evidence(row, mapping),
                "category_hints": category_hints,
                "review": [
                    {
                        "code": str(issue.get("code") or ""),
                        "field": str(issue.get("field") or ""),
                        "message": str(issue.get("message") or ""),
                    }
                    for issue in row.issues
                    if isinstance(issue, Mapping)
                ],
                "resolve": {
                    "type": needs_type,
                    "category": needs_category,
                    "destination": needs_destination,
                },
            }
        )

    if not row_requests:
        return CsvReviewResolutionResult(
            items=tuple(items),
            row_statuses=_final_row_statuses(
                rows,
                items,
                mapping=mapping,
                account_matches=account_matches,
            ),
            trajectory=(),
        )

    row_requests_by_alias = {str(request["r"]): request for request in row_requests}
    resolved_items_by_alias: dict[str, tuple[CsvReviewResolutionItem, ...]] = {}

    def validate_agent_proposal(
        alias: str,
        proposal: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        row = alias_to_row.get(alias)
        if row is None:
            return {"valid": False, "errors": ["unknown_row_alias"]}
        validation = _validate_resolution_decision(
            row=row,
            decision=proposal,
            requested=requested_fields[alias],
            category_aliases=category_aliases,
            account_aliases=account_aliases,
        )
        if validation["valid"] is not True:
            return validation
        proposed_items = _items_for_resolution_decision(
            run_id=run_id,
            session_id=session_id,
            row=row,
            decision=proposal,
            requested=requested_fields[alias],
            category_aliases=category_aliases,
            account_aliases=account_aliases,
            source="resolution_agent",
            provider=runtime.provider,
        )
        projected_status = _final_row_statuses(
            (row,),
            (*items, *proposed_items),
            mapping=mapping,
            account_matches=account_matches,
        )[str(row.id)]
        if projected_status != "ready":
            return {
                "valid": False,
                "errors": ["agent_proposal_keeps_row_incomplete"],
            }
        return validation

    def validate_agent_submission(
        decisions: Mapping[str, CsvResolutionAgentDecision],
    ) -> Mapping[str, Sequence[str]]:
        return {
            alias: (reason,)
            for alias, reason in _transfer_group_decision_errors(
                decisions=decisions,
                alias_to_row=alias_to_row,
                requested_fields=requested_fields,
                account_aliases=account_aliases,
            ).items()
        }

    async def record_agent_decision(
        alias: str,
        decision: CsvResolutionAgentDecision,
    ) -> None:
        proposed_items = resolved_items_by_alias.get(alias)
        if proposed_items is None:
            proposed_items = _items_for_resolution_decision(
                run_id=run_id,
                session_id=session_id,
                row=alias_to_row[alias],
                decision=decision,
                requested=requested_fields[alias],
                category_aliases=category_aliases,
                account_aliases=account_aliases,
                source="resolution_agent",
                provider=runtime.provider,
            )
            resolved_items_by_alias[alias] = proposed_items
        if on_row_resolution is not None:
            await on_row_resolution(
                alias_to_row[alias].id,
                proposed_items,
                "ready",
            )

    coordinator = CsvResolutionCoordinator(
        runtime=runtime,
        row_requests=row_requests_by_alias,
        categories=category_catalog,
        accounts=account_catalog,
        transfer_groups=_transfer_group_observations(alias_to_row=alias_to_row),
        validate_proposal=validate_agent_proposal,
        validate_submission=validate_agent_submission,
        min_confidence=confidence_gate,
        on_decision=record_agent_decision,
    )
    agent_result = await coordinator.resolve(
        aliases=tuple(alias_to_row),
        initial_reasons=dict.fromkeys(alias_to_row, "review_resolution_requested"),
        metadata={"run_id": str(run_id), "session_id": str(session_id)},
    )
    trajectory = list(agent_result.trajectory)
    group_errors = _transfer_group_decision_errors(
        decisions=agent_result.decisions,
        alias_to_row=alias_to_row,
        requested_fields=requested_fields,
        account_aliases=account_aliases,
    )
    for alias in agent_result.decisions:
        if alias in group_errors:
            trajectory.append(
                {"kind": "needs_user", "row": alias, "reason": group_errors[alias]}
            )
            continue
        items.extend(resolved_items_by_alias[alias])
    deduplicated_items: list[CsvReviewResolutionItem] = []
    seen_proposals: set[tuple[uuid.UUID, str]] = set()
    for item in items:
        key = (item.row_id, item.field)
        if key in seen_proposals:
            continue
        seen_proposals.add(key)
        deduplicated_items.append(item)
    return CsvReviewResolutionResult(
        items=tuple(deduplicated_items),
        row_statuses=_final_row_statuses(
            rows,
            deduplicated_items,
            mapping=mapping,
            account_matches=account_matches,
        ),
        trajectory=tuple(trajectory),
    )


__all__ = [
    "ConfiguredCsvResolutionRuntime",
    "CsvResolutionRuntime",
    "CsvReviewResolutionResult",
    "ReviewResolutionCapacityError",
    "resolve_selected_review_rows",
    "row_basis_fingerprint",
]
