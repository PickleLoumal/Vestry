"""Capability-routed, proposal-only CSV Review Intelligence.

Every selected row is routed before the provider starts.  Exact deterministic
outcomes and structured Needs-you results are persisted immediately; only the
remaining semantic frontier enters one provider stream.  This module never
mutates the import draft or Ledger.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, cast

from vestry.imports.analysis import CsvImportAnalysisContext
from vestry.imports.contracts import (
    MAX_CSV_REVIEW_RESOLUTION_ROWS,
    CsvImportRow,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
)
from vestry.imports.normalization import source_external_id
from vestry.imports.recurring import (
    normalize_recurring_review,
    recurring_candidate_entries,
    recurring_review_confirmed_fields,
    recurring_review_is_complete,
    recurring_review_required_fields,
    suggested_recurring_review,
)
from vestry.imports.review_action_engine import (
    apply_review_action,
    build_review_basis,
    review_action_ledger_entities,
)
from vestry.imports.review_actions import (
    CSV_REVIEW_ACTION_CONTRACT_VERSION,
    AccountReference,
    CategoryReference,
    ClassifyRowAction,
    ConfirmEntitiesAction,
    CsvReviewAction,
    CsvReviewActionKind,
    DecideDuplicateAction,
    EntityAssignment,
    EntityReference,
    PendingAccountReference,
    PendingCategoryReference,
    RecurringClassification,
    RecurringReviewField,
    ReviewRecurringAction,
    ReviewRequiredInput,
    ReviewScope,
    SetCurrencyAction,
    SetDispositionAction,
    SetSettlementAction,
    UpdateMappingAction,
    build_review_recurring_action,
    dump_csv_review_action,
)
from vestry.imports.review_capabilities import (
    CSV_REVIEW_CAPABILITY_REGISTRY,
    ReviewCapabilityFrontier,
    ReviewCapabilityId,
    ReviewCapabilityScope,
    ReviewEvidenceProjectorId,
    ReviewResolutionMode,
    ReviewSignal,
    ReviewSignalKind,
    ReviewToolFamily,
    route_review_frontier,
)
from vestry.imports.review_resolution_agent import (
    CSV_RESOLUTION_AGENT_PROMPT_VERSION,
    ConfiguredCsvResolutionRuntime,
    CsvResolutionAcceptedOutcome,
    CsvResolutionActionOutcome,
    CsvResolutionCoordinator,
    CsvResolutionNeedsUserOutcome,
    CsvResolutionRuntime,
    CsvResolutionTerminal,
    CsvResolutionValidationError,
    CsvResolutionValidationResult,
)
from vestry.imports.row_readiness import compute_row_readiness, duplicate_decision
from vestry.logging import get_logger

logger = get_logger(__name__)

_CURRENCY_ONLY_CODES = frozenset(
    {
        "unresolved_account_currency",
        "currency_confirmation_required",
        "unsupported_currency",
        "missing_currency",
        "invalid_currency",
        "account_currency_mismatch",
    }
)
_MAPPING_CANONICAL_FIELDS = frozenset(
    {
        "date",
        "description",
        "amount",
        "currency",
        "account",
        "category",
        "external_id",
        "settled_amount",
        "settled_currency",
        "executed_fx_rate",
    }
)
_MAPPING_STRATEGIES = frozenset({"identity", "combine", "first_non_placeholder"})
_DIRECTION_VALUES = frozenset({"expense", "income", "transfer", "neutral", "exclude"})
_MAPPING_SOURCE_HEADER_HINTS = {
    "date": ("date", "time", "日期", "时间", "交易日", "记账日"),
    "amount": ("amount", "金额", "收入", "支出", "debit", "credit"),
    "currency": ("currency", "币种", "货币"),
}
_MAPPING_REQUIRED_FIELD_BY_SIGNAL = {
    "invalid_date": "date",
    "missing_date": "date",
    "invalid_amount": "amount",
    "missing_amount": "amount",
    "invalid_currency": "currency",
    "missing_currency": "currency",
}


class ReviewResolutionCapacityError(ValueError):
    """The public 500-row run boundary was exceeded."""


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionResult:
    items: tuple[CsvReviewResolutionItem, ...]
    row_statuses: dict[str, str]
    trajectory: tuple[dict[str, Any], ...]
    prompt_version: str = CSV_RESOLUTION_AGENT_PROMPT_VERSION

    def __iter__(self):
        yield self.items
        yield self.row_statuses


@dataclass(frozen=True, slots=True)
class _RecurringFrontier:
    candidate_id: str
    candidate_alias: str
    candidate: Mapping[str, Any]
    review: Mapping[str, Any] | None
    row_numbers: tuple[int, ...]
    pending_fields: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _RowFrontier:
    frontier: ReviewCapabilityFrontier
    blockers: tuple[Mapping[str, Any], ...]
    recurring: _RecurringFrontier | None

    @property
    def capability_ids(self) -> frozenset[ReviewCapabilityId]:
        return frozenset(
            group.capability.capability_id for group in self.frontier.groups
        )


ResolutionSink = Callable[..., Awaitable[None]]


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _decimal_string(value: Any, *, positive: bool = True) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite() or (positive and parsed <= 0):
        return None
    return format(parsed, "f")


def _entity_summary(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    return {
        key: item
        for key in (
            "id",
            "proposal_key",
            "name",
            "path",
            "type",
            "currency",
            "source_value",
        )
        if (item := value.get(key)) not in (None, "", [])
    }


def _normalized_entity_id(data: Mapping[str, Any], field: str) -> str:
    value = data.get(field)
    return str(value.get("id") or "").strip() if isinstance(value, Mapping) else ""


def _category_catalog(
    context: CsvImportAnalysisContext,
    category_matches: Sequence[Mapping[str, Any]],
) -> tuple[tuple[dict[str, Any], ...], dict[str, EntityReference]]:
    by_id = {item.category_id: item for item in context.categories}
    parents = {item.parent_id for item in context.categories if item.parent_id}

    def path_for(category_id: str) -> tuple[str, ...]:
        names: list[str] = []
        current = by_id.get(category_id)
        seen: set[str] = set()
        while current is not None and current.category_id not in seen:
            seen.add(current.category_id)
            names.append(current.name)
            current = by_id.get(current.parent_id or "")
        return tuple(reversed(names))

    records: list[dict[str, Any]] = []
    references: dict[str, EntityReference] = {}
    leaves = sorted(
        (item for item in context.categories if item.category_id not in parents),
        key=lambda item: item.category_id,
    )
    for index, category in enumerate(leaves):
        alias = f"c{index}"
        reference = CategoryReference(
            reference_kind="existing_category",
            id=category.category_id,
            name=category.name,
            path=path_for(category.category_id),
            transaction_type=category.category_type,
        )
        references[alias] = reference
        records.append(
            {
                "alias": alias,
                "id": reference.id,
                "name": reference.name,
                "path": list(reference.path),
                "transaction_type": reference.transaction_type,
                "reference_kind": reference.reference_kind,
            }
        )
    pending_by_key = {
        str(match.get("proposal_key") or ""): match
        for match in category_matches
        if str(match.get("resolution") or "") == "create"
        and str(match.get("proposal_key") or "").strip()
    }
    pending_paths = {
        key: tuple(
            str(value).strip() for value in match.get("path", ()) if str(value).strip()
        )
        for key, match in pending_by_key.items()
    }
    for index, proposal_key in enumerate(sorted(pending_by_key)):
        match = pending_by_key[proposal_key]
        path = pending_paths[proposal_key]
        category_type = str(match.get("category_type") or "").strip()
        name = str(match.get("entity_name") or (path[-1] if path else "")).strip()
        if not path or name != path[-1] or category_type not in {"expense", "income"}:
            continue
        if any(
            other_key != proposal_key
            and len(other_path) > len(path)
            and other_path[: len(path)] == path
            and str(pending_by_key[other_key].get("category_type") or "").strip()
            == category_type
            for other_key, other_path in pending_paths.items()
        ):
            continue
        alias = f"pc{index}"
        reference = PendingCategoryReference(
            reference_kind="pending_category",
            proposal_key=proposal_key,
            name=name,
            path=path,
            transaction_type=category_type,
        )
        references[alias] = reference
        records.append(
            {
                "alias": alias,
                "proposal_key": reference.proposal_key,
                "name": reference.name,
                "path": list(reference.path),
                "transaction_type": reference.transaction_type,
                "reference_kind": reference.reference_kind,
            }
        )
    return tuple(records), references


def _account_catalog(
    context: CsvImportAnalysisContext,
    account_matches: Sequence[Mapping[str, Any]],
) -> tuple[tuple[dict[str, Any], ...], dict[str, EntityReference]]:
    records: list[dict[str, Any]] = []
    references: dict[str, EntityReference] = {}
    for index, account in enumerate(
        sorted(context.accounts, key=lambda item: item.account_id)
    ):
        alias = f"a{index}"
        reference = AccountReference(
            reference_kind="existing_account",
            id=account.account_id,
            name=account.name,
            currency=account.currency,
        )
        references[alias] = reference
        records.append(
            {
                "alias": alias,
                "id": reference.id,
                "name": reference.name,
                "currency": reference.currency,
                "source_values": sorted(
                    {
                        str(match["source_value"])
                        for match in account_matches
                        if str(match.get("entity_id") or "") == account.account_id
                        and match.get("source_value")
                    }
                ),
                "institution": account.institution,
                "account_type": account.account_type,
                "card_last4": account.card_last4,
                "reference_kind": reference.reference_kind,
            }
        )
    pending_by_key = {
        str(match.get("proposal_key") or ""): match
        for match in account_matches
        if str(match.get("resolution") or "") == "create"
        and str(match.get("proposal_key") or "").strip()
    }
    for index, proposal_key in enumerate(sorted(pending_by_key)):
        match = pending_by_key[proposal_key]
        name = str(match.get("entity_name") or "").strip()
        currency = str(match.get("currency") or "").strip().upper()
        account_type = str(match.get("account_type") or "").strip()
        if (
            not name
            or len(currency) != 3
            or account_type not in {"asset", "liability", "credit_card"}
        ):
            continue
        raw_last4 = str(match.get("card_last4") or "").strip()
        card_last4 = raw_last4 if len(raw_last4) == 4 and raw_last4.isdigit() else None
        reference = PendingAccountReference(
            reference_kind="pending_account",
            proposal_key=proposal_key,
            name=name,
            currency=currency,
            account_type=account_type,
            card_last4=card_last4,
            card_network=(str(match.get("card_network") or "").strip() or None),
            statement_day=match.get("statement_day"),
            payment_due_day=match.get("payment_due_day"),
        )
        alias = f"pa{index}"
        references[alias] = reference
        records.append(
            {
                "alias": alias,
                **reference.model_dump(mode="json"),
            }
        )
    return tuple(records), references


def _mapped_source_value(
    row: CsvImportRow,
    mapping: Mapping[str, Any],
    canonical_field: str,
) -> str | None:
    rule = mapping.get(canonical_field)
    if not isinstance(rule, Mapping):
        return None
    columns = rule.get("columns") or rule.get("source_columns")
    if not isinstance(columns, Sequence) or isinstance(columns, (str, bytes)):
        column = str(rule.get("column") or "").strip()
        columns = (column,) if column else ()
    values = [
        str(row.raw_data.get(str(column)) or "").strip()
        for column in columns
        if str(row.raw_data.get(str(column)) or "").strip()
    ]
    return " / ".join(values) or None


def _mapped_evidence(row: CsvImportRow, mapping: Mapping[str, Any]) -> dict[str, Any]:
    evidence: dict[str, Any] = {}
    for canonical in _MAPPING_CANONICAL_FIELDS:
        value = _mapped_source_value(row, mapping, canonical)
        if value is not None:
            evidence[canonical] = value
    direction = mapping.get("direction")
    if isinstance(direction, Mapping):
        column = str(direction.get("column") or "").strip()
        source = str(row.raw_data.get(column) or "").strip() if column else ""
        if source:
            values = direction.get("values")
            evidence["direction"] = {
                "column": column,
                "value": source,
                "mapped_value": (
                    values.get(source) if isinstance(values, Mapping) else None
                ),
            }
    return evidence


def _mapping_fields_without_source_facts(
    *,
    aliases: Sequence[str],
    alias_to_row: Mapping[str, CsvImportRow],
    row_states: Mapping[str, _RowFrontier],
    mapping: Mapping[str, Any],
) -> tuple[str, ...]:
    """Find required canonical fields whose plausible source columns are empty."""

    required = {
        canonical
        for alias in aliases
        for group in row_states[alias].frontier.groups
        if group.capability.evidence_projector is ReviewEvidenceProjectorId.MAPPING_PLAN
        for signal in group.signals
        if (canonical := _MAPPING_REQUIRED_FIELD_BY_SIGNAL.get(signal.code)) is not None
    }
    missing: list[str] = []
    for canonical in sorted(required):
        if canonical == "currency":
            default_currency = str(mapping.get("default_currency") or "").upper()
            if len(default_currency) == 3:
                continue
        if any(
            _mapped_source_value(alias_to_row[alias], mapping, canonical) is not None
            for alias in aliases
        ):
            continue
        hints = _MAPPING_SOURCE_HEADER_HINTS[canonical]
        candidate_headers = {
            str(header)
            for alias in aliases
            for header in alias_to_row[alias].raw_data
            if any(hint in str(header).strip().casefold() for hint in hints)
        }
        if candidate_headers and any(
            str(alias_to_row[alias].raw_data.get(header) or "").strip()
            for alias in aliases
            for header in candidate_headers
        ):
            continue
        if candidate_headers:
            missing.append(canonical)
    return tuple(missing)


def _recurring_frontier(
    row: CsvImportRow,
    mapping: Mapping[str, Any],
) -> _RecurringFrontier | None:
    for index, (candidate_id, _kind, candidate, review) in enumerate(
        recurring_candidate_entries(mapping)
    ):
        row_numbers = tuple(
            dict.fromkeys(
                int(value) + 1
                for value in candidate.get("row_indexes", ())
                if str(value).lstrip("-").isdigit() and int(value) >= 0
            )
        )
        if not row_numbers or row_numbers[0] != row.row_number:
            continue
        classification = (
            str(review.get("classification") or "")
            if isinstance(review, Mapping)
            else str(_kind)
        )
        confirmed = set(recurring_review_confirmed_fields(review))
        pending = tuple(
            field if field.startswith("recurring_") else f"recurring_{field}"
            for field in recurring_review_required_fields(classification)
            if field not in confirmed
        )
        if not pending:
            return None
        return _RecurringFrontier(
            candidate_id=candidate_id,
            candidate_alias=f"rec{index}",
            candidate=candidate,
            review=review,
            row_numbers=row_numbers,
            pending_fields=pending,
        )
    return None


def _evidenced_recurring_reviews(
    *,
    mapping: Mapping[str, Any],
    recurring: _RecurringFrontier,
) -> tuple[dict[str, Any], ...]:
    """Return only complete, validator-acceptable recurring proposal variants."""

    variants: list[dict[str, Any]] = []
    for classification in ("subscription", "installment", "not_recurring"):
        suggested = suggested_recurring_review(
            mapping,
            candidate_id=recurring.candidate_id,
            classification=cast(RecurringClassification, classification),
        )
        if recurring_review_is_complete(suggested):
            variants.append(suggested)
    return tuple(variants)


def _row_frontier(
    row: CsvImportRow,
    *,
    mapping: Mapping[str, Any],
    account_matches: Sequence[Mapping[str, Any]],
) -> _RowFrontier:
    readiness = compute_row_readiness(row, account_matches=list(account_matches))
    blockers = tuple(
        value for value in readiness.get("blockers", ()) if isinstance(value, Mapping)
    )
    recurring = _recurring_frontier(row, mapping)
    frontier = route_review_frontier(
        issues=(
            value
            for value in row.issues
            if isinstance(value, Mapping)
            and not (
                value.get("code") == "possible_duplicate"
                and duplicate_decision(row) != "none"
            )
        ),
        blockers=blockers,
        recurring_fields=recurring.pending_fields if recurring is not None else (),
    )
    return _RowFrontier(frontier=frontier, blockers=blockers, recurring=recurring)


def _signals_for_capability(
    state: _RowFrontier,
    capability_id: ReviewCapabilityId,
) -> tuple[ReviewSignal, ...]:
    group = next(
        (
            group
            for group in state.frontier.groups
            if group.capability.capability_id is capability_id
        ),
        None,
    )
    return group.signals if group is not None else ()


def _confirmed_source_currency(
    row: CsvImportRow,
    *,
    account_references: Mapping[str, EntityReference],
    account_matches: Sequence[Mapping[str, Any]],
) -> str | None:
    account = row.normalized_data.get("account")
    if not isinstance(account, Mapping):
        return None
    account_id = str(account.get("id") or "").strip()
    if not account_id:
        return None
    for reference in account_references.values():
        if isinstance(reference, AccountReference) and reference.id == account_id:
            return reference.currency
    for match in account_matches:
        if str(match.get("entity_id") or "") == account_id:
            currency = str(match.get("currency") or "").strip().upper()
            if len(currency) == 3:
                return currency
    snapshot = str(account.get("currency") or "").strip().upper()
    return snapshot if len(snapshot) == 3 else None


def _duplicate_candidates(
    row: CsvImportRow,
    *,
    alias: str,
    context: CsvImportAnalysisContext,
    rows_by_number: Mapping[int, CsvImportRow],
    mapping: Mapping[str, Any],
) -> tuple[tuple[dict[str, Any], ...], dict[str, str]]:
    duplicate = row.duplicate if isinstance(row.duplicate, Mapping) else {}
    raw_matches = duplicate.get("matches")
    matches = (
        tuple(value for value in raw_matches if isinstance(value, Mapping))
        if isinstance(raw_matches, Sequence)
        and not isinstance(raw_matches, (str, bytes))
        else ()
    )
    by_id = {item.transaction_id: item for item in context.transactions}
    candidates: list[dict[str, Any]] = []
    aliases: dict[str, str] = {}
    for index, match in enumerate(matches):
        transaction_id = str(match.get("transaction_id") or "").strip()
        if not transaction_id:
            continue
        candidate_alias = f"d:{alias}:{index}"
        aliases[candidate_alias] = transaction_id
        hydrated = by_id.get(transaction_id)
        csv_number = transaction_id.removeprefix("csv-row:")
        staged = (
            rows_by_number.get(int(csv_number))
            if transaction_id.startswith("csv-row:") and csv_number.isdigit()
            else None
        )
        own_id = source_external_id(row.raw_data, mapping)
        staged_id = source_external_id(staged.raw_data, mapping) if staged else None
        candidates.append(
            {
                "alias": candidate_alias,
                **(
                    {"distinct_source_identity": True}
                    if own_id and staged_id and own_id != staged_id
                    else {}
                ),
                "transaction_id": transaction_id,
                **({"untrusted_source_row": dict(staged.raw_data)} if staged else {}),
                "kind": str(match.get("kind") or match.get("match_kind") or "unknown"),
                "confidence": match.get("confidence"),
                "decision": str(match.get("decision") or "none"),
                "date": str(
                    match.get("date")
                    or (hydrated.booked_on if hydrated is not None else "")
                ),
                "amount": _decimal_string(
                    match.get("amount")
                    if match.get("amount") is not None
                    else (hydrated.amount if hydrated is not None else None)
                ),
                "currency": str(
                    match.get("currency")
                    or (hydrated.currency if hydrated is not None else "")
                ).upper(),
                "description": str(
                    match.get("description")
                    or (hydrated.description if hydrated is not None else "")
                ),
                "account_id": (hydrated.account_id if hydrated is not None else None),
                "category_id": (hydrated.category_id if hydrated is not None else None),
                "transaction_type": (
                    hydrated.transaction_type if hydrated is not None else None
                ),
            }
        )
    return tuple(candidates), aliases


def _related_row_numbers(row: CsvImportRow) -> tuple[int, ...]:
    relationship = row.relationship if isinstance(row.relationship, Mapping) else {}
    return tuple(
        dict.fromkeys(
            int(value)
            for value in relationship.get("related_row_numbers", ())
            if isinstance(value, int) and value > 0 and value != row.row_number
        )
    )


_EXACT_RELATIONSHIP_STATUSES = frozenset(
    {"auto_resolved", "review_confirmed", "user_confirmed"}
)
_EXACT_COUNTER_LEG_STATUSES = frozenset(
    {*_EXACT_RELATIONSHIP_STATUSES, "mirrored_row_excluded"}
)


def _exact_settlement_pairs(
    row: CsvImportRow,
    *,
    rows_by_number: Mapping[int, CsvImportRow],
    account_references: Mapping[str, EntityReference],
) -> frozenset[tuple[str, str]]:
    """Return only exact settlement facts already bound to this transfer."""

    if str(row.normalized_data.get("transaction_type") or "") != "transfer":
        return frozenset()
    counter_account = row.normalized_data.get("counter_account")
    counter_identity = (
        str(
            counter_account.get("id") or counter_account.get("proposal_key") or ""
        ).strip()
        if isinstance(counter_account, Mapping)
        else ""
    )
    destination_currency = ""
    for reference in account_references.values():
        reference_identity = (
            reference.id
            if isinstance(reference, AccountReference)
            else (
                reference.proposal_key
                if isinstance(reference, PendingAccountReference)
                else ""
            )
        )
        if counter_identity and reference_identity == counter_identity:
            destination_currency = reference.currency
            break
    if not destination_currency and isinstance(counter_account, Mapping):
        destination_currency = (
            str(counter_account.get("currency") or "").strip().upper()
        )
    pairs: set[tuple[str, str]] = set()

    settled_amount = _decimal_string(row.normalized_data.get("settled_amount"))
    settled_currency = (
        str(row.normalized_data.get("settled_currency") or "").strip().upper()
    )
    if (
        settled_amount is not None
        and len(settled_currency) == 3
        and (not destination_currency or settled_currency == destination_currency)
    ):
        pairs.add((settled_amount, settled_currency))

    source_amount = _decimal_string(row.normalized_data.get("amount"))
    source_currency = str(row.normalized_data.get("currency") or "").strip().upper()
    if (
        source_amount is not None
        and len(source_currency) == 3
        and destination_currency == source_currency
    ):
        pairs.add((source_amount, source_currency))

    relationship = row.relationship if isinstance(row.relationship, Mapping) else {}
    if (
        str(relationship.get("status") or "") not in _EXACT_RELATIONSHIP_STATUSES
        or str(relationship.get("classification") or "") != "transfer"
    ):
        return frozenset(pairs)
    for row_number in _related_row_numbers(row):
        dependency = rows_by_number.get(row_number)
        if dependency is None:
            continue
        dependency_relationship = (
            dependency.relationship
            if isinstance(dependency.relationship, Mapping)
            else {}
        )
        if (
            str(dependency_relationship.get("status") or "")
            not in _EXACT_COUNTER_LEG_STATUSES
            or row.row_number not in _related_row_numbers(dependency)
        ):
            continue
        amount = _decimal_string(dependency.normalized_data.get("amount"))
        currency = str(dependency.normalized_data.get("currency") or "").strip().upper()
        if (
            amount is not None
            and len(currency) == 3
            and (not destination_currency or currency == destination_currency)
        ):
            pairs.add((amount, currency))
    return frozenset(pairs)


def _real_transfer_groups(
    alias_to_row: Mapping[str, CsvImportRow],
) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[dict[str, Any], ...]]]:
    alias_by_number = {row.row_number: alias for alias, row in alias_to_row.items()}
    groups: dict[str, tuple[str, ...]] = {}
    evidence: dict[str, tuple[dict[str, Any], ...]] = {}
    seen: set[tuple[str, ...]] = set()
    for alias, row in alias_to_row.items():
        member_aliases = tuple(
            dict.fromkeys(
                (
                    alias,
                    *(
                        alias_by_number[number]
                        for number in _related_row_numbers(row)
                        if number in alias_by_number
                    ),
                )
            )
        )
        canonical = tuple(sorted(member_aliases))
        if len(canonical) < 2 or canonical in seen:
            continue
        numbers = {alias_to_row[value].row_number for value in canonical}
        if not all(
            numbers - {alias_to_row[value].row_number}
            <= set(_related_row_numbers(alias_to_row[value]))
            for value in canonical
        ):
            continue
        seen.add(canonical)
        group_alias = f"tg{len(groups)}"
        groups[group_alias] = canonical
        evidence[group_alias] = tuple(
            {
                "row": value,
                "row_number": alias_to_row[value].row_number,
                "amount": _decimal_string(
                    alias_to_row[value].normalized_data.get("amount")
                ),
                "currency": alias_to_row[value].normalized_data.get("currency"),
                "transaction_type": alias_to_row[value].normalized_data.get(
                    "transaction_type"
                ),
                "account": _entity_summary(
                    alias_to_row[value].normalized_data.get("account")
                ),
                "relationship": dict(alias_to_row[value].relationship or {}),
            }
            for value in canonical
        )
    return groups, evidence


def _row_request(
    *,
    alias: str,
    row: CsvImportRow,
    state: _RowFrontier,
    mapping: Mapping[str, Any],
    dependency_rows: Sequence[CsvImportRow],
    duplicate_candidates: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    recurring = state.recurring
    capability_contracts = [
        {
            "capability_id": group.capability.capability_id.value,
            "evidence_projector": group.capability.evidence_projector.value,
            "validator": group.capability.validator.value,
            "applicator": group.capability.applicator.value,
            "satisfier": group.capability.satisfier.value,
            "required_input_contract": (group.capability.required_input_contract.value),
            "resolution_modes": [
                mode.value for mode in group.capability.resolution_modes
            ],
            "allowed_actions": [
                action.value for action in group.capability.allowed_actions
            ],
            "atomicity": group.capability.atomicity.value,
        }
        for group in state.frontier.groups
    ]
    return {
        "row_ref": {
            "model_alias": alias,
            "csv_row_number": row.row_number,
        },
        "row_number": row.row_number,
        "date": str(row.normalized_data.get("date") or ""),
        "description": str(row.normalized_data.get("description") or ""),
        "amount": _decimal_string(row.normalized_data.get("amount")),
        "currency": str(row.normalized_data.get("currency") or ""),
        "decision": row.decision,
        "transaction_type": str(row.normalized_data.get("transaction_type") or ""),
        "account": _entity_summary(row.normalized_data.get("account")),
        "category": _entity_summary(row.normalized_data.get("category")),
        "destination_account": _entity_summary(
            row.normalized_data.get("counter_account")
        ),
        "settlement": {
            "amount": _decimal_string(row.normalized_data.get("settled_amount")),
            "currency": row.normalized_data.get("settled_currency"),
            "confirmed": row.normalized_data.get("settlement_confirmed") is True,
            "executed_fx_rate": _decimal_string(
                row.normalized_data.get("executed_fx_rate")
            ),
        },
        "review_signals": [
            {
                "kind": signal.kind.value,
                "code": signal.code,
                "field": signal.field,
                "capability_id": group.capability.capability_id.value,
            }
            for group in state.frontier.groups
            for signal in group.signals
        ]
        + [
            {
                "kind": value.signal.kind.value,
                "code": value.signal.code,
                "field": value.signal.field,
                "capability_id": "unsupported_review_capability",
            }
            for value in state.frontier.unsupported
        ],
        "review_evidence": {
            "issues": [
                dict(issue) for issue in row.issues if isinstance(issue, Mapping)
            ],
            "readiness_blockers": [dict(value) for value in state.blockers],
            "recurring_fields": (
                list(recurring.pending_fields) if recurring is not None else []
            ),
        },
        "capability_contracts": capability_contracts,
        "mapped_source_evidence": _mapped_evidence(row, mapping),
        "relationship": dict(row.relationship or {}),
        "duplicate_candidates": [dict(value) for value in duplicate_candidates],
        "recurring_candidate": (
            {
                "alias": recurring.candidate_alias,
                "id": recurring.candidate_id,
                "candidate": dict(recurring.candidate),
                "review": dict(recurring.review or {}),
                "row_numbers": list(recurring.row_numbers),
                "pending_fields": list(recurring.pending_fields),
                "evidenced_reviews": list(
                    _evidenced_recurring_reviews(
                        mapping=mapping,
                        recurring=recurring,
                    )
                ),
            }
            if recurring is not None
            else None
        ),
        "read_only_dependencies": [
            {
                "row_number": value.row_number,
                "date": str(value.normalized_data.get("date") or ""),
                "description": str(value.normalized_data.get("description") or ""),
                "amount": _decimal_string(value.normalized_data.get("amount")),
                "currency": value.normalized_data.get("currency"),
                "transaction_type": value.normalized_data.get("transaction_type"),
                "account": _entity_summary(value.normalized_data.get("account")),
                "relationship": dict(value.relationship or {}),
            }
            for value in dependency_rows
        ],
        "untrusted_source_row": dict(row.raw_data),
    }


def _scope_for_action(
    action: CsvReviewAction,
    *,
    row_aliases: Sequence[str],
    alias_to_row: Mapping[str, CsvImportRow],
) -> tuple[ReviewScope, uuid.UUID | None, str | None]:
    row_ids = tuple(alias_to_row[value].id for value in row_aliases)
    if isinstance(action, UpdateMappingAction):
        return ReviewScope(kind="session", row_ids=(), target_id=None), None, None
    if isinstance(action, DecideDuplicateAction):
        return (
            ReviewScope(
                kind="duplicate_match",
                row_ids=(row_ids[0],),
                target_id=action.match_transaction_id,
            ),
            row_ids[0],
            None,
        )
    if isinstance(action, ReviewRecurringAction):
        return (
            ReviewScope(
                kind="recurring_candidate",
                row_ids=(row_ids[0],),
                target_id=action.candidate_id,
            ),
            row_ids[0],
            None,
        )
    if len(row_ids) > 1:
        group_key = hashlib.sha256(
            ":".join(sorted(str(value) for value in row_ids)).encode()
        ).hexdigest()[:24]
        return (
            ReviewScope(kind="row_group", row_ids=row_ids, target_id=group_key),
            row_ids[0],
            group_key,
        )
    return (
        ReviewScope(kind="row", row_ids=row_ids, target_id=None),
        row_ids[0],
        None,
    )


def _primary_capability_for_action(
    action: CsvReviewAction,
    *,
    candidate_ids: Sequence[ReviewCapabilityId],
) -> ReviewCapabilityId:
    preferred: tuple[ReviewCapabilityId, ...]
    if isinstance(action, UpdateMappingAction):
        preferred = (ReviewCapabilityId.MAPPING_PARSER,)
    elif isinstance(action, SetSettlementAction):
        preferred = (
            ReviewCapabilityId.FX_SETTLEMENT,
            ReviewCapabilityId.TRANSFER_RELATIONSHIP,
        )
    elif isinstance(action, SetCurrencyAction):
        preferred = (
            ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
            ReviewCapabilityId.FX_SETTLEMENT,
        )
    elif isinstance(action, DecideDuplicateAction):
        preferred = (ReviewCapabilityId.DUPLICATE,)
    elif isinstance(action, ReviewRecurringAction):
        preferred = (ReviewCapabilityId.RECURRING,)
    elif isinstance(action, SetDispositionAction):
        preferred = (ReviewCapabilityId.TYPE_SEMANTIC,)
    elif isinstance(action, ConfirmEntitiesAction):
        assignment_fields = {assignment.field for assignment in action.assignments}
        if "counter_account" in assignment_fields:
            preferred = (
                ReviewCapabilityId.TRANSFER_RELATIONSHIP,
                ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
            )
        elif assignment_fields == {"category"}:
            preferred = (ReviewCapabilityId.CATEGORY,)
        else:
            preferred = (ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,)
    elif isinstance(action, ClassifyRowAction):
        if action.destination_account is not None:
            preferred = (ReviewCapabilityId.TRANSFER_RELATIONSHIP,)
        elif action.category is not None:
            preferred = (
                ReviewCapabilityId.TYPE_SEMANTIC,
                ReviewCapabilityId.CATEGORY,
            )
        elif action.source_account is not None:
            preferred = (ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,)
        else:
            preferred = (ReviewCapabilityId.TYPE_SEMANTIC,)
    else:
        preferred = (ReviewCapabilityId.TYPE_SEMANTIC,)
    candidates = set(candidate_ids)
    return next(
        (value for value in preferred if value in candidates),
        preferred[0],
    )


def _basis_rows_for_aliases(
    aliases: Sequence[str],
    *,
    alias_to_row: Mapping[str, CsvImportRow],
    rows_by_number: Mapping[int, CsvImportRow],
    row_states: Mapping[str, _RowFrontier],
) -> tuple[CsvImportRow, ...]:
    selected: dict[uuid.UUID, CsvImportRow] = {}
    for alias in aliases:
        row = alias_to_row[alias]
        selected[row.id] = row
        numbers = set(_related_row_numbers(row))
        recurring = row_states[alias].recurring
        if recurring is not None:
            numbers.update(recurring.row_numbers)
        for number in numbers:
            dependency = rows_by_number.get(number)
            if dependency is not None:
                selected[dependency.id] = dependency
    return tuple(
        sorted(selected.values(), key=lambda value: (value.row_number, str(value.id)))
    )


def _new_item(
    *,
    run_id: uuid.UUID,
    session_id: uuid.UUID,
    session_version: int,
    capability_id: ReviewCapabilityId | str,
    row_aliases: Sequence[str],
    alias_to_row: Mapping[str, CsvImportRow],
    rows_by_number: Mapping[int, CsvImportRow],
    row_states: Mapping[str, _RowFrontier],
    mapping: Mapping[str, Any],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
    action: CsvReviewAction | None,
    required_input: ReviewRequiredInput | None,
    source: str,
    confidence: float | None,
    evidence: str,
    target: Mapping[str, Any] | None = None,
    atomic_group_id_override: str | None = None,
    session_scope: bool = False,
) -> CsvReviewResolutionItem:
    capability_value = (
        capability_id.value
        if isinstance(capability_id, ReviewCapabilityId)
        else str(capability_id)
    )
    if required_input is not None and isinstance(capability_id, ReviewCapabilityId):
        CSV_REVIEW_CAPABILITY_REGISTRY.validate_required_input_contract(
            capability_id=capability_id,
            fields=required_input.fields,
        )
    if action is not None:
        scope, row_id, atomic_group_id = _scope_for_action(
            action,
            row_aliases=row_aliases,
            alias_to_row=alias_to_row,
        )
        if isinstance(capability_id, ReviewCapabilityId):
            CSV_REVIEW_CAPABILITY_REGISTRY.validate_action_contract(
                capability_id=capability_id,
                action_kind=CsvReviewActionKind(action.kind),
                scope=ReviewCapabilityScope(scope.kind),
            )
    elif session_scope:
        scope = ReviewScope(kind="session", row_ids=(), target_id=None)
        row_id = None
        atomic_group_id = None
    else:
        row_ids = tuple(alias_to_row[value].id for value in row_aliases)
        if len(row_ids) > 1:
            scope = ReviewScope(
                kind="row_group",
                row_ids=row_ids,
                target_id=required_input.reason_code
                if required_input
                else "needs_user",
            )
            atomic_group_id = hashlib.sha256(
                ":".join(sorted(str(value) for value in row_ids)).encode()
            ).hexdigest()[:24]
        else:
            scope = ReviewScope(kind="row", row_ids=row_ids, target_id=None)
            atomic_group_id = None
        row_id = row_ids[0]
    basis_rows = _basis_rows_for_aliases(
        row_aliases,
        alias_to_row=alias_to_row,
        rows_by_number=rows_by_number,
        row_states=row_states,
    )
    basis = build_review_basis(
        session_version=session_version,
        mapping=mapping,
        rows=basis_rows,
        account_matches=account_matches,
        category_matches=category_matches,
        ledger_entities=review_action_ledger_entities(action),
        target={
            "capability_id": capability_value,
            "row_aliases": list(row_aliases),
            **dict(target or {}),
        },
    )
    outcome_payload = (
        {"action": dump_csv_review_action(action)}
        if action is not None
        else {
            "required_input": required_input.model_dump(mode="json")
            if required_input is not None
            else None
        }
    )
    idempotency_key = hashlib.sha256(
        _canonical_json(
            {
                "run_id": str(run_id),
                "capability_id": capability_value,
                "scope": scope.model_dump(mode="json"),
                "basis": basis.fingerprint,
                "atomic_group_id": atomic_group_id_override or atomic_group_id,
                **outcome_payload,
            }
        ).encode()
    ).hexdigest()
    now = datetime.now(UTC)
    return CsvReviewResolutionItem(
        id=uuid.uuid5(run_id, idempotency_key),
        run_id=run_id,
        session_id=session_id,
        row_id=row_id,
        capability_id=capability_value,
        scope=scope,
        action=action,
        required_input=required_input,
        source=source,
        confidence=confidence,
        evidence=evidence,
        basis=basis,
        contract_version=CSV_REVIEW_ACTION_CONTRACT_VERSION,
        idempotency_key=idempotency_key,
        atomic_group_id=atomic_group_id_override or atomic_group_id,
        status=(
            CsvReviewResolutionItemStatus.RESOLVED
            if action is not None
            else CsvReviewResolutionItemStatus.NEEDS_USER
        ),
        created_at=now,
        updated_at=now,
    )


def _outcome_id(
    family: ReviewToolFamily,
    row_aliases: Sequence[str],
    value: Mapping[str, Any],
    *,
    suffix: str,
) -> str:
    digest = hashlib.sha256(
        _canonical_json(
            {
                "family": family.value,
                "rows": list(row_aliases),
                "value": dict(value),
                "suffix": suffix,
            }
        ).encode()
    ).hexdigest()
    return f"{family.value}:{digest[:32]}"


def _validation_error(
    code: str,
    *,
    aliases: Sequence[str] = (),
    message: str | None = None,
) -> CsvResolutionValidationError:
    return CsvResolutionValidationError(
        row_aliases=tuple(aliases),
        code=code,
        message=message,
    )


async def resolve_selected_review_rows(
    *,
    run_id: uuid.UUID,
    session_id: uuid.UUID,
    session_version: int,
    rows: Sequence[CsvImportRow],
    context: CsvImportAnalysisContext,
    runtime: CsvResolutionRuntime,
    account_matches: Sequence[Mapping[str, Any]] = (),
    category_matches: Sequence[Mapping[str, Any]] = (),
    mapping: Mapping[str, Any] | None = None,
    dependency_rows: Sequence[CsvImportRow] = (),
    min_confidence: float | None = None,
    on_resolution_result: ResolutionSink | None = None,
) -> CsvReviewResolutionResult:
    """Resolve every selected review frontier without mutating staged rows."""

    from vestry.config import settings

    if not rows:
        return CsvReviewResolutionResult(items=(), row_statuses={}, trajectory=())
    if len(rows) > MAX_CSV_REVIEW_RESOLUTION_ROWS:
        raise ReviewResolutionCapacityError(
            f"Select at most {MAX_CSV_REVIEW_RESOLUTION_ROWS} reviews per AI run"
        )
    if len({row.id for row in rows}) != len(rows):
        raise ValueError("Selected CSV review rows must be unique")

    confidence_gate = (
        settings.csv_review_resolution_min_confidence
        if min_confidence is None
        else min_confidence
    )
    current_mapping = dict(mapping or {})
    ordered_rows = tuple(
        sorted(rows, key=lambda value: (value.row_number, str(value.id)))
    )
    alias_to_row = {f"r{index}": row for index, row in enumerate(ordered_rows)}
    rows_by_number = {row.row_number: row for row in (*dependency_rows, *ordered_rows)}
    row_states = {
        alias: _row_frontier(
            row,
            mapping=current_mapping,
            account_matches=account_matches,
        )
        for alias, row in alias_to_row.items()
    }
    account_catalog, account_references = _account_catalog(context, account_matches)
    category_catalog, category_references = _category_catalog(context, category_matches)
    duplicate_aliases: dict[str, dict[str, str]] = {}
    duplicate_evidence: dict[str, tuple[dict[str, Any], ...]] = {}
    for alias, row in alias_to_row.items():
        candidates, aliases = _duplicate_candidates(
            row,
            alias=alias,
            context=context,
            rows_by_number=rows_by_number,
            mapping=mapping,
        )
        duplicate_evidence[alias] = candidates
        duplicate_aliases[alias] = aliases

    transfer_group_members, transfer_group_evidence = _real_transfer_groups(
        alias_to_row
    )
    prebuilt_items: dict[str, list[CsvReviewResolutionItem]] = {
        alias: [] for alias in alias_to_row
    }
    suppressed_capabilities: dict[str, set[ReviewCapabilityId]] = {
        alias: set() for alias in alias_to_row
    }
    projected_rows = dict(alias_to_row)
    projected_mapping = dict(current_mapping)
    projected_entity_setup: dict[str, Any] = {}
    emitted_aliases: set[str] = set()
    all_items: list[CsvReviewResolutionItem] = []
    row_statuses: dict[str, str] = {}
    trajectory: list[dict[str, Any]] = []

    async def emit_terminal(
        aliases: Sequence[str],
        terminal_items: Sequence[CsvReviewResolutionItem],
        *,
        status: str | Mapping[str, str],
    ) -> None:
        distinct = tuple(dict.fromkeys(aliases))
        if not distinct or set(distinct) & emitted_aliases:
            raise RuntimeError("Every selected CSV row must emit exactly one terminal")
        affected = tuple(alias_to_row[alias].id for alias in distinct)
        items_tuple = tuple({item.id: item for item in terminal_items}.values())
        status_by_alias = (
            dict.fromkeys(distinct, status)
            if isinstance(status, str)
            else {alias: status[alias] for alias in distinct}
        )
        if "ready" in status_by_alias.values() and not any(
            item.action is not None for item in items_tuple
        ):
            raise RuntimeError(
                "A ready CSV review row must expose an actionable outcome"
            )
        if "needs_user" in status_by_alias.values() and not any(
            item.required_input is not None for item in items_tuple
        ):
            raise RuntimeError("A needs-user CSV review row must expose required input")
        statuses = {
            str(alias_to_row[alias].id): status_by_alias[alias] for alias in distinct
        }
        if on_resolution_result is not None:
            await on_resolution_result(
                affected_row_ids=affected,
                items=items_tuple,
                row_statuses=statuses,
            )
        emitted_aliases.update(distinct)
        all_items.extend(items_tuple)
        row_statuses.update(statuses)

    def make_required_item(
        alias: str,
        capability_id: ReviewCapabilityId | str,
        *,
        reason_code: str,
        fields: Sequence[str],
        prompt: str,
        evidence: str,
        target: Mapping[str, Any] | None = None,
    ) -> CsvReviewResolutionItem:
        required = ReviewRequiredInput(
            reason_code=reason_code,
            fields=tuple(dict.fromkeys(str(value) for value in fields)),
            prompt=prompt,
        )
        return _new_item(
            run_id=run_id,
            session_id=session_id,
            session_version=session_version,
            capability_id=capability_id,
            row_aliases=(alias,),
            alias_to_row=alias_to_row,
            rows_by_number=rows_by_number,
            row_states=row_states,
            mapping=current_mapping,
            account_matches=account_matches,
            category_matches=category_matches,
            action=None,
            required_input=required,
            source="deterministic",
            confidence=None,
            evidence=evidence,
            target=target,
        )

    def make_action_item(
        alias: str,
        capability_id: ReviewCapabilityId,
        action: CsvReviewAction,
        *,
        evidence: str,
        target: Mapping[str, Any] | None = None,
    ) -> CsvReviewResolutionItem:
        return _new_item(
            run_id=run_id,
            session_id=session_id,
            session_version=session_version,
            capability_id=capability_id,
            row_aliases=(alias,),
            alias_to_row=alias_to_row,
            rows_by_number=rows_by_number,
            row_states=row_states,
            mapping=current_mapping,
            account_matches=account_matches,
            category_matches=category_matches,
            action=action,
            required_input=None,
            source="deterministic",
            confidence=1.0,
            evidence=evidence,
            target=target,
        )

    # Route deterministic/Needs-you capability owners before the provider call.
    for alias, row in alias_to_row.items():
        if alias in emitted_aliases:
            continue
        state = row_states[alias]
        for unsupported in state.frontier.unsupported:
            logger.warning(
                "csv_review_unsupported_capability",
                run_id=str(run_id),
                row_id=str(row.id),
                code=unsupported.signal.code,
                signal_kind=unsupported.signal.kind.value,
            )
            prebuilt_items[alias].append(
                make_required_item(
                    alias,
                    "unsupported_review_capability",
                    reason_code="unsupported_review_capability",
                    fields=(unsupported.signal.field or unsupported.signal.code,),
                    prompt="This Review flag needs an explicit user decision.",
                    evidence="The signal has no registered capability owner.",
                    target={"unsupported_code": unsupported.signal.code},
                )
            )

        ledger_rejection_capabilities: set[ReviewCapabilityId] = set()
        for ledger_group in state.frontier.groups:
            capability_id = ledger_group.capability.capability_id
            for signal in ledger_group.signals:
                if (
                    signal.kind is not ReviewSignalKind.ISSUE
                    or signal.code != "ledger_rejected"
                ):
                    continue
                ledger_rejection_capabilities.add(capability_id)
        routed_ledger_owners = ledger_rejection_capabilities - {
            ReviewCapabilityId.LEDGER_PRECISION
        }
        if routed_ledger_owners:
            # Readiness also exposes a generic ledger_rejected blocker.  Its
            # structured issue is the source of truth.  Keep the stable owner
            # active and suppress only this duplicate generic blocker.
            suppressed_capabilities[alias].add(ReviewCapabilityId.LEDGER_PRECISION)

        for group in state.frontier.groups:
            capability_id = group.capability.capability_id
            projector_id = group.capability.evidence_projector
            if (
                projector_id is ReviewEvidenceProjectorId.LEDGER_REJECTION
                and routed_ledger_owners
            ):
                continue
            codes = {
                (
                    signal.reason_code
                    if signal.kind is ReviewSignalKind.ISSUE
                    and signal.code == "ledger_rejected"
                    and signal.reason_code
                    else signal.code
                )
                for signal in group.signals
            }
            if projector_id is ReviewEvidenceProjectorId.MAPPING_PLAN:
                fields = tuple(
                    dict.fromkeys(
                        signal.field
                        or _MAPPING_REQUIRED_FIELD_BY_SIGNAL.get(signal.code)
                        or signal.code
                        for signal in group.signals
                    )
                )
                missing_source_fields = _mapping_fields_without_source_facts(
                    aliases=(alias,),
                    alias_to_row=alias_to_row,
                    row_states=row_states,
                    mapping=current_mapping,
                )
                source_backed_invalid_fields = tuple(
                    dict.fromkeys(
                        canonical
                        for signal in group.signals
                        if signal.code.startswith(("invalid_", "missing_"))
                        if (
                            canonical := (
                                signal.field
                                or _MAPPING_REQUIRED_FIELD_BY_SIGNAL.get(signal.code)
                            )
                        )
                        if _mapped_source_value(row, current_mapping, canonical)
                        is not None
                    )
                )
                required_fields = missing_source_fields or source_backed_invalid_fields
                if required_fields:
                    reason_code = (
                        "mapping_source_required"
                        if missing_source_fields
                        else next(
                            (
                                signal.reason_code or signal.code
                                for signal in group.signals
                                if signal.reason_code or signal.code
                            ),
                            "invalid_source_value",
                        )
                    )
                    prebuilt_items[alias].append(
                        make_required_item(
                            alias,
                            capability_id,
                            reason_code=reason_code,
                            fields=required_fields,
                            prompt=(
                                f"CSV row {row.row_number} needs exact values for: "
                                f"{', '.join(required_fields)}. Enter the correct "
                                "values or exclude this row."
                            ),
                            evidence=(
                                "The server resolved this Review signal to one "
                                "source row, but the exact source value is absent "
                                "or invalid; changing the session mapping cannot "
                                "invent the missing fact."
                            ),
                            target={
                                "required_fields": list(required_fields),
                                "row_number": row.row_number,
                            },
                        )
                    )
                    suppressed_capabilities[alias].add(capability_id)
                continue

            if projector_id is ReviewEvidenceProjectorId.ACCOUNT_CURRENCY:
                if codes <= _CURRENCY_ONLY_CODES:
                    currency = _confirmed_source_currency(
                        row,
                        account_references=account_references,
                        account_matches=account_matches,
                    )
                    if currency is not None:
                        action = SetCurrencyAction(
                            kind="set_currency", currency=currency
                        )
                        prebuilt_items[alias].append(
                            make_action_item(
                                alias,
                                capability_id,
                                action,
                                evidence=(
                                    "Uses the selected source account's exact native "
                                    "currency; no reporting-currency default is used."
                                ),
                            )
                        )
                        projection = apply_review_action(
                            rows=(projected_rows[alias],),
                            mapping=projected_mapping,
                            entity_setup=projected_entity_setup,
                            action=action,
                            row_ids=(row.id,),
                            account_matches=account_matches,
                        )
                        projected_rows[alias] = projection.rows[0]
                        continue
            elif projector_id is ReviewEvidenceProjectorId.FX_SETTLEMENT_FACTS:
                amount = _decimal_string(row.normalized_data.get("settled_amount"))
                currency = str(
                    row.normalized_data.get("settled_currency") or ""
                ).upper()
                exact_pairs = _exact_settlement_pairs(
                    row,
                    rows_by_number=rows_by_number,
                    account_references=account_references,
                )
                if (
                    amount is not None
                    and len(currency) == 3
                    and (amount, currency) in exact_pairs
                ):
                    action = SetSettlementAction(
                        kind="set_settlement",
                        settled_amount=Decimal(amount),
                        settled_currency=currency,
                        confirmed=True,
                    )
                    prebuilt_items[alias].append(
                        make_action_item(
                            alias,
                            capability_id,
                            action,
                            evidence=(
                                "Confirms the exact settled amount and currency "
                                "already present in the source-derived row."
                            ),
                        )
                    )
                    projection = apply_review_action(
                        rows=(projected_rows[alias],),
                        mapping=projected_mapping,
                        entity_setup=projected_entity_setup,
                        action=action,
                        row_ids=(row.id,),
                        account_matches=account_matches,
                    )
                    projected_rows[alias] = projection.rows[0]
                elif not exact_pairs:
                    prebuilt_items[alias].append(
                        make_required_item(
                            alias,
                            capability_id,
                            reason_code="exact_settlement_required",
                            fields=("settled_amount", "settled_currency"),
                            prompt=(
                                "Enter the actual received amount and currency for "
                                "this transfer."
                            ),
                            evidence=(
                                "No exact source settlement or verified historical "
                                "rate is available; the model must not estimate it."
                            ),
                        )
                    )
                    suppressed_capabilities[alias].add(capability_id)

            elif projector_id is ReviewEvidenceProjectorId.RECURRING_CANDIDATE:
                recurring = state.recurring
                if recurring is None:
                    continue
                suggested = suggested_recurring_review(
                    current_mapping,
                    candidate_id=recurring.candidate_id,
                )
                if recurring_review_is_complete(suggested):
                    # The detector supplies exact candidate facts; choosing whether
                    # they describe a subscription, installment, or false positive
                    # is a semantic Review decision and therefore remains model-owned.
                    continue
                else:
                    confirmed = set(recurring_review_confirmed_fields(suggested))
                    missing = tuple(
                        field
                        for field in recurring_review_required_fields(
                            str(suggested.get("classification") or "")
                        )
                        if field not in confirmed
                    )
                    prebuilt_items[alias].append(
                        make_required_item(
                            alias,
                            capability_id,
                            reason_code="recurring_facts_required",
                            fields=missing,
                            prompt=(
                                "Confirm the missing recurring schedule or amount "
                                "facts."
                            ),
                            evidence=(
                                "The occurrence series does not contain every exact "
                                "number required by the recurring contract."
                            ),
                            target={
                                "candidate": dict(recurring.candidate),
                                "row_numbers": list(recurring.row_numbers),
                            },
                        )
                    )
                    suppressed_capabilities[alias].add(capability_id)

            elif projector_id is ReviewEvidenceProjectorId.LEDGER_REJECTION:
                ledger_signal = next(
                    (
                        signal
                        for signal in group.signals
                        if signal.kind is ReviewSignalKind.ISSUE
                        and signal.code == "ledger_rejected"
                    ),
                    None,
                )
                reason_code = (
                    ledger_signal.reason_code
                    if ledger_signal is not None and ledger_signal.reason_code
                    else (
                        "amount_precision"
                        if "amount_precision" in codes
                        else "ledger_rejected_unknown"
                    )
                )
                required_field = (
                    ledger_signal.field
                    if ledger_signal is not None and ledger_signal.field
                    else "commit"
                )
                fields = tuple(
                    dict.fromkeys(
                        signal.field or signal.code
                        for signal in group.signals
                        if signal.kind is ReviewSignalKind.ISSUE
                    )
                ) or (required_field,)
                ledger_target = (
                    {
                        "ledger_rejection": {
                            "reason_code": reason_code,
                            "field": ledger_signal.field or "commit",
                            "owner": ledger_signal.owner or capability_id.value,
                        }
                    }
                    if ledger_signal is not None
                    else None
                )
                prebuilt_items[alias].append(
                    make_required_item(
                        alias,
                        capability_id,
                        reason_code=reason_code,
                        fields=fields,
                        prompt="Correct the exact value rejected by the Ledger.",
                        evidence=(
                            "Ledger precision and posting errors cannot be cleared "
                            "without correcting their owning source fact."
                        ),
                        target=ledger_target,
                    )
                )
                suppressed_capabilities[alias].add(capability_id)

            elif projector_id is ReviewEvidenceProjectorId.TRANSFER_RELATIONSHIP:
                source_amount = _decimal_string(row.normalized_data.get("amount"))
                source_currency = str(row.normalized_data.get("currency") or "").upper()
                counter_account = row.normalized_data.get("counter_account")
                destination_currency = (
                    str(counter_account.get("currency") or "").upper()
                    if isinstance(counter_account, Mapping)
                    else ""
                )
                if (
                    codes == {"same_currency_transfer_amount_mismatch"}
                    and source_amount is not None
                    and Decimal(source_amount) > 0
                    and len(source_currency) == 3
                    and destination_currency == source_currency
                ):
                    action = SetSettlementAction(
                        kind="set_settlement",
                        settled_amount=Decimal(source_amount),
                        settled_currency=source_currency,
                        confirmed=True,
                    )
                    prebuilt_items[alias].append(
                        make_action_item(
                            alias,
                            capability_id,
                            action,
                            evidence=(
                                "A same-currency transfer must settle at the exact "
                                "source amount; both account currencies are confirmed."
                            ),
                        )
                    )
                    projection = apply_review_action(
                        rows=(projected_rows[alias],),
                        mapping=projected_mapping,
                        entity_setup=projected_entity_setup,
                        action=action,
                        row_ids=(row.id,),
                        account_matches=account_matches,
                    )
                    projected_rows[alias] = projection.rows[0]
                    continue
                unselected_related = set(_related_row_numbers(row)) - {
                    value.row_number for value in ordered_rows
                }
                if unselected_related:
                    prebuilt_items[alias].append(
                        make_required_item(
                            alias,
                            capability_id,
                            reason_code="linked_rows_must_be_selected",
                            fields=("related_rows",),
                            prompt=(
                                "Select every linked transfer row and resolve them "
                                "together."
                            ),
                            evidence=(
                                "A real relationship includes rows outside this "
                                "user-authorized selection."
                            ),
                            target={"related_row_numbers": sorted(unselected_related)},
                        )
                    )
                    suppressed_capabilities[alias].add(capability_id)

    def current_model_capabilities(
        alias: str,
        *,
        row_map: Mapping[str, CsvImportRow] | None = None,
        mapping_value: Mapping[str, Any] | None = None,
        suppressed: Mapping[str, set[ReviewCapabilityId]] | None = None,
    ) -> frozenset[ReviewCapabilityId]:
        if alias in emitted_aliases:
            return frozenset()
        selected_row = (row_map or projected_rows)[alias]
        if selected_row.decision == "exclude":
            return frozenset()
        current = _row_frontier(
            selected_row,
            mapping=mapping_value or projected_mapping,
            account_matches=account_matches,
        ).capability_ids
        return frozenset(
            value
            for value in current
            if value not in (suppressed or suppressed_capabilities)[alias]
            and CSV_REVIEW_CAPABILITY_REGISTRY.supports_mode(
                value,
                ReviewResolutionMode.MODEL,
            )
        )

    model_aliases = tuple(
        alias for alias in alias_to_row if current_model_capabilities(alias)
    )
    for alias in tuple(alias_to_row):
        if alias in model_aliases:
            continue
        if not prebuilt_items[alias]:
            issue_codes = tuple(
                dict.fromkeys(
                    str(issue.get("code") or "").strip()
                    for issue in alias_to_row[alias].issues
                    if str(issue.get("code") or "").strip()
                )
            )
            prebuilt_items[alias].append(
                make_required_item(
                    alias,
                    "unsupported_review_capability",
                    reason_code="unsupported_review_capability",
                    fields=issue_codes or ("review",),
                    prompt=(
                        "This review has no registered resolution action; "
                        "choose the correct value."
                    ),
                    evidence=(
                        "The capability router found no legal action for the "
                        "remaining review frontier."
                    ),
                )
            )
        status = (
            "needs_user"
            if any(item.required_input is not None for item in prebuilt_items[alias])
            else "ready"
        )
        await emit_terminal((alias,), prebuilt_items[alias], status=status)

    if not model_aliases:
        return CsvReviewResolutionResult(
            items=tuple(all_items),
            row_statuses=row_statuses,
            trajectory=tuple(trajectory),
        )

    row_requests: dict[str, dict[str, Any]] = {}
    for alias in model_aliases:
        row = alias_to_row[alias]
        state = row_states[alias]
        dependency_numbers = set(_related_row_numbers(row))
        if state.recurring is not None:
            dependency_numbers.update(state.recurring.row_numbers)
        dependencies = tuple(
            rows_by_number[number]
            for number in sorted(dependency_numbers)
            if number in rows_by_number and number != row.row_number
        )
        row_requests[alias] = _row_request(
            alias=alias,
            row=row,
            state=state,
            mapping=current_mapping,
            dependency_rows=dependencies,
            duplicate_candidates=duplicate_evidence[alias],
        )
        active_projectors = {
            CSV_REVIEW_CAPABILITY_REGISTRY.get(capability_id).evidence_projector
            for capability_id in current_model_capabilities(alias)
        }
        if active_projectors & {
            ReviewEvidenceProjectorId.FX_SETTLEMENT_FACTS,
            ReviewEvidenceProjectorId.TRANSFER_RELATIONSHIP,
        }:
            row_requests[alias]["exact_settlement_candidates"] = [
                {"amount": amount, "currency": currency}
                for amount, currency in sorted(
                    _exact_settlement_pairs(
                        row,
                        rows_by_number=rows_by_number,
                        account_references=account_references,
                    )
                )
            ]
        row_requests[alias]["required_capability_ids"] = [
            value.value
            for value in sorted(
                current_model_capabilities(alias), key=lambda value: value.value
            )
        ]

    routed_tool_families: set[ReviewToolFamily] = {ReviewToolFamily.NEEDS_USER_OUTCOME}
    for alias in model_aliases:
        for capability_id in current_model_capabilities(alias):
            routed_tool_families.update(
                CSV_REVIEW_CAPABILITY_REGISTRY.get(capability_id).tool_families
            )

    def canonical_required_input(
        alias: str,
        proposed: ReviewRequiredInput,
        *,
        reason_code: str | None = None,
    ) -> ReviewRequiredInput:
        signals = tuple(
            signal
            for group in _row_frontier(
                projected_rows[alias],
                mapping=projected_mapping,
                account_matches=account_matches,
            ).frontier.groups
            for signal in group.signals
        )
        fields = (
            tuple(
                dict.fromkeys(
                    signal.field
                    or _MAPPING_REQUIRED_FIELD_BY_SIGNAL.get(signal.code)
                    or signal.code
                    for signal in signals
                )
            )
            or proposed.fields
        )
        canonical_reason = reason_code or next(
            (
                signal.reason_code or signal.code
                for signal in signals
                if signal.reason_code or signal.code
            ),
            proposed.reason_code,
        )
        return ReviewRequiredInput(
            reason_code=canonical_reason,
            fields=fields,
            prompt=(
                f"CSV row {alias_to_row[alias].row_number} needs exact values for: "
                f"{', '.join(fields)}. Enter the correct values or exclude this row."
            ),
        )

    def apply_actions_locally(
        actions: Sequence[tuple[tuple[str, ...], CsvReviewAction]],
        *,
        row_map: dict[str, CsvImportRow],
        mapping_value: dict[str, Any],
        entity_setup: dict[str, Any],
    ) -> tuple[dict[str, CsvImportRow], dict[str, Any], dict[str, Any]]:
        next_rows = dict(row_map)
        next_mapping = dict(mapping_value)
        next_setup = dict(entity_setup)
        for aliases, action in actions:
            target_rows = tuple(next_rows[value] for value in aliases)
            projection = apply_review_action(
                rows=target_rows,
                mapping=next_mapping,
                entity_setup=next_setup,
                action=action,
                row_ids=(
                    ()
                    if isinstance(action, UpdateMappingAction)
                    else tuple(value.id for value in target_rows)
                ),
                account_matches=account_matches,
            )
            for alias, row in zip(aliases, projection.rows, strict=True):
                next_rows[alias] = row
            next_mapping = projection.mapping
            next_setup = projection.entity_setup
        return next_rows, next_mapping, next_setup

    def action_outcome(
        *,
        family: ReviewToolFamily,
        aliases: Sequence[str],
        action: CsvReviewAction,
        confidence: float,
        evidence: str,
        suffix: str,
    ) -> CsvResolutionActionOutcome:
        return CsvResolutionActionOutcome(
            outcome_id=_outcome_id(
                family,
                aliases,
                dump_csv_review_action(action),
                suffix=suffix,
            ),
            row_aliases=tuple(aliases),
            action=action,
            confidence=confidence,
            evidence=evidence,
        )

    def validate_proposals(
        family: ReviewToolFamily,
        proposals: tuple[dict[str, Any], ...],
    ) -> CsvResolutionValidationResult:
        nonlocal projected_rows, projected_mapping, projected_entity_setup

        local_rows = dict(projected_rows)
        local_mapping = dict(projected_mapping)
        local_setup = dict(projected_entity_setup)
        local_suppressed = {
            alias: set(values) for alias, values in suppressed_capabilities.items()
        }
        accepted: list[CsvResolutionAcceptedOutcome] = []
        touched: list[str] = []
        planned_actions: list[tuple[tuple[str, ...], CsvReviewAction]] = []
        errors: list[CsvResolutionValidationError] = []

        for index, proposal in enumerate(proposals):
            confidence = float(proposal.get("confidence") or 0.0)
            evidence = str(proposal.get("evidence") or "").strip()
            if (
                family is not ReviewToolFamily.NEEDS_USER_OUTCOME
                and confidence < confidence_gate
            ):
                proposal_aliases = tuple(
                    dict.fromkeys(
                        (
                            *(
                                (str(proposal.get("row") or ""),)
                                if str(proposal.get("row") or "")
                                else ()
                            ),
                            *(
                                str(value)
                                for value in proposal.get("rows", ())
                                if str(value)
                            ),
                            *(
                                str(value.get("row") or "")
                                for value in proposal.get("assignments", ())
                                if isinstance(value, Mapping)
                                and str(value.get("row") or "")
                            ),
                        )
                    )
                )
                if not proposal_aliases or any(
                    alias not in model_aliases for alias in proposal_aliases
                ):
                    errors.append(
                        _validation_error(
                            "confidence_below_threshold",
                            aliases=proposal_aliases,
                        )
                    )
                    continue
                proposed_required = ReviewRequiredInput(
                    reason_code="confidence_below_threshold",
                    fields=("review_decision",),
                    prompt=(
                        "Confirm the proposed Review decision; the model could not "
                        "support it with sufficient confidence."
                    ),
                )
                for alias in proposal_aliases:
                    required = canonical_required_input(
                        alias,
                        proposed_required,
                        reason_code="confidence_below_threshold",
                    )
                    accepted.append(
                        CsvResolutionNeedsUserOutcome(
                            outcome_id=_outcome_id(
                                ReviewToolFamily.NEEDS_USER_OUTCOME,
                                (alias,),
                                required.model_dump(mode="json"),
                                suffix=f"low-confidence:{index}:{alias}",
                            ),
                            row_aliases=(alias,),
                            required_input=required,
                            evidence=evidence or "Model confidence was below the gate.",
                        )
                    )
                touched.extend(proposal_aliases)
                for alias in proposal_aliases:
                    local_suppressed[alias].update(
                        current_model_capabilities(
                            alias,
                            row_map=local_rows,
                            mapping_value=local_mapping,
                            suppressed=local_suppressed,
                        )
                    )
                continue

            if family is ReviewToolFamily.NEEDS_USER_OUTCOME:
                aliases = tuple(str(value) for value in proposal.get("rows", ()))
                if not aliases or any(alias not in model_aliases for alias in aliases):
                    errors.append(
                        _validation_error("unknown_row_alias", aliases=aliases)
                    )
                    continue
                proposed_required = ReviewRequiredInput.model_validate(
                    proposal.get("required_input"), strict=False
                )
                for alias in aliases:
                    required = canonical_required_input(alias, proposed_required)
                    accepted.append(
                        CsvResolutionNeedsUserOutcome(
                            outcome_id=_outcome_id(
                                family,
                                (alias,),
                                required.model_dump(mode="json"),
                                suffix=f"{index}:{alias}",
                            ),
                            row_aliases=(alias,),
                            required_input=required,
                            evidence=evidence or "Exact source facts are unavailable.",
                        )
                    )
                touched.extend(aliases)
                for alias in aliases:
                    local_suppressed[alias].update(
                        current_model_capabilities(
                            alias,
                            row_map=local_rows,
                            mapping_value=local_mapping,
                            suppressed=local_suppressed,
                        )
                    )
                continue

            if family in {
                ReviewToolFamily.TRANSACTION_RESOLUTION,
                ReviewToolFamily.TRANSFER_GROUP,
            }:
                alias = str(proposal.get("row") or "")
                if alias not in model_aliases:
                    errors.append(
                        _validation_error("unknown_row_alias", aliases=(alias,))
                    )
                    continue
                transaction_type = str(proposal.get("transaction_type") or "")
                if transaction_type not in {"expense", "income", "transfer"}:
                    errors.append(
                        _validation_error("invalid_transaction_type", aliases=(alias,))
                    )
                    continue
                group_alias = str(proposal.get("transfer_group") or "")
                aliases = (
                    transfer_group_members.get(group_alias, ())
                    if family is ReviewToolFamily.TRANSFER_GROUP
                    else (alias,)
                )
                if family is ReviewToolFamily.TRANSFER_GROUP:
                    submitted = {str(value.get("row") or "") for value in proposals}
                    if not aliases or submitted != set(aliases):
                        errors.append(
                            _validation_error(
                                "invalid_transfer_group", aliases=tuple(submitted)
                            )
                        )
                        continue
                source = account_references.get(
                    str(proposal.get("source_account") or "")
                )
                category = category_references.get(str(proposal.get("category") or ""))
                destination = account_references.get(
                    str(proposal.get("destination_account") or "")
                )
                source = source if isinstance(source, AccountReference) else None
                category = category if isinstance(category, CategoryReference) else None
                destination = (
                    destination if isinstance(destination, AccountReference) else None
                )
                if proposal.get("source_account") and source is None:
                    errors.append(
                        _validation_error("unknown_source_account", aliases=(alias,))
                    )
                    continue
                if proposal.get("category") and category is None:
                    errors.append(
                        _validation_error("unknown_category", aliases=(alias,))
                    )
                    continue
                if proposal.get("destination_account") and destination is None:
                    errors.append(
                        _validation_error(
                            "unknown_destination_account", aliases=(alias,)
                        )
                    )
                    continue
                if (
                    transaction_type in {"expense", "income"}
                    and category is not None
                    and category.transaction_type != transaction_type
                ):
                    errors.append(
                        _validation_error("category_type_mismatch", aliases=(alias,))
                    )
                    continue
                if (
                    transaction_type == "transfer"
                    and source is not None
                    and destination is not None
                    and source.id == destination.id
                ):
                    errors.append(
                        _validation_error("same_transfer_account", aliases=(alias,))
                    )
                    continue

                current_caps = current_model_capabilities(
                    alias,
                    row_map=local_rows,
                    mapping_value=local_mapping,
                    suppressed=local_suppressed,
                )
                current_row = local_rows[alias]
                current_data = current_row.normalized_data
                current_type = str(current_data.get("transaction_type") or "")
                type_changes = transaction_type != current_type
                semantic_transfer_allowed = (
                    ReviewCapabilityId.TYPE_SEMANTIC in current_caps
                    and type_changes
                    and transaction_type == "transfer"
                )
                semantic_category_allowed = (
                    category is not None
                    and ReviewCapabilityId.TYPE_SEMANTIC in current_caps
                    and type_changes
                    and transaction_type in {"expense", "income"}
                    and category.transaction_type == transaction_type
                )

                if (
                    source is not None
                    and source.id == _normalized_entity_id(current_data, "account")
                    and not current_caps
                    & {
                        ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
                        ReviewCapabilityId.TRANSFER_RELATIONSHIP,
                    }
                ):
                    source = None
                if (
                    category is not None
                    and category.id == _normalized_entity_id(current_data, "category")
                    and ReviewCapabilityId.CATEGORY not in current_caps
                    and not semantic_category_allowed
                ):
                    category = None
                if (
                    destination is not None
                    and destination.id
                    == _normalized_entity_id(current_data, "counter_account")
                    and ReviewCapabilityId.TRANSFER_RELATIONSHIP not in current_caps
                ):
                    destination = None

                unauthorized_fields: list[str] = []
                if (
                    source is not None
                    and not semantic_transfer_allowed
                    and not current_caps
                    & {
                        ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY,
                        ReviewCapabilityId.TRANSFER_RELATIONSHIP,
                    }
                ):
                    unauthorized_fields.append("source_account")
                if (
                    category is not None
                    and ReviewCapabilityId.CATEGORY not in current_caps
                    and not semantic_category_allowed
                ):
                    unauthorized_fields.append("category")
                if (
                    destination is not None
                    and ReviewCapabilityId.TRANSFER_RELATIONSHIP not in current_caps
                    and not semantic_transfer_allowed
                ):
                    unauthorized_fields.append("destination_account")
                if type_changes and not (
                    ReviewCapabilityId.TYPE_SEMANTIC in current_caps
                    or (
                        transaction_type == "transfer"
                        and ReviewCapabilityId.TRANSFER_RELATIONSHIP in current_caps
                    )
                ):
                    unauthorized_fields.append("transaction_type")
                if unauthorized_fields:
                    errors.append(
                        _validation_error(
                            "fields_outside_review_frontier",
                            aliases=(alias,),
                            message=(
                                "The proposal attempted to change fields not owned by "
                                "this row's Review frontier: "
                                f"{', '.join(unauthorized_fields)}"
                            ),
                        )
                    )
                    continue

                actions: list[CsvReviewAction] = []
                if (
                    ReviewCapabilityId.TYPE_SEMANTIC in current_caps
                    and destination is None
                    and (
                        type_changes
                        or all(
                            value is None for value in (source, category, destination)
                        )
                    )
                ):
                    actions.append(
                        ClassifyRowAction(
                            kind="classify_row",
                            transaction_type=transaction_type,
                            category=category if semantic_category_allowed else None,
                        )
                    )
                    if semantic_category_allowed:
                        category = None
                if destination is not None:
                    actions.append(
                        ClassifyRowAction(
                            kind="classify_row",
                            transaction_type="transfer",
                            source_account=source,
                            destination_account=destination,
                        )
                    )
                    source = None
                if source is not None:
                    if current_type not in {"expense", "income", "transfer"}:
                        errors.append(
                            _validation_error(
                                "source_account_requires_current_type", aliases=(alias,)
                            )
                        )
                        continue
                    actions.append(
                        ClassifyRowAction(
                            kind="classify_row",
                            transaction_type=current_type,
                            source_account=source,
                        )
                    )
                if category is not None:
                    if current_type not in {"expense", "income"}:
                        errors.append(
                            _validation_error(
                                "category_requires_current_type", aliases=(alias,)
                            )
                        )
                        continue
                    if category.transaction_type != current_type:
                        errors.append(
                            _validation_error(
                                "category_type_mismatch", aliases=(alias,)
                            )
                        )
                        continue
                    actions.append(
                        ClassifyRowAction(
                            kind="classify_row",
                            transaction_type=current_type,
                            category=category,
                        )
                    )
                proposed_currency = str(proposal.get("currency") or "").upper()
                current_currency = str(current_data.get("currency") or "").upper()
                if proposed_currency and proposed_currency != current_currency:
                    exact_currencies = {
                        str(
                            local_rows[alias].normalized_data.get("currency") or ""
                        ).upper(),
                        *(
                            reference.currency
                            for reference in (source, destination)
                            if reference is not None
                        ),
                    }
                    if proposed_currency not in exact_currencies:
                        errors.append(
                            _validation_error(
                                "currency_not_in_evidence", aliases=(alias,)
                            )
                        )
                        continue
                    actions.append(
                        SetCurrencyAction(
                            kind="set_currency", currency=proposed_currency
                        )
                    )
                settlement_fields = (
                    proposal.get("settled_amount"),
                    proposal.get("settled_currency"),
                    proposal.get("settlement_confirmed"),
                )
                if any(value is not None for value in settlement_fields):
                    amount = _decimal_string(settlement_fields[0])
                    currency = str(settlement_fields[1] or "").upper()
                    if (
                        amount is None
                        or len(currency) != 3
                        or settlement_fields[2] is not True
                    ):
                        errors.append(
                            _validation_error("incomplete_settlement", aliases=(alias,))
                        )
                        continue
                    exact_pairs = _exact_settlement_pairs(
                        local_rows[alias],
                        rows_by_number=rows_by_number,
                        account_references=account_references,
                    )
                    if (amount, currency) not in exact_pairs:
                        errors.append(
                            _validation_error(
                                "settlement_not_in_evidence", aliases=(alias,)
                            )
                        )
                        continue
                    actions.append(
                        SetSettlementAction(
                            kind="set_settlement",
                            settled_amount=Decimal(amount),
                            settled_currency=currency,
                            confirmed=True,
                        )
                    )
                if (
                    semantic_transfer_allowed
                    and destination is not None
                    and current_data.get("settled_amount") is None
                    and not any(value is not None for value in settlement_fields)
                ):
                    transfer = next(
                        action
                        for action in actions
                        if isinstance(action, ClassifyRowAction)
                        and action.transaction_type == "transfer"
                    )
                    source_currency = (
                        transfer.source_account.currency
                        if transfer.source_account
                        else str(
                            (current_data.get("account") or {}).get("currency") or ""
                        )
                    )
                    amount = _decimal_string(current_data.get("amount"))
                    if (
                        amount is not None
                        and source_currency == current_currency
                        and destination.currency == current_currency
                    ):
                        # The same-currency ledger contract fixes the counter-leg
                        # at the source amount. Include it in the proposal that the
                        # user approves, rather than spawning an artificial FX review.
                        actions.append(
                            SetSettlementAction(
                                kind="set_settlement",
                                settled_amount=Decimal(amount),
                                settled_currency=current_currency,
                                confirmed=True,
                            )
                        )
                if not actions:
                    errors.append(
                        _validation_error("proposal_has_no_action", aliases=(alias,))
                    )
                    continue
                for action_index, action in enumerate(actions):
                    accepted.append(
                        action_outcome(
                            family=family,
                            aliases=(alias,),
                            action=action,
                            confidence=confidence,
                            evidence=evidence,
                            suffix=f"{index}:{action_index}:{alias}",
                        )
                    )
                    planned_actions.append(((alias,), action))
                touched.extend(aliases)

            elif family is ReviewToolFamily.DISPOSITION:
                alias = str(proposal.get("row") or "")
                if (
                    alias not in model_aliases
                    or ReviewCapabilityId.TYPE_SEMANTIC
                    not in current_model_capabilities(
                        alias,
                        row_map=local_rows,
                        mapping_value=local_mapping,
                        suppressed=local_suppressed,
                    )
                ):
                    errors.append(
                        _validation_error("disposition_not_allowed", aliases=(alias,))
                    )
                    continue
                action = SetDispositionAction(
                    kind="set_disposition", decision=str(proposal["decision"])
                )
                accepted.append(
                    action_outcome(
                        family=family,
                        aliases=(alias,),
                        action=action,
                        confidence=confidence,
                        evidence=evidence,
                        suffix=str(index),
                    )
                )
                planned_actions.append(((alias,), action))
                touched.append(alias)

            elif family is ReviewToolFamily.DUPLICATE_DECISION:
                alias = str(proposal.get("row") or "")
                match_alias = str(proposal.get("match") or "")
                transaction_id = duplicate_aliases.get(alias, {}).get(match_alias)
                if alias not in model_aliases or transaction_id is None:
                    errors.append(
                        _validation_error("unknown_duplicate_match", aliases=(alias,))
                    )
                    continue
                action = DecideDuplicateAction(
                    kind="decide_duplicate",
                    match_transaction_id=transaction_id,
                    decision=str(proposal["decision"]),
                )
                accepted.append(
                    action_outcome(
                        family=family,
                        aliases=(alias,),
                        action=action,
                        confidence=confidence,
                        evidence=evidence,
                        suffix=str(index),
                    )
                )
                planned_actions.append(((alias,), action))
                touched.append(alias)

            elif family is ReviewToolFamily.RECURRING_REVIEW:
                alias = str(proposal.get("row") or "")
                recurring = (
                    row_states.get(alias).recurring if alias in row_states else None
                )
                if (
                    recurring is None
                    or str(proposal.get("candidate") or "") != recurring.candidate_alias
                ):
                    errors.append(
                        _validation_error(
                            "unknown_recurring_candidate", aliases=(alias,)
                        )
                    )
                    continue
                try:
                    normalized = normalize_recurring_review(
                        mapping=local_mapping,
                        candidate_id=recurring.candidate_id,
                        classification=str(proposal.get("classification") or ""),
                        details=(
                            proposal.get("details")
                            if isinstance(proposal.get("details"), Mapping)
                            else {}
                        ),
                        confirmed_fields=tuple(
                            str(value) for value in proposal.get("confirmed_fields", ())
                        ),
                    )
                    classification = cast(
                        RecurringClassification,
                        str(normalized["classification"]),
                    )
                    grounded = suggested_recurring_review(
                        local_mapping,
                        candidate_id=recurring.candidate_id,
                        classification=classification,
                    )
                except ValueError as exc:
                    errors.append(
                        _validation_error(
                            "invalid_recurring_review",
                            aliases=(alias,),
                            message=str(exc),
                        )
                    )
                    continue
                if not recurring_review_is_complete(grounded):
                    errors.append(
                        _validation_error(
                            "recurring_facts_required",
                            aliases=(alias,),
                            message=(
                                "The selected recurring classification lacks exact "
                                "detector or user-confirmed facts."
                            ),
                        )
                    )
                    continue
                if normalized != grounded:
                    errors.append(
                        _validation_error(
                            "recurring_review_not_grounded",
                            aliases=(alias,),
                            message=(
                                "Recurring details and confirmations must exactly "
                                "match the immutable candidate evidence."
                            ),
                        )
                    )
                    continue
                action = build_review_recurring_action(
                    candidate_id=recurring.candidate_id,
                    classification=classification,
                    details=dict(normalized.get("details") or {}),
                    confirmed_fields=cast(
                        tuple[RecurringReviewField, ...],
                        tuple(
                            str(value)
                            for value in normalized.get("confirmed_fields", ())
                        ),
                    ),
                )
                accepted.append(
                    action_outcome(
                        family=family,
                        aliases=(alias,),
                        action=action,
                        confidence=confidence,
                        evidence=evidence,
                        suffix=str(index),
                    )
                )
                planned_actions.append(((alias,), action))
                touched.append(alias)

            elif family is ReviewToolFamily.MAPPING_RESOLUTION:
                aliases = tuple(str(value) for value in proposal.get("rows", ()))
                if not aliases or any(alias not in model_aliases for alias in aliases):
                    errors.append(
                        _validation_error("unknown_row_alias", aliases=aliases)
                    )
                    continue
                patch = proposal.get("mapping")
                fields = patch.get("fields") if isinstance(patch, Mapping) else None
                if not isinstance(fields, Sequence) or isinstance(fields, (str, bytes)):
                    errors.append(
                        _validation_error("invalid_mapping_patch", aliases=aliases)
                    )
                    continue
                next_mapping = dict(local_mapping)
                known_headers = {
                    str(key) for row in ordered_rows for key in row.raw_data
                }
                valid = True
                for field in fields:
                    if not isinstance(field, Mapping):
                        valid = False
                        break
                    canonical = str(field.get("canonical_field") or "")
                    columns = tuple(
                        str(value) for value in field.get("source_columns", ())
                    )
                    strategy = str(field.get("strategy") or "identity")
                    if (
                        canonical not in _MAPPING_CANONICAL_FIELDS
                        or not columns
                        or not set(columns) <= known_headers
                        or strategy not in _MAPPING_STRATEGIES
                    ):
                        valid = False
                        break
                    rule: dict[str, Any] = {
                        "column": columns[0],
                        "source_columns": list(columns),
                        "strategy": strategy,
                        "confirmed": True,
                    }
                    if len(columns) > 1:
                        rule["columns"] = list(columns)
                    if canonical == "amount":
                        rule["mode"] = "signed"
                    next_mapping[canonical] = rule
                direction = (
                    patch.get("direction") if isinstance(patch, Mapping) else None
                )
                if isinstance(direction, Mapping):
                    column = str(direction.get("column") or "")
                    values = direction.get("values")
                    if (
                        column not in known_headers
                        or not isinstance(values, Mapping)
                        or not values
                        or any(
                            str(value) not in _DIRECTION_VALUES
                            for value in values.values()
                        )
                    ):
                        valid = False
                    else:
                        next_mapping["direction"] = {
                            "column": column,
                            "values": {
                                str(key): str(value) for key, value in values.items()
                            },
                            "amount_sign": "absolute",
                            "confirmed": True,
                        }
                if not valid:
                    errors.append(
                        _validation_error("mapping_patch_not_grounded", aliases=aliases)
                    )
                    continue
                action = UpdateMappingAction(
                    kind="update_mapping", mapping=next_mapping, reanalyze=True
                )
                accepted.append(
                    action_outcome(
                        family=family,
                        aliases=aliases,
                        action=action,
                        confidence=confidence,
                        evidence=evidence,
                        suffix=str(index),
                    )
                )
                planned_actions.append((aliases, action))
                touched.extend(aliases)

            elif family is ReviewToolFamily.ENTITY_CONFIRMATION:
                entity_kind = str(proposal.get("entity_kind") or "")
                raw_assignments = proposal.get("assignments")
                if entity_kind not in {"account", "category"} or not isinstance(
                    raw_assignments, Sequence
                ):
                    errors.append(_validation_error("invalid_entity_confirmation"))
                    continue
                assignments: list[EntityAssignment] = []
                aliases: list[str] = []
                valid = True
                for raw in raw_assignments:
                    if not isinstance(raw, Mapping):
                        valid = False
                        break
                    alias = str(raw.get("row") or "")
                    field = str(raw.get("field") or "")
                    source_value = str(raw.get("source_value") or "").strip()
                    entity_alias = str(raw.get("entity") or "")
                    allowed_fields = (
                        {"account", "counter_account"}
                        if entity_kind == "account"
                        else {"category"}
                    )
                    if (
                        alias not in model_aliases
                        or field not in allowed_fields
                        or not source_value
                    ):
                        valid = False
                        break
                    expected_source = _mapped_source_value(
                        alias_to_row[alias], current_mapping, field
                    )
                    if expected_source is None and field == "counter_account":
                        counter = alias_to_row[alias].normalized_data.get(
                            "counter_account"
                        )
                        if isinstance(counter, Mapping):
                            expected_source = str(
                                counter.get("source_value") or counter.get("name") or ""
                            ).strip()
                    if expected_source != source_value:
                        valid = False
                        break
                    if entity_kind == "account":
                        entity = account_references.get(entity_alias)
                    else:
                        entity = category_references.get(entity_alias)
                    if entity is None:
                        valid = False
                        break
                    assignments.append(
                        EntityAssignment(
                            row_id=alias_to_row[alias].id,
                            field=field,
                            source_value=source_value,
                            entity=entity,
                        )
                    )
                    aliases.append(alias)
                if not valid or not assignments:
                    errors.append(
                        _validation_error(
                            "entity_confirmation_not_grounded", aliases=aliases
                        )
                    )
                    continue
                action = ConfirmEntitiesAction(
                    kind="confirm_entities",
                    entity_kind=entity_kind,
                    assignments=tuple(assignments),
                )
                unique_aliases = tuple(dict.fromkeys(aliases))
                accepted.append(
                    action_outcome(
                        family=family,
                        aliases=unique_aliases,
                        action=action,
                        confidence=confidence,
                        evidence=evidence,
                        suffix=str(index),
                    )
                )
                planned_actions.append((unique_aliases, action))
                touched.extend(unique_aliases)

            else:
                errors.append(_validation_error("unsupported_tool_family"))

        if errors:
            return CsvResolutionValidationResult(errors=tuple(errors))
        try:
            local_rows, local_mapping, local_setup = apply_actions_locally(
                planned_actions,
                row_map=local_rows,
                mapping_value=local_mapping,
                entity_setup=local_setup,
            )
        except (ValueError, TypeError) as exc:
            return CsvResolutionValidationResult(
                errors=(
                    _validation_error(
                        "action_validation_failed",
                        aliases=tuple(dict.fromkeys(touched)),
                        message=str(exc),
                    ),
                )
            )

        if family is ReviewToolFamily.MAPPING_RESOLUTION and any(
            isinstance(action, UpdateMappingAction)
            for _aliases, action in planned_actions
        ):
            # A mapping proposal is intentionally verified by the reanalysis
            # triggered after Apply.  The proposal itself is the actionable
            # terminal; requiring stale pre-reanalysis row issues to disappear here
            # would incorrectly convert a valid mapping fix into Failed.
            completed = tuple(dict.fromkeys(touched))
        else:
            completed = tuple(
                alias
                for alias in dict.fromkeys(touched)
                if not current_model_capabilities(
                    alias,
                    row_map=local_rows,
                    mapping_value=local_mapping,
                    suppressed=local_suppressed,
                )
            )
        projected_rows = local_rows
        projected_mapping = local_mapping
        projected_entity_setup = local_setup
        suppressed_capabilities.clear()
        suppressed_capabilities.update(local_suppressed)
        return CsvResolutionValidationResult(
            accepted_outcomes=tuple(accepted),
            completed_aliases=completed,
        )

    def item_for_outcome(
        outcome: CsvResolutionAcceptedOutcome,
        *,
        atomic_group_id: str | None = None,
    ) -> CsvReviewResolutionItem:
        candidate_ids = tuple(
            dict.fromkeys(
                capability_id
                for alias in outcome.row_aliases
                for capability_id in row_states[alias].capability_ids
            )
        )
        if isinstance(outcome, CsvResolutionActionOutcome):
            capability_id = _primary_capability_for_action(
                outcome.action,
                candidate_ids=candidate_ids,
            )
            target: dict[str, Any] = {"outcome_id": outcome.outcome_id}
            if isinstance(outcome.action, DecideDuplicateAction):
                alias = outcome.row_aliases[0]
                candidate = next(
                    (
                        value
                        for value in duplicate_evidence[alias]
                        if str(value.get("transaction_id") or "")
                        == outcome.action.match_transaction_id
                    ),
                    None,
                )
                if candidate is None:
                    raise RuntimeError(
                        "Accepted duplicate outcome lost its immutable candidate"
                    )
                target["duplicate_candidate"] = dict(candidate)
            return _new_item(
                run_id=run_id,
                session_id=session_id,
                session_version=session_version,
                capability_id=capability_id,
                row_aliases=outcome.row_aliases,
                alias_to_row=alias_to_row,
                rows_by_number=rows_by_number,
                row_states=row_states,
                mapping=current_mapping,
                account_matches=account_matches,
                category_matches=category_matches,
                action=outcome.action,
                required_input=None,
                source="resolution_agent",
                confidence=outcome.confidence,
                evidence=outcome.evidence,
                target=target,
                atomic_group_id_override=atomic_group_id,
            )
        capability_id = (
            candidate_ids[0] if candidate_ids else ReviewCapabilityId.LEDGER_PRECISION
        )
        return _new_item(
            run_id=run_id,
            session_id=session_id,
            session_version=session_version,
            capability_id=capability_id,
            row_aliases=outcome.row_aliases,
            alias_to_row=alias_to_row,
            rows_by_number=rows_by_number,
            row_states=row_states,
            mapping=current_mapping,
            account_matches=account_matches,
            category_matches=category_matches,
            action=None,
            required_input=outcome.required_input,
            source="resolution_agent",
            confidence=None,
            evidence=outcome.evidence,
            target={"outcome_id": outcome.outcome_id},
            session_scope=False,
        )

    async def on_terminal(terminal: CsvResolutionTerminal) -> None:
        terminal_aliases = frozenset(terminal.row_aliases)
        transfer_group_alias = next(
            (
                group_alias
                for group_alias, members in transfer_group_members.items()
                if len(members) > 1 and frozenset(members) == terminal_aliases
            ),
            None,
        )
        atomic_group_id = (
            hashlib.sha256(f"transfer:{transfer_group_alias}".encode()).hexdigest()[:24]
            if transfer_group_alias is not None
            else None
        )
        model_items = tuple(
            item_for_outcome(outcome, atomic_group_id=atomic_group_id)
            for outcome in terminal.outcomes
        )
        deterministic_items = tuple(
            item for alias in terminal.row_aliases for item in prebuilt_items[alias]
        )
        terminal_items = (*deterministic_items, *model_items)
        if not terminal_items:
            terminal_items = tuple(
                make_required_item(
                    alias,
                    "unsupported_review_capability",
                    reason_code="unsupported_review_capability",
                    fields=("review",),
                    prompt=(
                        "This review has no registered resolution action; "
                        "choose the correct value."
                    ),
                    evidence=(
                        "The model returned no outcome for the routed review frontier."
                    ),
                )
                for alias in terminal.row_aliases
            )
        needs_user_aliases = {
            alias
            for outcome in terminal.outcomes
            if isinstance(outcome, CsvResolutionNeedsUserOutcome)
            for alias in outcome.row_aliases
        }
        status_by_alias = {
            alias: "needs_user" if alias in needs_user_aliases else "ready"
            for alias in terminal.row_aliases
        }
        await emit_terminal(
            terminal.row_aliases, terminal_items, status=status_by_alias
        )

    coordinator = CsvResolutionCoordinator(
        runtime=runtime,
        row_requests=row_requests,
        catalogs={
            "accounts": account_catalog,
            "categories": category_catalog,
        },
        transfer_groups=transfer_group_evidence,
        tool_families=tuple(routed_tool_families),
        validate_proposals=validate_proposals,
        on_terminal=on_terminal,
    )
    result = await coordinator.resolve(
        aliases=model_aliases,
        metadata={
            "run_id": str(run_id),
            "session_id": str(session_id),
        },
    )
    trajectory.extend(result.trajectory)
    for alias in result.incomplete_aliases:
        if alias in emitted_aliases:
            continue
        await emit_terminal((alias,), prebuilt_items[alias], status="failed")
        trajectory.append(
            {
                "kind": "provider_incomplete",
                "row": alias,
                "prompt_version": CSV_RESOLUTION_AGENT_PROMPT_VERSION,
            }
        )
    if emitted_aliases != set(alias_to_row):
        missing = sorted(set(alias_to_row) - emitted_aliases)
        raise RuntimeError("CSV resolver lost terminal rows: " + ", ".join(missing))
    return CsvReviewResolutionResult(
        items=tuple(all_items),
        row_statuses=row_statuses,
        trajectory=tuple(trajectory),
    )


__all__ = [
    "ConfiguredCsvResolutionRuntime",
    "CsvReviewResolutionResult",
    "ReviewResolutionCapacityError",
    "resolve_selected_review_rows",
]
