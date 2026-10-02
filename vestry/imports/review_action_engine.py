"""The sole validator, projector, applicator, and satisfier for CSV Review actions."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from vestry.imports.contracts import CsvImportRow, CsvReviewResolutionItem
from vestry.imports.errors import CsvImportStateError
from vestry.imports.normalization import (
    CURRENCY_PROVENANCE_ACCOUNT,
    CURRENCY_PROVENANCE_CSV_AMOUNT,
    CURRENCY_PROVENANCE_CSV_COLUMN,
    CURRENCY_PROVENANCE_REVIEW,
    CURRENCY_PROVENANCE_USER,
    explicit_currency_from_csv,
)
from vestry.imports.reconcile import (
    reconcile_row_issues,
    semantic_confirmation_basis,
    semantic_confirmation_fingerprint,
)
from vestry.imports.recurring import with_recurring_review
from vestry.imports.review_actions import (
    AccountReference,
    CategoryReference,
    ClassifyRowAction,
    ConfirmEntitiesAction,
    CsvReviewAction,
    CsvReviewActionKind,
    DecideDuplicateAction,
    EntityReference,
    PendingAccountReference,
    PendingCategoryReference,
    ReviewBasis,
    ReviewRecurringAction,
    SetCurrencyAction,
    SetDispositionAction,
    SetSettlementAction,
    UpdateMappingAction,
)
from vestry.imports.review_capabilities import (
    CSV_REVIEW_CAPABILITY_REGISTRY,
    ReviewApplicatorId,
    ReviewCapabilityId,
    ReviewCapabilityScope,
    ReviewSatisfierId,
    ReviewValidatorId,
)
from vestry.imports.row_readiness import rollup_duplicate_decision

VALID_ROW_TRANSACTION_TYPES = frozenset({"expense", "income", "transfer"})
DUPLICATE_DECISIONS = frozenset({"not_duplicate", "confirmed_duplicate"})

_SEMANTIC_REVIEW_CODES = frozenset(
    {
        "neutral_transaction",
        "unknown_transaction_direction",
        "excluded_source_direction",
        "semantic_analysis_unresolved",
        "semantic_confirmation_required",
    }
)
_SOURCE_SETTLEMENT_FIELDS = (
    "settled_amount",
    "settled_currency",
    "settlement_confirmed",
    "original_amount",
    "original_currency",
    "executed_fx_rate",
    "_settlement_source",
)
_DECIMAL_DATA_FIELDS = frozenset(
    {
        "amount",
        "settled_amount",
        "original_amount",
        "executed_fx_rate",
    }
)


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def fingerprint_review_snapshot(snapshot: Mapping[str, Any]) -> str:
    canonical = dict(snapshot)
    canonical_rows = []
    for row in snapshot.get("rows", ()):
        data = dict(row.get("normalized_data", {}))
        for field in _DECIMAL_DATA_FIELDS & data.keys():
            value = data[field]
            if value is None or isinstance(value, bool):
                continue
            try:
                amount = Decimal(str(value))
            except (InvalidOperation, ValueError):
                continue
            if amount.is_finite():
                text = format(amount, "f")
                data[field] = (
                    (text.rstrip("0").rstrip(".") if "." in text else text)
                    if amount
                    else "0"
                )
        canonical_rows.append({**row, "normalized_data": data})
    if "rows" in snapshot:
        canonical["rows"] = canonical_rows
    return hashlib.sha256(_canonical_json(canonical).encode("utf-8")).hexdigest()


def review_action_ledger_entities(
    action: CsvReviewAction | None,
) -> dict[str, list[dict[str, Any]]]:
    """Snapshot only the live Ledger entities an action actually references."""

    accounts: dict[str, dict[str, Any]] = {}
    categories: dict[str, dict[str, Any]] = {}

    def add_account(reference: Any) -> None:
        if not isinstance(reference, AccountReference):
            return
        accounts[reference.id] = reference.model_dump(mode="json")

    def add_category(reference: Any) -> None:
        if not isinstance(reference, CategoryReference):
            return
        categories[reference.id] = reference.model_dump(mode="json")

    if isinstance(action, ClassifyRowAction):
        add_account(action.source_account)
        add_account(action.destination_account)
        add_category(action.category)
    elif isinstance(action, ConfirmEntitiesAction):
        for assignment in action.assignments:
            if assignment.field == "category":
                add_category(assignment.entity)
            else:
                add_account(assignment.entity)

    return {
        "accounts": [accounts[key] for key in sorted(accounts)],
        "categories": [categories[key] for key in sorted(categories)],
    }


def _entity_row_value(
    reference: EntityReference,
) -> dict[str, Any]:
    """Project typed references into the established staged-row shape."""

    if isinstance(reference, AccountReference):
        return {
            "id": reference.id,
            "name": reference.name,
            "currency": reference.currency,
        }
    if isinstance(reference, CategoryReference):
        return {
            "id": reference.id,
            "name": reference.name,
            "path": list(reference.path),
            "type": reference.transaction_type,
        }
    if isinstance(reference, PendingAccountReference):
        return {
            key: value
            for key, value in {
                "proposal_key": reference.proposal_key,
                "name": reference.name,
                "currency": reference.currency,
                "account_type": reference.account_type,
                "card_last4": reference.card_last4,
                "card_network": reference.card_network,
                "statement_day": reference.statement_day,
                "payment_due_day": reference.payment_due_day,
            }.items()
            if value is not None
        }
    if isinstance(reference, PendingCategoryReference):
        return {
            "proposal_key": reference.proposal_key,
            "name": reference.name,
            "path": list(reference.path),
            "type": reference.transaction_type,
        }
    raise TypeError("Unsupported Review entity reference")


def _row_basis_snapshot(row: CsvImportRow) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "row_number": row.row_number,
        "raw_data": dict(row.raw_data),
        "normalized_data": dict(row.normalized_data),
        "decision": row.decision,
        "issues": [dict(issue) for issue in row.issues],
        "duplicate": dict(row.duplicate) if row.duplicate is not None else None,
        "relationship": (
            dict(row.relationship) if row.relationship is not None else None
        ),
        "source_fingerprint": row.fingerprint,
        "transaction_id": str(row.transaction_id) if row.transaction_id else None,
    }


def build_review_basis(
    *,
    session_version: int,
    mapping: Mapping[str, Any],
    rows: Sequence[CsvImportRow],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
    ledger_entities: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
    target: Mapping[str, Any] | None = None,
) -> ReviewBasis:
    """Capture every mutable fact on which validation or application depends."""

    snapshot = {
        "session_version": session_version,
        "mapping": dict(mapping),
        "catalog": {
            "accounts": [dict(value) for value in account_matches],
            "categories": [dict(value) for value in category_matches],
        },
        "ledger_entities": {
            "accounts": [
                dict(value) for value in (ledger_entities or {}).get("accounts", ())
            ],
            "categories": [
                dict(value) for value in (ledger_entities or {}).get("categories", ())
            ],
        },
        "rows": [
            _row_basis_snapshot(row)
            for row in sorted(rows, key=lambda value: (value.row_number, str(value.id)))
        ],
        "target": dict(target or {}),
    }
    return ReviewBasis(
        fingerprint=fingerprint_review_snapshot(snapshot),
        snapshot=snapshot,
    )


def review_basis_is_current(
    basis: ReviewBasis,
    *,
    session_version: int,
    mapping: Mapping[str, Any],
    rows: Sequence[CsvImportRow],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
) -> bool:
    """Validate the mutable facts captured by the proposal.

    The session version remains part of the immutable audit snapshot, but it is
    not itself a proposal dependency.  Accepting an independent proposal for a
    different row advances the optimistic-concurrency version without changing
    this proposal's mapping, catalog, relationship, or captured rows.
    """
    target = basis.snapshot.get("target")
    ledger_entities = basis.snapshot.get("ledger_entities")
    current = build_review_basis(
        session_version=int(basis.snapshot.get("session_version") or session_version),
        mapping=mapping,
        rows=rows,
        account_matches=account_matches,
        category_matches=category_matches,
        ledger_entities=(
            ledger_entities if isinstance(ledger_entities, Mapping) else None
        ),
        target=target if isinstance(target, Mapping) else None,
    )
    # Compare the immutable facts with today's canonical money representation,
    # including proposals captured before monetary strings were canonicalized.
    return current.fingerprint == fingerprint_review_snapshot(basis.snapshot)


def review_basis_row_ids(basis: ReviewBasis) -> tuple[UUID, ...]:
    """Return the exact row identities captured by an immutable basis snapshot."""

    raw_rows = basis.snapshot.get("rows")
    if not isinstance(raw_rows, list):
        return ()
    row_ids: list[UUID] = []
    for raw_row in raw_rows:
        if not isinstance(raw_row, Mapping):
            return ()
        try:
            row_id = UUID(str(raw_row.get("id") or ""))
        except (TypeError, ValueError):
            return ()
        if row_id in row_ids:
            return ()
        row_ids.append(row_id)
    return tuple(row_ids)


def validate_row_assignment(
    rows: Sequence[CsvImportRow],
    *,
    field: str,
    entity: Mapping[str, Any],
) -> None:
    if field not in {"account", "counter_account", "category"}:
        raise ValueError("Unsupported CSV row assignment field")
    has_identity = bool(
        str(entity.get("id") or "").strip()
        or str(entity.get("proposal_key") or "").strip()
    )
    if not has_identity or not str(entity.get("name") or "").strip():
        raise ValueError(
            "Assigned entity must include an id or proposal key and a name"
        )
    if field == "counter_account":
        if any(
            str(row.normalized_data.get("transaction_type") or "") != "transfer"
            for row in rows
        ):
            raise CsvImportStateError(
                "Only transfer rows can be assigned a destination account"
            )
        return
    if field != "category":
        return
    category_type = str(entity.get("type") or "").strip()
    for row in rows:
        transaction_type = str(row.normalized_data.get("transaction_type") or "")
        if transaction_type == "transfer":
            raise CsvImportStateError("Transfer rows cannot be assigned a category")
        if (
            category_type in {"income", "expense"}
            and transaction_type in {"income", "expense"}
            and transaction_type != category_type
        ):
            raise CsvImportStateError(
                f"{category_type.title()} categories cannot be assigned to "
                f"{transaction_type} rows"
            )


def required_assignment_currency(assignment: Mapping[str, Any]) -> str:
    currency = str(assignment.get("currency") or "").strip().upper()
    if len(currency) != 3:
        raise CsvImportStateError(
            "Confirmed account currency is missing; return to File setup"
        )
    return currency


def confirmed_account_currency(
    entity: object,
    *,
    account_matches: Sequence[Mapping[str, Any]],
) -> str | None:
    if not isinstance(entity, Mapping):
        return None
    entity_id = str(entity.get("id") or "").strip()
    if not entity_id:
        return None
    for match in account_matches:
        if str(match.get("entity_id") or "").strip() != entity_id:
            continue
        currency = str(match.get("currency") or "").strip().upper()
        if len(currency) == 3:
            return currency
    snapshot = str(entity.get("currency") or "").strip().upper()
    return snapshot if len(snapshot) == 3 else None


def _needs_currency_confirmation(issues: Sequence[Mapping[str, Any]]) -> bool:
    return any(
        str(issue.get("code") or "") == "currency_confirmation_required"
        for issue in issues
    )


def apply_confirmed_account_currency(
    row: CsvImportRow,
    *,
    account_matches: Sequence[Mapping[str, Any]],
    mapping: Mapping[str, Any] | None = None,
) -> CsvImportRow:
    data = dict(row.normalized_data)
    provenance = str(data.get("_currency_provenance") or "")
    if provenance in {
        CURRENCY_PROVENANCE_CSV_COLUMN,
        CURRENCY_PROVENANCE_CSV_AMOUNT,
        CURRENCY_PROVENANCE_REVIEW,
        CURRENCY_PROVENANCE_USER,
    }:
        return row
    if not provenance:
        if (
            mapping is not None
            and explicit_currency_from_csv(dict(mapping), row.raw_data) is not None
        ):
            return row
        if mapping is None and not _needs_currency_confirmation(row.issues):
            return row
    source_currency = confirmed_account_currency(
        data.get("account"),
        account_matches=account_matches,
    )
    if source_currency is None:
        return row
    data["currency"] = source_currency
    data["currency_confirmed"] = True
    data["_currency_provenance"] = CURRENCY_PROVENANCE_ACCOUNT
    if (
        data.get("transaction_type") == "transfer"
        and data.get("_settlement_source") == "source_suggestion"
    ):
        destination_currency = confirmed_account_currency(
            data.get("counter_account"),
            account_matches=account_matches,
        )
        amount = data.get("amount")
        if destination_currency == source_currency and amount is not None:
            exact_amount = format(Decimal(str(amount)), "f")
            data.update(
                {
                    "original_amount": exact_amount,
                    "original_currency": source_currency,
                    "settled_amount": exact_amount,
                    "settled_currency": destination_currency,
                    "settlement_confirmed": False,
                    "_settlement_source": "source_suggestion",
                }
            )
        else:
            for field in _SOURCE_SETTLEMENT_FIELDS:
                data.pop(field, None)
    return row if data == row.normalized_data else replace(row, normalized_data=data)


def normalized_data_with_transaction_type(
    normalized_data: Mapping[str, Any],
    transaction_type: str,
) -> dict[str, Any]:
    if transaction_type not in VALID_ROW_TRANSACTION_TYPES:
        raise ValueError(f"Unsupported transaction type: {transaction_type}")
    data = _normalized_decimal_strings(normalized_data)
    data["transaction_type"] = transaction_type
    amount = data.get("amount")
    if amount is not None and not isinstance(amount, bool):
        try:
            parsed_amount = Decimal(str(amount))
        except (InvalidOperation, TypeError, ValueError):
            pass
        else:
            if parsed_amount.is_finite():
                data["amount"] = format(abs(parsed_amount), "f")
    if transaction_type == "transfer":
        category = data.pop("category", None)
        if isinstance(category, Mapping):
            data["_non_transfer_category"] = dict(category)
    else:
        data.pop("counter_account", None)
        for field in _SOURCE_SETTLEMENT_FIELDS:
            data.pop(field, None)
        saved_category = data.pop("_non_transfer_category", None)
        if "category" not in data and isinstance(saved_category, Mapping):
            saved_type = str(saved_category.get("type") or "")
            if (
                saved_type not in {"expense", "income"}
                or saved_type == transaction_type
            ):
                data["category"] = dict(saved_category)
        category = data.get("category")
        category_type = (
            str(category.get("type") or "") if isinstance(category, Mapping) else ""
        )
        if category_type in {"expense", "income"} and category_type != transaction_type:
            data.pop("category", None)
    return data


def _normalized_decimal_strings(
    normalized_data: Mapping[str, Any],
) -> dict[str, Any]:
    """Remove JSON float ambiguity from every Review-owned money/rate field."""

    data = dict(normalized_data)
    for field in _DECIMAL_DATA_FIELDS:
        value = data.get(field)
        if value is None or isinstance(value, (str, bool)):
            continue
        try:
            parsed = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            continue
        if parsed.is_finite():
            data[field] = format(parsed, "f")
    return data


def duplicate_with_decision(
    duplicate: Mapping[str, Any] | None,
    decision: str,
    *,
    match_transaction_id: str | None = None,
) -> dict[str, Any] | None:
    if decision not in DUPLICATE_DECISIONS:
        raise ValueError(f"Unsupported duplicate decision: {decision}")
    if not isinstance(duplicate, Mapping):
        return None
    data = dict(duplicate)
    raw_matches = data.get("matches")
    matches = (
        [dict(item) for item in raw_matches if isinstance(item, Mapping)]
        if isinstance(raw_matches, list)
        else []
    )
    if matches:
        found = match_transaction_id is None
        for match in matches:
            if str(match.get("transaction_id") or "") == match_transaction_id:
                found = True
        if not found:
            raise CsvImportStateError("Duplicate candidate changed before review")
        next_matches: list[dict[str, Any]] = []
        for match in matches:
            updated = dict(match)
            target = str(updated.get("transaction_id") or "")
            if match_transaction_id is None or target == match_transaction_id:
                updated["decision"] = decision
            next_matches.append(updated)
        data["matches"] = next_matches
        data["decision"] = rollup_duplicate_decision(data)
    else:
        if match_transaction_id is not None:
            raise CsvImportStateError("Duplicate candidate changed before review")
        data["decision"] = decision
    return data


def _decimal(value: object, *, field: str) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CsvImportStateError(f"{field} must be an exact decimal") from exc
    if not result.is_finite() or result <= 0:
        raise CsvImportStateError(f"{field} must be greater than zero")
    return result


def _without_issue_codes(
    issues: Sequence[dict[str, Any]],
    codes: frozenset[str],
) -> tuple[dict[str, Any], ...]:
    return tuple(issue for issue in issues if str(issue.get("code") or "") not in codes)


def _semantic_confirmation(
    row: CsvImportRow,
    *,
    data: Mapping[str, Any],
    transaction_type: str,
    origin: Literal["resolution_agent", "user"],
) -> dict[str, Any]:
    confirmation_basis = semantic_confirmation_basis(data)
    confirmation_issue = next(
        (
            dict(issue)
            for issue in row.issues
            if str(issue.get("code") or "") == "semantic_confirmation_required"
        ),
        {
            "code": "semantic_confirmation_required",
            "message": "Confirm the inferred transaction type.",
            "field": "transaction_type",
        },
    )
    relationship = dict(row.relationship or {})
    relationship.update(
        {
            "layer": int(relationship.get("layer") or 2),
            "status": (
                "review_confirmed" if origin == "resolution_agent" else "user_confirmed"
            ),
            "classification": transaction_type,
            "confidence": float(relationship.get("confidence") or 1.0),
            "reason": str(
                relationship.get("reason")
                or "Transaction type confirmed during CSV review."
            ),
            "related_row_numbers": list(relationship.get("related_row_numbers") or []),
            "source_account": (
                data.get("account", {}).get("name")
                if isinstance(data.get("account"), Mapping)
                else None
            ),
            "destination_account": (
                data.get("counter_account", {}).get("name")
                if isinstance(data.get("counter_account"), Mapping)
                else None
            ),
            "confirmation_basis": confirmation_basis,
            "confirmation_fingerprint": semantic_confirmation_fingerprint(
                confirmation_basis
            ),
            "confirmation_issue": confirmation_issue,
        }
    )
    return relationship


def apply_row_review_action(
    row: CsvImportRow,
    action: CsvReviewAction,
    *,
    account_matches: Sequence[Mapping[str, Any]] = (),
    mapping: Mapping[str, Any] | None = None,
    origin: Literal["resolution_agent", "user"] = "resolution_agent",
) -> CsvImportRow:
    """Validate and project one row-scoped action for REST preview and Accept."""

    if row.transaction_id is not None:
        raise CsvImportStateError("Already imported CSV rows cannot be edited")
    canonical_data = _normalized_decimal_strings(row.normalized_data)
    if canonical_data != row.normalized_data:
        row = replace(row, normalized_data=canonical_data)
    if isinstance(action, ClassifyRowAction):
        data = normalized_data_with_transaction_type(
            row.normalized_data,
            action.transaction_type,
        )
        if action.category is not None:
            validate_row_assignment(
                (replace(row, normalized_data=data),),
                field="category",
                entity=_entity_row_value(action.category),
            )
        if action.source_account is not None:
            data["account"] = _entity_row_value(action.source_account)
        if action.transaction_type == "transfer":
            if action.destination_account is not None:
                data["counter_account"] = _entity_row_value(action.destination_account)
        elif action.category is not None:
            data["category"] = _entity_row_value(action.category)
        projected = replace(
            row,
            normalized_data=data,
            issues=_without_issue_codes(row.issues, _SEMANTIC_REVIEW_CODES),
        )
        projected = apply_confirmed_account_currency(
            projected,
            account_matches=account_matches,
            mapping=mapping,
        )
        projected = replace(
            projected,
            relationship=_semantic_confirmation(
                row,
                data=projected.normalized_data,
                transaction_type=action.transaction_type,
                origin=origin,
            ),
        )
    elif isinstance(action, SetDispositionAction):
        projected = replace(row, decision=action.decision)
    elif isinstance(action, SetCurrencyAction):
        data = {
            **row.normalized_data,
            "currency": action.currency,
            "currency_confirmed": True,
            "_currency_provenance": CURRENCY_PROVENANCE_REVIEW,
        }
        projected = replace(row, normalized_data=data)
        if origin == "user":
            projected = with_user_currency_provenance(projected)
    elif isinstance(action, SetSettlementAction):
        if str(row.normalized_data.get("transaction_type") or "") != "transfer":
            raise CsvImportStateError("Only transfer rows can receive settlement data")
        settled_amount = _decimal(
            action.settled_amount,
            field="settled_amount",
        )
        data = {
            **row.normalized_data,
            "settled_amount": format(settled_amount, "f"),
            "settled_currency": action.settled_currency,
            "settlement_confirmed": True,
            "_settlement_source": (
                "review" if origin == "resolution_agent" else "user"
            ),
        }
        # An exact received amount supersedes a malformed quoted rate. Keeping
        # the invalid source rate would make the row permanently unresolvable
        # even though settlement is now authoritative.
        data.pop("executed_fx_rate", None)
        projected = replace(row, normalized_data=data)
    elif isinstance(action, DecideDuplicateAction):
        duplicate = duplicate_with_decision(
            row.duplicate,
            action.decision,
            match_transaction_id=action.match_transaction_id,
        )
        disposition = row.decision
        if duplicate is not None and duplicate.get("decision") == "confirmed_duplicate":
            disposition = "exclude"
        elif duplicate is not None and duplicate.get("decision") == "not_duplicate":
            disposition = "include"
        projected = replace(row, duplicate=duplicate, decision=disposition)
    else:
        raise CsvImportStateError(
            f"{action.kind.value} is not valid for a row-scoped action"
        )
    return reconcile_row_issues(
        projected,
        account_matches=tuple(dict(value) for value in account_matches),
    )


def assign_row_entity(
    row: CsvImportRow,
    *,
    field: str,
    entity: Mapping[str, Any],
    account_matches: Sequence[Mapping[str, Any]] = (),
    mapping: Mapping[str, Any] | None = None,
) -> CsvImportRow:
    """Canonical applicator for an existing manual entity assignment endpoint."""

    if row.transaction_id is not None:
        raise CsvImportStateError("Already imported CSV rows cannot be edited")
    canonical_data = _normalized_decimal_strings(row.normalized_data)
    if canonical_data != row.normalized_data:
        row = replace(row, normalized_data=canonical_data)
    validate_row_assignment((row,), field=field, entity=entity)
    assigned = replace(
        row,
        normalized_data={**row.normalized_data, field: dict(entity)},
        issues=row.issues,
    )
    if field == "account":
        assigned = apply_confirmed_account_currency(
            assigned,
            account_matches=account_matches,
            mapping=mapping,
        )
    return reconcile_row_issues(
        assigned,
        account_matches=tuple(dict(value) for value in account_matches),
    )


@dataclass(frozen=True, slots=True)
class ReviewActionProjection:
    rows: tuple[CsvImportRow, ...]
    mapping: dict[str, Any]
    entity_setup: dict[str, Any]
    changed_row_ids: frozenset[UUID]
    reanalyze: bool = False


def apply_review_action(
    *,
    rows: Sequence[CsvImportRow],
    mapping: Mapping[str, Any],
    entity_setup: Mapping[str, Any],
    action: CsvReviewAction,
    row_ids: Sequence[UUID] = (),
    account_matches: Sequence[Mapping[str, Any]] = (),
) -> ReviewActionProjection:
    """Apply any legal action through one deterministic draft-state engine."""

    selected = frozenset(row_ids)
    by_id = {
        row.id: (
            replace(
                row,
                normalized_data=_normalized_decimal_strings(row.normalized_data),
            )
            if row.id in selected
            else row
        )
        for row in rows
    }
    if selected and not selected.issubset(by_id):
        raise CsvImportStateError("Review action references an unknown CSV row")
    next_mapping = dict(mapping)
    next_setup = dict(entity_setup)
    changed: set[UUID] = set()
    reanalyze = False

    if isinstance(action, ReviewRecurringAction):
        next_mapping = with_recurring_review(
            next_mapping,
            candidate_id=action.candidate_id,
            classification=action.classification,
            details=action.details.model_dump(mode="json", exclude_none=True),
            confirmed_fields=list(action.confirmed_fields),
        )
        changed.update(selected)
    elif isinstance(action, UpdateMappingAction):
        if selected:
            raise CsvImportStateError("Mapping actions must use session scope")
        next_mapping = dict(action.mapping)
        next_setup["mapping_confirmed_at"] = datetime.now(timezone.utc).isoformat()
        for key in (
            "accounts_confirmed_at",
            "categories_confirmed_at",
            "category_source",
            "strategy_id",
        ):
            next_setup.pop(key, None)
        reanalyze = action.reanalyze
    elif isinstance(action, ConfirmEntitiesAction):
        assignment_row_ids = frozenset(
            assignment.row_id for assignment in action.assignments
        )
        if not selected or selected != assignment_row_ids:
            raise CsvImportStateError(
                "Entity confirmation scope must exactly match its assignments"
            )
        for assignment in action.assignments:
            current = by_id.get(assignment.row_id)
            if current is None:
                raise CsvImportStateError(
                    "Entity confirmation references an unknown CSV row"
                )
            by_id[assignment.row_id] = assign_row_entity(
                current,
                field=assignment.field,
                entity=_entity_row_value(assignment.entity),
                account_matches=account_matches,
                mapping=next_mapping,
            )
        changed.update(assignment_row_ids)
    else:
        if not selected:
            raise CsvImportStateError("Row actions require at least one row")
        by_id = {
            row.id: (
                apply_row_review_action(
                    row,
                    action,
                    account_matches=account_matches,
                    mapping=next_mapping,
                )
                if row.id in selected
                else row
            )
            for row in rows
        }
        changed.update(selected)

    return ReviewActionProjection(
        rows=tuple(by_id[row.id] for row in rows),
        mapping=next_mapping,
        entity_setup=next_setup,
        changed_row_ids=frozenset(changed),
        reanalyze=reanalyze,
    )


def apply_resolution_items(
    *,
    rows: Sequence[CsvImportRow],
    mapping: Mapping[str, Any],
    entity_setup: Mapping[str, Any],
    items: Sequence[CsvReviewResolutionItem],
    account_matches: Sequence[Mapping[str, Any]],
) -> ReviewActionProjection:
    """Atomically project accepted items in stable action order."""

    projection = ReviewActionProjection(
        rows=tuple(rows),
        mapping=dict(mapping),
        entity_setup=dict(entity_setup),
        changed_row_ids=frozenset(),
    )
    changed: set[UUID] = set()
    action_order = {
        "update_mapping": 0,
        "confirm_entities": 10,
        "classify_row": 20,
        "set_currency": 30,
        "set_settlement": 40,
        "decide_duplicate": 50,
        "set_disposition": 60,
        "review_recurring": 70,
    }
    for item in sorted(
        items,
        key=lambda value: (
            value.atomic_group_id or "",
            action_order.get(value.action.kind.value, 100)
            if value.action is not None
            else 100,
            str(value.id),
        ),
    ):
        if item.action is None:
            raise CsvImportStateError("Needs-you outcomes cannot be accepted")
        try:
            capability_id = ReviewCapabilityId(item.capability_id)
        except ValueError as exc:
            raise CsvImportStateError(
                "Unsupported Review capabilities cannot author actions"
            ) from exc
        scope = ReviewCapabilityScope(item.scope.kind)
        CSV_REVIEW_CAPABILITY_REGISTRY.validate_action_contract(
            capability_id=capability_id,
            action_kind=CsvReviewActionKind(item.action.kind),
            scope=scope,
        )
        (
            _projector_id,
            validator_id,
            applicator_id,
            satisfier_id,
            _required_input_contract,
        ) = CSV_REVIEW_CAPABILITY_REGISTRY.runtime_contract(capability_id)
        _validate_registered_action(
            validator_id=validator_id,
            rows=projection.rows,
            action=item.action,
            row_ids=item.scope.row_ids,
            target_id=item.scope.target_id,
        )
        next_projection = _apply_registered_action(
            applicator_id=applicator_id,
            rows=projection.rows,
            mapping=projection.mapping,
            entity_setup=projection.entity_setup,
            action=item.action,
            row_ids=item.scope.row_ids,
            account_matches=account_matches,
        )
        _verify_registered_action_effect(
            satisfier_id=satisfier_id,
            action=item.action,
            projection=next_projection,
            row_ids=item.scope.row_ids,
        )
        projection = next_projection
        changed.update(next_projection.changed_row_ids)
    return replace(projection, changed_row_ids=frozenset(changed))


def _validate_registered_action(
    *,
    validator_id: ReviewValidatorId,
    rows: Sequence[CsvImportRow],
    action: CsvReviewAction,
    row_ids: Sequence[UUID],
    target_id: str | None,
) -> None:
    """Run the capability-owned validator before projecting any draft change."""

    selected = frozenset(row_ids)
    selected_rows = tuple(row for row in rows if row.id in selected)
    if len(selected_rows) != len(selected):
        raise CsvImportStateError("Review action references an unknown CSV row")

    if validator_id is ReviewValidatorId.MAPPING_REANALYSIS:
        if not isinstance(action, UpdateMappingAction) or selected:
            raise CsvImportStateError("Mapping validation requires session scope")
        return
    if validator_id is ReviewValidatorId.ACCOUNT_CURRENCY:
        if isinstance(action, ClassifyRowAction):
            if action.source_account is None:
                raise CsvImportStateError(
                    "Account resolution must identify the source account"
                )
            if action.category is not None or action.destination_account is not None:
                raise CsvImportStateError(
                    "Account resolution cannot modify category or destination"
                )
            if any(
                str(row.normalized_data.get("transaction_type") or "")
                != action.transaction_type
                for row in selected_rows
            ):
                raise CsvImportStateError(
                    "Account resolution cannot modify transaction type"
                )
            return
        if isinstance(action, SetCurrencyAction):
            return
        if isinstance(action, ConfirmEntitiesAction) and all(
            assignment.field == "account" for assignment in action.assignments
        ):
            return
        raise CsvImportStateError("Account validation received an unrelated action")
    if validator_id is ReviewValidatorId.TRANSACTION_CLASSIFICATION:
        if isinstance(action, ClassifyRowAction):
            if any(
                value is not None
                for value in (
                    action.source_account,
                    action.destination_account,
                )
            ):
                raise CsvImportStateError(
                    "Semantic resolution cannot modify account fields"
                )
            return
        if isinstance(action, SetDispositionAction):
            return
        raise CsvImportStateError("Semantic validation received an unrelated action")
    if validator_id is ReviewValidatorId.CATEGORY_ASSIGNMENT:
        if isinstance(action, ClassifyRowAction) and action.category is not None:
            if (
                action.source_account is not None
                or action.destination_account is not None
            ):
                raise CsvImportStateError(
                    "Category resolution cannot modify account fields"
                )
            if any(
                str(row.normalized_data.get("transaction_type") or "")
                != action.transaction_type
                for row in selected_rows
            ):
                raise CsvImportStateError(
                    "Category resolution cannot modify transaction type"
                )
            return
        if isinstance(action, ConfirmEntitiesAction) and all(
            assignment.field == "category" for assignment in action.assignments
        ):
            return
        raise CsvImportStateError("Category validation requires a category assignment")
    if validator_id is ReviewValidatorId.TRANSFER_RELATIONSHIP:
        if isinstance(action, ClassifyRowAction):
            if (
                action.transaction_type != "transfer"
                or action.destination_account is None
            ):
                raise CsvImportStateError(
                    "Transfer validation requires a destination account"
                )
            if action.category is not None:
                raise CsvImportStateError(
                    "Transfer resolution cannot assign a category"
                )
            if (
                action.source_account is not None
                and action.source_account.id == action.destination_account.id
            ):
                raise CsvImportStateError(
                    "Transfer source and destination accounts must differ"
                )
            return
        if isinstance(action, SetSettlementAction):
            return
        if isinstance(action, ConfirmEntitiesAction) and all(
            assignment.field == "counter_account" for assignment in action.assignments
        ):
            return
        raise CsvImportStateError("Transfer validation requires relationship evidence")
    if validator_id is ReviewValidatorId.FX_SETTLEMENT:
        if isinstance(action, (SetCurrencyAction, SetSettlementAction)):
            return
        raise CsvImportStateError("FX validation received an unrelated action")
    if validator_id is ReviewValidatorId.DUPLICATE_DECISION:
        if not isinstance(action, DecideDuplicateAction):
            raise CsvImportStateError(
                "Duplicate validation requires a per-match decision"
            )
        if target_id != action.match_transaction_id:
            raise CsvImportStateError("Duplicate proposal target changed")
        if len(selected_rows) != 1:
            raise CsvImportStateError("Duplicate decisions require one source row")
        matches = (
            selected_rows[0].duplicate.get("matches", ())
            if isinstance(selected_rows[0].duplicate, Mapping)
            else ()
        )
        if not any(
            isinstance(value, Mapping)
            and str(value.get("transaction_id") or "") == action.match_transaction_id
            for value in matches
        ):
            raise CsvImportStateError("Duplicate candidate changed before review")
        return
    if validator_id is ReviewValidatorId.RECURRING_REVIEW:
        if not isinstance(action, ReviewRecurringAction):
            raise CsvImportStateError("Recurring validation requires a review action")
        if target_id != action.candidate_id:
            raise CsvImportStateError("Recurring candidate changed before review")
        return
    raise CsvImportStateError("Ledger correction requires explicit user input")


def _apply_registered_action(
    *,
    applicator_id: ReviewApplicatorId,
    rows: Sequence[CsvImportRow],
    mapping: Mapping[str, Any],
    entity_setup: Mapping[str, Any],
    action: CsvReviewAction,
    row_ids: Sequence[UUID],
    account_matches: Sequence[Mapping[str, Any]],
) -> ReviewActionProjection:
    """Dispatch exclusively through the applicator owned by the capability."""

    if applicator_id is ReviewApplicatorId.NEEDS_USER_ONLY:
        raise CsvImportStateError("Needs-you capabilities cannot apply actions")
    return apply_review_action(
        rows=rows,
        mapping=mapping,
        entity_setup=entity_setup,
        action=action,
        row_ids=row_ids,
        account_matches=account_matches,
    )


def _selected_projection_rows(
    projection: ReviewActionProjection,
    row_ids: Sequence[UUID],
) -> tuple[CsvImportRow, ...]:
    selected = frozenset(row_ids)
    rows = tuple(row for row in projection.rows if row.id in selected)
    if len(rows) != len(selected):
        raise CsvImportStateError("Review satisfier lost an affected CSV row")
    return rows


def _verify_transaction_effect(
    action: CsvReviewAction,
    projection: ReviewActionProjection,
    row_ids: Sequence[UUID],
) -> None:
    rows = _selected_projection_rows(projection, row_ids)
    if isinstance(action, ClassifyRowAction):
        for row in rows:
            data = row.normalized_data
            if data.get("transaction_type") != action.transaction_type:
                raise CsvImportStateError("Transaction classification was not applied")
            expected = (
                ("account", action.source_account),
                ("counter_account", action.destination_account),
                ("category", action.category),
            )
            for field, reference in expected:
                if reference is None:
                    continue
                if data.get(field) != _entity_row_value(reference):
                    raise CsvImportStateError(f"{field} assignment was not applied")
        return
    if isinstance(action, SetDispositionAction):
        if any(row.decision != action.decision for row in rows):
            raise CsvImportStateError("CSV disposition was not applied")
        return
    if isinstance(action, SetCurrencyAction):
        if any(
            str(row.normalized_data.get("currency") or "").upper() != action.currency
            for row in rows
        ):
            raise CsvImportStateError("CSV currency was not applied")
        return
    if isinstance(action, SetSettlementAction):
        _verify_settlement_effect(action, projection, row_ids)
        return
    if isinstance(action, ConfirmEntitiesAction):
        by_id = {row.id: row for row in rows}
        for assignment in action.assignments:
            row = by_id.get(assignment.row_id)
            if row is None or row.normalized_data.get(
                assignment.field
            ) != _entity_row_value(assignment.entity):
                raise CsvImportStateError("Entity confirmation was not applied")
        return
    raise CsvImportStateError("Transaction satisfier received an invalid action")


def _verify_settlement_effect(
    action: CsvReviewAction,
    projection: ReviewActionProjection,
    row_ids: Sequence[UUID],
) -> None:
    if isinstance(action, SetCurrencyAction):
        _verify_transaction_effect(action, projection, row_ids)
        return
    if not isinstance(action, SetSettlementAction):
        raise CsvImportStateError("Settlement satisfier received an invalid action")
    expected_amount = format(action.settled_amount, "f")
    if any(
        format(
            _decimal(row.normalized_data.get("settled_amount"), field="settled_amount"),
            "f",
        )
        != expected_amount
        or str(row.normalized_data.get("settled_currency") or "").upper()
        != action.settled_currency
        or row.normalized_data.get("settlement_confirmed") is not True
        for row in _selected_projection_rows(projection, row_ids)
    ):
        raise CsvImportStateError("Transfer settlement was not applied")


def _verify_duplicate_effect(
    action: CsvReviewAction,
    projection: ReviewActionProjection,
    row_ids: Sequence[UUID],
) -> None:
    if not isinstance(action, DecideDuplicateAction):
        raise CsvImportStateError("Duplicate satisfier received an invalid action")
    for row in _selected_projection_rows(projection, row_ids):
        matches = (
            row.duplicate.get("matches", ())
            if isinstance(row.duplicate, Mapping)
            else ()
        )
        match = next(
            (
                value
                for value in matches
                if isinstance(value, Mapping)
                and str(value.get("transaction_id") or "")
                == action.match_transaction_id
            ),
            None,
        )
        if match is None or match.get("decision") != action.decision:
            raise CsvImportStateError("Duplicate decision was not applied")


def _verify_recurring_effect(
    action: CsvReviewAction,
    projection: ReviewActionProjection,
) -> None:
    if not isinstance(action, ReviewRecurringAction):
        raise CsvImportStateError("Recurring satisfier received an invalid action")
    reviews = projection.mapping.get("recurring_reviews")
    review = reviews.get(action.candidate_id) if isinstance(reviews, Mapping) else None
    if not isinstance(review, Mapping):
        raise CsvImportStateError("Recurring review was not applied")
    if str(review.get("classification") or "") != action.classification:
        raise CsvImportStateError("Recurring classification was not applied")
    if tuple(sorted(review.get("confirmed_fields") or ())) != tuple(
        sorted(action.confirmed_fields)
    ):
        raise CsvImportStateError("Recurring confirmations were not applied")


def _verify_registered_action_effect(
    *,
    satisfier_id: ReviewSatisfierId,
    action: CsvReviewAction,
    projection: ReviewActionProjection,
    row_ids: Sequence[UUID],
) -> None:
    """Verify the action with the satisfier selected by its capability owner."""

    if satisfier_id is ReviewSatisfierId.MAPPING_READINESS:
        if not isinstance(action, UpdateMappingAction):
            raise CsvImportStateError("Mapping satisfier received an invalid action")
        if (
            projection.mapping != action.mapping
            or projection.reanalyze != action.reanalyze
        ):
            raise CsvImportStateError("Mapping update was not applied")
        return
    if satisfier_id in {
        ReviewSatisfierId.ACCOUNT_CURRENCY,
        ReviewSatisfierId.TRANSACTION_SEMANTICS,
        ReviewSatisfierId.CATEGORY_ASSIGNMENT,
        ReviewSatisfierId.TRANSFER_RELATIONSHIP,
    }:
        _verify_transaction_effect(action, projection, row_ids)
        return
    if satisfier_id is ReviewSatisfierId.FX_SETTLEMENT:
        _verify_settlement_effect(action, projection, row_ids)
        return
    if satisfier_id is ReviewSatisfierId.DUPLICATE_DECISION:
        _verify_duplicate_effect(action, projection, row_ids)
        return
    if satisfier_id is ReviewSatisfierId.RECURRING_REVIEW:
        _verify_recurring_effect(action, projection)
        return
    raise CsvImportStateError("Ledger Needs-you outcomes cannot be accepted")


def user_currency_action(currency: str) -> SetCurrencyAction:
    action = SetCurrencyAction(kind="set_currency", currency=currency)
    return action


def user_settlement_action(
    *,
    settled_amount: Decimal,
    settled_currency: str,
) -> SetSettlementAction:
    return SetSettlementAction(
        kind="set_settlement",
        settled_amount=settled_amount,
        settled_currency=settled_currency,
        confirmed=True,
    )


def with_user_currency_provenance(row: CsvImportRow) -> CsvImportRow:
    data = dict(row.normalized_data)
    data["_currency_provenance"] = CURRENCY_PROVENANCE_USER
    return replace(row, normalized_data=data)


__all__ = [
    "DUPLICATE_DECISIONS",
    "VALID_ROW_TRANSACTION_TYPES",
    "ReviewActionProjection",
    "apply_confirmed_account_currency",
    "apply_resolution_items",
    "apply_review_action",
    "apply_row_review_action",
    "assign_row_entity",
    "build_review_basis",
    "confirmed_account_currency",
    "duplicate_with_decision",
    "fingerprint_review_snapshot",
    "normalized_data_with_transaction_type",
    "required_assignment_currency",
    "review_action_ledger_entities",
    "review_basis_is_current",
    "review_basis_row_ids",
    "user_currency_action",
    "user_settlement_action",
    "validate_row_assignment",
    "with_user_currency_provenance",
]
