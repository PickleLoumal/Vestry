"""Persistence interfaces for CSV import sessions."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert

from vestry.imports.contracts import (
    CsvImportCommitClaim,
    CsvImportRow,
    CsvImportRowPage,
    CsvImportSession,
    CsvImportStatus,
    CsvReviewResolutionDispatchClaim,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
    CsvReviewResolutionRun,
    CsvReviewResolutionRunStatus,
    csv_review_resolution_selection_hash,
)
from vestry.imports.errors import (
    CsvImportNotFoundError,
    CsvImportStateError,
    CsvImportVersionConflictError,
)
from vestry.imports.fx_preflight import cross_currency_transfer_issue
from vestry.imports.ledger_precheck import (
    apply_ledger_precheck,
    ledger_rejected_issue,
)
from vestry.imports.matching import ExistingAccount
from vestry.imports.models import (
    CsvImportAuditModel,
    CsvImportBlobModel,
    CsvImportProfileModel,
    CsvImportRowModel,
    CsvImportSessionModel,
    CsvReviewResolutionItemModel,
    CsvReviewResolutionRowModel,
    CsvReviewResolutionRunModel,
)
from vestry.imports.normalization import (
    CURRENCY_PROVENANCE_ACCOUNT,
    CURRENCY_PROVENANCE_CSV_AMOUNT,
    CURRENCY_PROVENANCE_CSV_COLUMN,
    CURRENCY_PROVENANCE_REVIEW,
    CURRENCY_PROVENANCE_USER,
    explicit_currency_from_csv,
)
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.recurring import (
    pending_recurring_review_count,
    recurring_candidate_entries,
    recurring_candidate_row_groups_from_mapping,
    with_recurring_review,
)
from vestry.imports.row_readiness import (
    compute_row_readiness,
    count_rows_to_review,
    row_needs_status_review,
    row_readiness_complete,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel, CreditCardProfileModel
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.imports.parser import CsvProfile

logger = get_logger(__name__)


_HIGH_CONFIDENCE_THRESHOLD = 0.90
_MEDIUM_CONFIDENCE_THRESHOLD = 0.70
_TRANSACTION_TYPES = ("expense", "income", "transfer")
_RESOLUTION_FILTERS = (
    "unprocessed",
    "resolved",
    "applied",
    "needs_user",
    "failed",
)
_RESOLUTION_FILTER_STATUSES = {
    # AI proposed fixes ready to review/accept.
    "resolved": frozenset({"ready"}),
    # Accepted AI fixes applied to the row.
    "applied": frozenset({"accepted"}),
    # AI could not propose a safe fix — distinct from hard resolver failures.
    "needs_user": frozenset({"needs_user", "stale"}),
    "failed": frozenset({"failed"}),
}
_COMPLETED_RESOLUTION_ROW_STATUSES = frozenset({"ready", "needs_user"})
_STALE_PROCESSING_ERROR = (
    "Background processing was interrupted. Retry this import to continue."
)
_STALE_RESOLUTION_ERROR = "AI review resolution was interrupted. Select the rows again."
_IN_PROGRESS_STATUSES = frozenset(
    {
        CsvImportStatus.QUEUED,
        CsvImportStatus.PARSING,
        CsvImportStatus.ANALYZING,
        CsvImportStatus.COMMITTING,
    }
)
_ANALYSIS_IN_PROGRESS_STATUSES = frozenset(
    {
        CsvImportStatus.QUEUED,
        CsvImportStatus.PARSING,
        CsvImportStatus.ANALYZING,
    }
)


def _validate_completed_resolution_row_statuses(
    selected_row_ids: Iterable[UUID],
    row_statuses: Mapping[str, str],
) -> None:
    expected = {str(row_id) for row_id in selected_row_ids}
    actual = set(row_statuses)
    if actual != expected:
        raise CsvImportStateError(
            "Completed review resolution must report one status per selected row"
        )
    if any(
        status not in _COMPLETED_RESOLUTION_ROW_STATUSES
        for status in row_statuses.values()
    ):
        raise CsvImportStateError(
            "Completed review resolution has an invalid row status"
        )


def _resolution_status_matches(
    status: str | None,
    resolution_status: str,
) -> bool:
    if resolution_status == "unprocessed":
        return status is None or status == "unprocessed"
    return status in _RESOLUTION_FILTER_STATUSES.get(resolution_status, ())


def _resolution_status_sql(column: Any, resolution_status: str) -> Any:
    if resolution_status == "unprocessed":
        return column.is_(None) | (column == "unprocessed")
    statuses = _RESOLUTION_FILTER_STATUSES.get(resolution_status, ())
    return column.in_(tuple(statuses) or ("__invalid_resolution_status__",))


def _resolution_bucket_sql(column: Any) -> Any:
    return case(
        (column.is_(None) | (column == "unprocessed"), "unprocessed"),
        (column == "ready", "resolved"),
        (column == "accepted", "applied"),
        (column.in_(("needs_user", "stale")), "needs_user"),
        (column == "failed", "failed"),
        else_=None,
    )


def _resolution_status_counts(
    row_ids: Iterable[UUID],
    latest_statuses: dict[UUID, str],
) -> dict[str, int]:
    counts = dict.fromkeys(_RESOLUTION_FILTERS, 0)
    for row_id in row_ids:
        status = latest_statuses.get(row_id)
        for resolution_filter in _RESOLUTION_FILTERS:
            if _resolution_status_matches(status, resolution_filter):
                counts[resolution_filter] += 1
                break
    return counts


def _row_transaction_type(row: CsvImportRow) -> str:
    return str(row.normalized_data.get("transaction_type") or "expense")


def _transaction_type_counts(rows: Iterable[CsvImportRow]) -> dict[str, int]:
    counts = dict.fromkeys(_TRANSACTION_TYPES, 0)
    for row in rows:
        transaction_type = _row_transaction_type(row)
        if transaction_type in counts:
            counts[transaction_type] += 1
    return counts


def _group_recurring_rows(
    rows: Iterable[CsvImportRow],
    *,
    mapping: Mapping[str, Any],
    review_status: str | None = None,
) -> list[CsvImportRow]:
    """Project matching occurrence rows into one representative per series."""

    by_number = {row.row_number: row for row in rows}
    grouped: list[CsvImportRow] = []
    for row_numbers in recurring_candidate_row_groups_from_mapping(
        mapping,
        review_status=review_status,
    ):
        representative = next(
            (
                by_number[row_number]
                for row_number in row_numbers
                if row_number in by_number
            ),
            None,
        )
        if representative is not None:
            grouped.append(representative)
    return grouped


def _in_progress_statuses_for_operation(
    operation: str,
) -> frozenset[CsvImportStatus]:
    if operation == "analysis":
        return _ANALYSIS_IN_PROGRESS_STATUSES
    if operation == "commit":
        return frozenset({CsvImportStatus.COMMITTING})
    raise ValueError(f"Unsupported CSV import operation: {operation}")


def _validate_row_assignment(
    rows: list[CsvImportRow],
    *,
    field: str,
    entity: dict[str, Any],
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
        for row in rows:
            transaction_type = str(
                row.normalized_data.get("transaction_type") or ""
            ).strip()
            if transaction_type != "transfer":
                raise CsvImportStateError(
                    "Only transfer rows can be assigned a destination account"
                )
        return
    if field != "category":
        return
    category_type = str(entity.get("type") or "").strip()
    for row in rows:
        transaction_type = str(
            row.normalized_data.get("transaction_type") or ""
        ).strip()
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


def _ensure_rows_are_unposted(rows: Iterable[CsvImportRow]) -> None:
    if any(row.transaction_id is not None for row in rows):
        raise CsvImportStateError("Already imported CSV rows cannot be edited")


def _needs_currency_confirmation(issues: tuple[dict[str, Any], ...]) -> bool:
    return any(
        issue.get("code") == "currency_confirmation_required" for issue in issues
    )


def _required_assignment_currency(assignment: Mapping[str, Any]) -> str:
    currency = str(assignment.get("currency") or "").strip().upper()
    if len(currency) != 3:
        raise CsvImportStateError(
            "Confirmed account currency is missing; return to File setup"
        )
    return currency


def _confirmed_account_currency(
    entity: object,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> str | None:
    """Return an authoritative native currency only for a confirmed account."""

    if not isinstance(entity, Mapping):
        return None
    entity_id = str(entity.get("id") or "").strip()
    if not entity_id:
        # A proposal-card currency is still editable.  It becomes authoritative
        # only after account confirmation materializes/reuses a ledger account.
        return None
    for match in account_matches:
        if str(match.get("entity_id") or "").strip() != entity_id:
            continue
        currency = str(match.get("currency") or "").strip().upper()
        if len(currency) == 3:
            return currency
    snapshot = str(entity.get("currency") or "").strip().upper()
    if len(snapshot) == 3:
        return snapshot
    return None


_SOURCE_SETTLEMENT_FIELDS = (
    "settled_amount",
    "settled_currency",
    "settlement_confirmed",
    "original_amount",
    "original_currency",
    "_settlement_source",
)


def _apply_confirmed_account_currency(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
    mapping: Mapping[str, Any] | None = None,
) -> CsvImportRow:
    """Replace provisional currency with the confirmed account's native currency.

    Currency carried by the CSV itself (a mapped column or an amount marker)
    always wins.  Reporting/mapping fallback is only a preview placeholder and
    must yield to the account selected in Accounts confirmation.  ``mapping``
    lets persisted rows from before provenance tracking follow the same rule.
    """

    data = dict(row.normalized_data)
    provenance = str(data.get("_currency_provenance") or "")
    if provenance in {
        CURRENCY_PROVENANCE_CSV_COLUMN,
        CURRENCY_PROVENANCE_CSV_AMOUNT,
    }:
        return row
    if not provenance:
        if (
            mapping is not None
            and explicit_currency_from_csv(dict(mapping), row.raw_data) is not None
        ):
            return row
        if mapping is None and not _needs_currency_confirmation(row.issues):
            # Read-time hydration has no mapping to prove that a legacy row's
            # currency was fallback.  Confirmation writes always pass mapping.
            return row
    source_currency = _confirmed_account_currency(
        data.get("account"), account_matches=account_matches
    )
    if source_currency is None:
        return row

    data["currency"] = source_currency
    data["currency_confirmed"] = True
    data["_currency_provenance"] = CURRENCY_PROVENANCE_ACCOUNT

    # FX preflight may have built a same-currency settlement from the old
    # system placeholder before account confirmation.  That suggestion has no
    # independent source provenance, so rebuild or revoke it from the now
    # authoritative source/destination account currencies.
    if (
        data.get("transaction_type") == "transfer"
        and data.get("_settlement_source") == "source_suggestion"
    ):
        destination_currency = _confirmed_account_currency(
            data.get("counter_account"), account_matches=account_matches
        )
        amount = data.get("amount")
        if destination_currency == source_currency and amount is not None:
            data.update(
                {
                    "original_amount": amount,
                    "original_currency": source_currency,
                    "settled_amount": amount,
                    "settled_currency": destination_currency,
                    "settlement_confirmed": False,
                    "_settlement_source": "source_suggestion",
                }
            )
        else:
            for field in _SOURCE_SETTLEMENT_FIELDS:
                data.pop(field, None)

    if data == dict(row.normalized_data):
        return row
    return replace(row, normalized_data=data)


VALID_ROW_TRANSACTION_TYPES = frozenset({"expense", "income", "transfer"})
DUPLICATE_DECISIONS = frozenset({"not_duplicate", "confirmed_duplicate"})


def _normalized_data_with_transaction_type(
    normalized_data: Mapping[str, Any],
    transaction_type: str,
) -> dict[str, Any]:
    """Apply a user-decided direction to one row's normalized data.

    Normalized amounts are stored as absolute values for every
    ``amount_direction`` mode (signed / debit_credit / absolute_with_direction
    all pass through ``abs()`` at normalization time) — direction lives only in
    ``transaction_type``, so no sign flip is needed here. Entity fields that no
    longer apply to the new direction are dropped, mirroring the analysis
    pipeline (transfers carry no category; only transfers carry a
    counter account).
    """

    if transaction_type not in VALID_ROW_TRANSACTION_TYPES:
        raise ValueError(f"Unsupported transaction type: {transaction_type}")
    data = dict(normalized_data)
    previous_type = str(data.get("transaction_type") or "")
    data["transaction_type"] = transaction_type
    amount = data.get("amount")
    if isinstance(amount, (int, float)) and not isinstance(amount, bool):
        data["amount"] = abs(float(amount))
    if transaction_type == "transfer":
        category = data.pop("category", None)
        if isinstance(category, dict):
            # A temporary type correction must be reversible. This internal
            # snapshot is never sent to the ledger payload.
            data["_non_transfer_category"] = category
    else:
        data.pop("counter_account", None)
        if (
            previous_type == "transfer"
            and data.get("_settlement_source") == "source_suggestion"
        ):
            # Reconcile may have suggested a received amount solely because
            # the row was a transfer. Once it is not a transfer, keeping that
            # unconfirmed suggestion creates hidden, uneditable FX blockers.
            for field in (
                "settled_amount",
                "settled_currency",
                "settlement_confirmed",
                "original_amount",
                "original_currency",
                "_settlement_source",
            ):
                data.pop(field, None)
        saved_category = data.pop("_non_transfer_category", None)
        if "category" not in data and isinstance(saved_category, dict):
            saved_type = str(saved_category.get("type") or "")
            if (
                saved_type not in {"expense", "income"}
                or saved_type == transaction_type
            ):
                data["category"] = saved_category
        category = data.get("category")
        category_type = (
            str(category.get("type") or "") if isinstance(category, dict) else ""
        )
        if category_type in {"expense", "income"} and (
            category_type != transaction_type
        ):
            data.pop("category", None)
    return data


def _duplicate_with_decision(
    duplicate: Mapping[str, Any] | None,
    decision: str,
    *,
    match_transaction_id: str | None = None,
) -> dict[str, Any] | None:
    """Record a duplicate decision without erasing the detection.

    When ``match_transaction_id`` is set, only that match is updated; otherwise
    the decision applies to every match (bulk / legacy row-level action).
    The row-level ``decision`` is the rollup of per-match decisions.
    """

    from vestry.imports.row_readiness import rollup_duplicate_decision

    if decision not in DUPLICATE_DECISIONS:
        raise ValueError(f"Unsupported duplicate decision: {decision}")
    if not isinstance(duplicate, Mapping):
        return None
    data = dict(duplicate)
    raw_matches = data.get("matches")
    matches = (
        [dict(item) for item in raw_matches if isinstance(item, dict)]
        if isinstance(raw_matches, list)
        else []
    )
    if matches:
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
        data["decision"] = decision
    return data


def _csv_import_audit_upsert_statement(
    *,
    session_id: UUID,
    row_number: int,
    fingerprint: str,
    outcome: str,
    mapping_version: int,
    target_refs: dict[str, Any],
    transaction_id: UUID | None,
) -> Any:
    """Build one retry-safe audit write for a staged CSV row.

    A partial commit deliberately keeps successful ledger rows and allows a
    later attempt to post only the remaining rows.  The audit table has one
    row per source row, so every outcome must be an upsert rather than an ORM
    insert or the second attempt fails on its unique constraint.
    """

    statement = postgresql_insert(CsvImportAuditModel).values(
        session_id=session_id,
        row_number=row_number,
        fingerprint=fingerprint,
        outcome=outcome,
        mapping_version=mapping_version,
        target_refs=target_refs,
        transaction_id=transaction_id,
    )
    return statement.on_conflict_do_update(
        index_elements=[
            CsvImportAuditModel.session_id,
            CsvImportAuditModel.row_number,
        ],
        set_={
            "fingerprint": statement.excluded.fingerprint,
            "outcome": statement.excluded.outcome,
            "mapping_version": statement.excluded.mapping_version,
            "target_refs": statement.excluded.target_refs,
            "transaction_id": statement.excluded.transaction_id,
        },
    )


def _reconcile_row_model(
    row: CsvImportRowModel,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> None:
    """Re-derive a persisted row's issues (and suggestion patches) after a mutation."""

    reconciled = reconcile_row_issues(
        _row_to_domain(row), account_matches=tuple(account_matches)
    )
    if list(reconciled.issues) != list(row.issues or []):
        row.issues = list(reconciled.issues)
    if dict(reconciled.normalized_data) != dict(row.normalized_data or {}):
        row.normalized_data = dict(reconciled.normalized_data)
    row.review_complete = row_readiness_complete(
        reconciled,
        account_matches=tuple(account_matches),
    )
    row.review_transaction_type = _row_transaction_type(reconciled)


def _resolution_keys(
    value: Mapping[str, Any],
    *,
    include_name: bool = False,
) -> tuple[str, ...]:
    """Lookup keys identifying one detected entity across matches and rows."""

    keys: list[str] = []
    proposal_key = str(value.get("proposal_key") or "").strip()
    if proposal_key:
        keys.append(f"pk:{proposal_key}")
    fields = ("source_value", "name") if include_name else ("source_value",)
    for field in fields:
        text = str(value.get(field) or "").strip().casefold()
        if text:
            keys.append(f"sv:{text}")
    return tuple(keys)


def _apply_match_resolutions(
    matches: tuple[dict, ...] | list[dict],
    resolutions: dict[str, dict[str, Any]],
) -> list[dict]:
    """Rewrite entity matches to reuse confirmed ledger entities.

    Also registers each resolved match's proposal key as an alias so rows that
    reference only the proposal key can be rewritten afterwards.
    """

    updated: list[dict] = []
    for raw_match in matches:
        match = dict(raw_match)
        keys = _resolution_keys(match)
        resolved = next(
            (resolutions[key] for key in keys if key in resolutions),
            None,
        )
        if resolved is not None:
            match["entity_id"] = resolved["id"]
            if resolved.get("name"):
                match["entity_name"] = resolved["name"]
            if resolved.get("path"):
                match["path"] = list(resolved["path"])
            if resolved.get("currency"):
                match["currency"] = str(resolved["currency"]).upper()
            if resolved.get("type"):
                match["category_type"] = str(resolved["type"])
            match["resolution"] = "reuse"
            for key in keys:
                resolutions.setdefault(key, resolved)
        updated.append(match)
    return updated


def _rewrite_row_entity_references(
    normalized_data: Mapping[str, Any],
    *,
    account_resolutions: Mapping[str, dict[str, Any]],
    category_resolutions: Mapping[str, dict[str, Any]],
) -> dict | None:
    """Return normalized data with resolved entity ids, or None if unchanged."""

    updated: dict | None = None
    for field, resolutions in (
        ("account", account_resolutions),
        ("counter_account", account_resolutions),
        ("category", category_resolutions),
    ):
        entity = normalized_data.get(field)
        if not isinstance(entity, dict) or not resolutions:
            continue
        resolved = next(
            (
                resolutions[key]
                for key in _resolution_keys(entity, include_name=True)
                if key in resolutions
            ),
            None,
        )
        if resolved is None:
            continue
        if updated is None:
            updated = dict(normalized_data)
        merged = {**entity, "id": resolved["id"]}
        if resolved.get("name"):
            merged["name"] = resolved["name"]
        if resolved.get("path"):
            merged["path"] = list(resolved["path"])
        if resolved.get("currency"):
            merged["currency"] = str(resolved["currency"]).upper()
        if resolved.get("type"):
            merged["type"] = str(resolved["type"])
        updated[field] = merged
    return updated


def _confirmed_entity_setup(
    entity_setup: Mapping[str, Any] | None,
    **updates: Any,
) -> dict[str, Any]:
    setup = dict(entity_setup or {})
    setup.update(updates)
    return setup


def _mapping_confirmed_entity_setup(
    entity_setup: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Confirm the column contract and invalidate every downstream confirmation."""

    setup = dict(entity_setup or {})
    setup["mapping_confirmed_at"] = datetime.now(timezone.utc).isoformat()
    for key in (
        "accounts_confirmed_at",
        "categories_confirmed_at",
        "category_source",
        "strategy_id",
    ):
        setup.pop(key, None)
    return setup


def _validate_confirmed_account_assignment(assignment: Mapping[str, Any]) -> None:
    if assignment.get("entity_id"):
        return
    if not str(assignment.get("name") or assignment.get("source_value") or "").strip():
        raise CsvImportStateError("Confirmed accounts need a name or an entity id")


_RESOLUTION_FIELD_ORDER = {
    "currency": 0,
    "transaction_type": 0,
    "category": 1,
    "counter_account": 1,
    "settlement_confirmation": 2,
}


def _apply_resolution_items_to_rows(
    rows: list[CsvImportRow],
    items: tuple[CsvReviewResolutionItem, ...],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[list[CsvImportRow], tuple[CsvReviewResolutionItem, ...], set[UUID]]:
    """Apply still-current proposals while preserving per-field provenance."""

    # Deferred to keep store -> analysis -> store imports acyclic.
    from vestry.imports.review_resolver import row_basis_fingerprint

    now = datetime.now(timezone.utc)
    originals = {row.id: row for row in rows}
    updated_by_id = dict(originals)
    changed_row_ids: set[UUID] = set()
    next_items: dict[UUID, CsvReviewResolutionItem] = {item.id: item for item in items}

    eligible: list[CsvReviewResolutionItem] = []
    for item in items:
        if item.status is not CsvReviewResolutionItemStatus.RESOLVED:
            continue
        original = originals.get(item.row_id)
        if (
            original is None
            or row_basis_fingerprint(original) != item.basis_fingerprint
        ):
            next_items[item.id] = replace(
                item,
                status=CsvReviewResolutionItemStatus.STALE,
                updated_at=now,
            )
            continue
        eligible.append(item)

    for item in sorted(
        eligible,
        key=lambda value: (_RESOLUTION_FIELD_ORDER.get(value.field, 99), str(value.id)),
    ):
        row = updated_by_id[item.row_id]
        data = dict(row.normalized_data)
        accepted = False
        if item.field == "currency":
            value = str(item.proposed_value.get("value") or "").upper()
            if len(value) == 3:
                data["currency"] = value
                data["currency_confirmed"] = True
                data["_currency_provenance"] = CURRENCY_PROVENANCE_REVIEW
                accepted = True
        elif item.field == "transaction_type":
            value = str(item.proposed_value.get("value") or "")
            if value in VALID_ROW_TRANSACTION_TYPES:
                data = _normalized_data_with_transaction_type(data, value)
                accepted = True
        elif item.field in {"category", "counter_account"}:
            entity = dict(item.proposed_value)
            try:
                _validate_row_assignment(
                    [replace(row, normalized_data=data)],
                    field=item.field,
                    entity=entity,
                )
            except (CsvImportStateError, ValueError):
                accepted = False
            else:
                data[item.field] = entity
                accepted = True
        elif item.field == "settlement_confirmation":
            if item.proposed_value.get("confirmed") is True:
                data["settlement_confirmed"] = True
                accepted = True

        next_status = (
            CsvReviewResolutionItemStatus.ACCEPTED
            if accepted
            else CsvReviewResolutionItemStatus.STALE
        )
        next_items[item.id] = replace(item, status=next_status, updated_at=now)
        if not accepted:
            continue
        updated_by_id[item.row_id] = replace(row, normalized_data=data)
        changed_row_ids.add(item.row_id)

    for row_id in changed_row_ids:
        updated_by_id[row_id] = reconcile_row_issues(
            updated_by_id[row_id],
            account_matches=tuple(account_matches),
        )
    return (
        [updated_by_id[row.id] for row in rows],
        tuple(next_items[item.id] for item in items),
        changed_row_ids,
    )


def _apply_recurring_resolution_items(
    mapping: Mapping[str, Any],
    rows: Iterable[CsvImportRow],
    items: tuple[CsvReviewResolutionItem, ...],
) -> tuple[dict[str, Any], tuple[CsvReviewResolutionItem, ...], set[UUID]]:
    """Apply deterministic recurring proposals to the session mapping."""

    from vestry.imports.review_resolver import row_basis_fingerprint

    rows_by_id = {row.id: row for row in rows}
    next_mapping = dict(mapping)
    next_items = {item.id: item for item in items}
    changed_row_ids: set[UUID] = set()
    now = datetime.now(timezone.utc)
    for item in items:
        if (
            item.status is not CsvReviewResolutionItemStatus.RESOLVED
            or item.field != "recurring_review"
        ):
            continue
        row = rows_by_id.get(item.row_id)
        candidate_id = str(item.proposed_value.get("candidate_id") or "")
        entry = next(
            (
                value
                for value in recurring_candidate_entries(next_mapping)
                if value[0] == candidate_id
            ),
            None,
        )
        valid_representative = False
        if entry is not None and row is not None:
            candidate = entry[2]
            indexes = candidate.get("row_indexes")
            if isinstance(indexes, (list, tuple)) and indexes:
                try:
                    valid_representative = int(indexes[0]) + 1 == row.row_number
                except (TypeError, ValueError):
                    valid_representative = False
        if (
            row is None
            or row_basis_fingerprint(row) != item.basis_fingerprint
            or not valid_representative
        ):
            next_items[item.id] = replace(
                item,
                status=CsvReviewResolutionItemStatus.STALE,
                updated_at=now,
            )
            continue
        try:
            updated_mapping = with_recurring_review(
                next_mapping,
                candidate_id=candidate_id,
                classification=str(item.proposed_value.get("classification") or ""),
                details=(
                    item.proposed_value.get("details")
                    if isinstance(item.proposed_value.get("details"), Mapping)
                    else {}
                ),
                confirmed_fields=(
                    item.proposed_value.get("confirmed_fields")
                    if isinstance(item.proposed_value.get("confirmed_fields"), list)
                    else []
                ),
            )
        except ValueError:
            next_items[item.id] = replace(
                item,
                status=CsvReviewResolutionItemStatus.STALE,
                updated_at=now,
            )
            continue
        next_mapping = updated_mapping
        changed_row_ids.add(row.id)
        next_items[item.id] = replace(
            item,
            status=CsvReviewResolutionItemStatus.ACCEPTED,
            updated_at=now,
        )
    return (
        next_mapping,
        tuple(next_items[item.id] for item in items),
        changed_row_ids,
    )


def _row_review_is_complete(
    row: CsvImportRow,
    *,
    mapping: Mapping[str, Any],
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> bool:
    pending_representatives = {
        group[0]
        for group in recurring_candidate_row_groups_from_mapping(
            mapping,
            review_status="pending",
        )
        if group
    }
    return (
        compute_row_readiness(
            row,
            account_matches=list(account_matches),
        )["complete"]
        and row.row_number not in pending_representatives
    )


def _applied_row_resolution_status(
    row: CsvImportRow,
    row_items: Iterable[CsvReviewResolutionItem],
    *,
    mapping: Mapping[str, Any],
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> str:
    statuses = {item.status for item in row_items}
    if CsvReviewResolutionItemStatus.ACCEPTED in statuses:
        return (
            "accepted"
            if _row_review_is_complete(
                row,
                mapping=mapping,
                account_matches=account_matches,
            )
            else "needs_user"
        )
    if CsvReviewResolutionItemStatus.STALE in statuses:
        return "stale"
    return "needs_user"


class CsvImportStore(Protocol):
    async def create_session(
        self,
        session: CsvImportSession,
        *,
        raw_bytes: bytes,
    ) -> CsvImportSession: ...

    async def set_task_id(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        task_id: str,
    ) -> CsvImportSession: ...

    async def get_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvImportSession | None: ...

    async def infer_failed_operation(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> str | None: ...

    async def list_sessions(
        self,
        *,
        owner_user_id: str,
        limit: int,
    ) -> tuple[CsvImportSession, ...]: ...

    async def get_raw_bytes(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bytes | None: ...

    async def get_learned_mapping(
        self,
        *,
        owner_user_id: str,
        ledger_id: UUID,
        schema_fingerprint: str,
    ) -> dict | None: ...

    async def complete_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        profile: CsvProfile,
        schema_fingerprint: str,
        mapping: dict,
        status: CsvImportStatus,
        rows: tuple[CsvImportRow, ...] | None = None,
        account_matches: tuple[dict, ...] = (),
        category_matches: tuple[dict, ...] = (),
    ) -> CsvImportSession: ...

    async def list_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        page: int,
        page_size: int,
        decision: str | None = None,
        attention: str | None = None,
        resolution_status: str | None = None,
        pending_only: bool = False,
        recurring_only: bool = False,
        transaction_type: str | None = None,
        confidence: str | None = None,
        account_id: UUID | None = None,
        category_id: UUID | None = None,
    ) -> CsvImportRowPage | None: ...

    async def get_row(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_id: UUID,
    ) -> CsvImportRow | None: ...

    async def get_rows_by_numbers(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_numbers: set[int],
    ) -> dict[int, CsvImportRow]: ...

    async def get_rows_by_ids(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_ids: set[UUID],
    ) -> tuple[CsvImportRow, ...]: ...

    async def begin_review_resolution_run(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: tuple[UUID, ...],
        provider: str,
        model: str,
    ) -> CsvReviewResolutionDispatchClaim: ...

    async def mark_review_resolution_working(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun: ...

    async def record_review_resolution_row(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        row_id: UUID,
        items: tuple[CsvReviewResolutionItem, ...],
        status: str,
    ) -> CsvReviewResolutionRun: ...

    async def complete_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        items: tuple[CsvReviewResolutionItem, ...],
        row_statuses: dict[str, str],
        provider: str,
        model: str,
        token_usage: dict[str, int],
        trajectory: tuple[dict[str, Any], ...] = (),
        prompt_version: str | None = None,
    ) -> CsvReviewResolutionRun: ...

    async def fail_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        error: str,
    ) -> CsvReviewResolutionRun: ...

    async def get_review_resolution_run(
        self,
        *,
        session_id: UUID,
        run_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun | None: ...

    async def get_latest_active_review_resolution_run(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun | None: ...

    async def get_review_resolution_overlay(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_ids: set[UUID],
    ) -> tuple[dict[UUID, str], dict[UUID, tuple[CsvReviewResolutionItem, ...]]]: ...

    async def accept_review_resolution_run(
        self,
        *,
        session_id: UUID,
        run_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, CsvReviewResolutionRun]: ...

    async def accept_review_resolution_rows(
        self,
        *,
        session_id: UUID,
        row_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, int]: ...

    async def reject_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionItem: ...

    async def record_post_commit_proposals(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        proposal_groups: list[dict],
        warnings: list[str],
    ) -> CsvImportSession: ...

    async def delete_raw_data(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool: ...

    async def delete_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool: ...

    async def mark_failed(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        error: str,
    ) -> CsvImportSession: ...

    async def recover_failed_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession: ...

    async def fail_stale_in_progress(self, *, stale_before: datetime) -> int: ...

    async def purge_expired_raw_data(self, *, now: datetime) -> int: ...

    async def apply_row_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        decisions: dict[UUID, str],
    ) -> CsvImportSession: ...

    async def update_row_description(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        description: str,
    ) -> CsvImportSession: ...

    async def update_row_currency(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        currency: str,
    ) -> CsvImportSession: ...

    async def update_row_settlement(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        settled_amount: float,
        settled_currency: str,
    ) -> CsvImportSession: ...

    async def update_row_transaction_type(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        transaction_type: str,
    ) -> CsvImportSession: ...

    async def apply_duplicate_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        decision: str,
        match_transaction_id: str | None = None,
    ) -> CsvImportSession: ...

    async def assign_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        field: str,
        entity: dict[str, Any],
    ) -> CsvImportSession: ...

    async def confirm_accounts(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        assignments: list[dict[str, Any]],
    ) -> CsvImportSession: ...

    async def confirm_categories(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        source: str,
        strategy_id: str | None,
        tree: list[dict[str, Any]],
    ) -> CsvImportSession: ...

    async def review_recurring_candidate(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        candidate_id: str,
        classification: str,
        details: dict[str, Any],
        confirmed_fields: list[str] | None = None,
    ) -> CsvImportSession: ...

    async def update_mapping(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        mapping: dict,
    ) -> CsvImportSession: ...

    async def queue_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession: ...

    async def begin_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> CsvImportCommitClaim: ...

    async def commit_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
        transaction_writer: Any,
    ) -> CsvImportSession: ...


class InMemoryCsvImportStore:
    """Small real store used by API contract tests and local compositions."""

    def __init__(self) -> None:
        self._sessions: dict[UUID, CsvImportSession] = {}
        self._blobs: dict[UUID, bytes] = {}
        self._rows: dict[UUID, list[CsvImportRow]] = {}
        self._commit_keys: dict[UUID, str] = {}
        self._learned_mappings: dict[tuple[str, UUID, str], dict] = {}
        self._review_resolution_runs: dict[UUID, CsvReviewResolutionRun] = {}
        self._review_resolution_items: dict[UUID, CsvReviewResolutionItem] = {}

    async def create_session(
        self,
        session: CsvImportSession,
        *,
        raw_bytes: bytes,
    ) -> CsvImportSession:
        self._sessions[session.id] = session
        self._blobs[session.id] = bytes(raw_bytes)
        return session

    async def set_task_id(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        task_id: str,
    ) -> CsvImportSession:
        current = self._sessions[session_id]
        if current.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if (
            current.version != version
            or current.status not in _in_progress_statuses_for_operation(operation)
        ):
            return current
        updated = replace(current, task_id=task_id)
        self._sessions[session_id] = updated
        return updated

    async def begin_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> CsvImportCommitClaim:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        existing_key = self._commit_keys.get(session_id)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            if existing_key == idempotency_key:
                return CsvImportCommitClaim(current, should_dispatch=False)
            raise CsvImportStateError("CSV import is already being committed")
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status is not CsvImportStatus.READY:
            raise CsvImportStateError("CSV import must be ready before approval")
        pending = int(
            current.counts.get(
                "pending",
                max(
                    0,
                    int(current.counts.get("included", 0))
                    - int(current.counts.get("committed", 0)),
                ),
            )
        )
        if pending <= 0:
            raise CsvImportStateError("CSV import has no included rows")
        updated = replace(
            current,
            status=CsvImportStatus.COMMITTING,
            version=current.version + 1,
            task_id=None,
            progress=replace(
                current.progress,
                stage="committing",
                completed=0,
                total=pending,
            ),
            allowed_actions=("view",),
        )
        self._sessions[session_id] = updated
        self._commit_keys[session_id] = idempotency_key
        return CsvImportCommitClaim(updated, should_dispatch=True)

    async def get_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvImportSession | None:
        session = self._sessions.get(session_id)
        if session is None or session.owner_user_id != owner_user_id:
            return None
        rows = self._rows.get(session_id, [])
        healed = _heal_editable_review_snapshot(session, rows)
        if healed != session:
            session = healed
            self._sessions[session_id] = session
        return session

    async def infer_failed_operation(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> str | None:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            return None
        marker = str(current.mapping.get("failed_operation") or "")
        if marker in {"analysis", "commit"}:
            return marker
        if self._commit_keys.get(session_id) or any(
            row.transaction_id is not None for row in self._rows.get(session_id, [])
        ):
            return "commit"
        return "analysis"

    async def list_sessions(
        self,
        *,
        owner_user_id: str,
        limit: int,
    ) -> tuple[CsvImportSession, ...]:
        sessions = [
            session
            for session in self._sessions.values()
            if session.owner_user_id == owner_user_id
        ]
        sessions.sort(
            key=lambda session: (
                session.updated_at,
                session.created_at,
                str(session.id),
            ),
            reverse=True,
        )
        return tuple(sessions[:limit])

    async def commit_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
        transaction_writer: Any,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            return current
        if self._commit_keys.get(session_id) != idempotency_key:
            raise CsvImportStateError("CSV import approval key does not match")
        if current.status is CsvImportStatus.COMMITTED:
            return current
        if current.status is not CsvImportStatus.COMMITTING:
            raise CsvImportStateError("CSV import is not being committed")
        prepared_rows = [
            _apply_confirmed_account_currency(
                row,
                account_matches=current.account_matches,
                mapping=current.mapping,
            )
            for row in self._rows.get(session_id, [])
        ]
        self._rows[session_id] = prepared_rows
        guarded_rows, blocked = _guard_cross_currency_transfers(
            prepared_rows,
            account_matches=current.account_matches,
        )
        guarded_rows, precheck_blocked = apply_ledger_precheck(guarded_rows)
        blocked += precheck_blocked
        if blocked:
            self._rows[session_id] = guarded_rows
            counts = _with_to_review_count(
                {
                    **dict(current.counts),
                    "included": sum(row.decision == "include" for row in guarded_rows),
                    "issues": sum(
                        _row_has_non_duplicate_issue(row) for row in guarded_rows
                    ),
                },
                guarded_rows,
                account_matches=current.account_matches,
                mapping=current.mapping,
            )
            mapping = _mapping_with_row_review_question(current.mapping)
            updated = replace(
                current,
                status=CsvImportStatus.NEEDS_INPUT,
                counts=counts,
                mapping=mapping,
                progress=replace(
                    current.progress,
                    stage=CsvImportStatus.NEEDS_INPUT.value,
                    completed=4,
                    total=4,
                ),
                task_id=None,
                last_error=None,
                allowed_actions=_analysis_actions(
                    status=CsvImportStatus.NEEDS_INPUT,
                    included=counts["pending"],
                ),
            )
            self._sessions[session_id] = updated
            self._commit_keys.pop(session_id, None)
            return updated
        rows = list(guarded_rows)
        self._rows[session_id] = rows
        already_committed = sum(
            1
            for row in rows
            if row.decision == "include" and row.transaction_id is not None
        )
        pending_count = sum(
            1
            for row in rows
            if row.decision == "include" and row.transaction_id is None
        )
        total = max(1, pending_count)
        current = replace(
            current,
            progress=replace(
                current.progress,
                stage="committing",
                completed=0,
                total=total,
            ),
        )
        self._sessions[session_id] = current
        committed = already_committed
        attempt_completed = 0
        failed = 0
        next_rows = []
        for row in rows:
            if row.decision != "include" or row.transaction_id is not None:
                next_rows.append(row)
                continue
            try:
                result = await transaction_writer.create_transaction(
                    _transaction_payload(session_id, row)
                )
                if not isinstance(result.get("transaction"), dict):
                    raise ValueError(
                        str(result.get("message") or "Ledger rejected this row")
                    )
                transaction_id = UUID(str(result["transaction"]["id"]))
            except Exception as exc:
                # One bad row must not fail the whole import: keep posting the
                # rest, then hand the failures back to review for a re-fix.
                # The row stays included — the ledger_rejected issue alone
                # puts it back into "to review" and blocks the next approve.
                next_rows.append(
                    replace(
                        row,
                        issues=(
                            *_without_ledger_rejected(row.issues),
                            ledger_rejected_issue(str(exc)),
                        ),
                    )
                )
                failed += 1
                continue
            next_rows.append(replace(row, transaction_id=transaction_id))
            committed += 1
            attempt_completed += 1
            current = replace(
                current,
                progress=replace(
                    current.progress,
                    stage="committing",
                    completed=attempt_completed,
                    total=total,
                ),
            )
            self._sessions[session_id] = current
        self._rows[session_id] = next_rows
        counts = _with_to_review_count(
            dict(current.counts),
            next_rows,
            account_matches=current.account_matches,
            mapping=current.mapping,
        )
        if failed:
            counts = _with_to_review_count(
                {
                    **counts,
                    "included": sum(row.decision == "include" for row in next_rows),
                    "issues": sum(
                        _row_has_non_duplicate_issue(row) for row in next_rows
                    ),
                },
                next_rows,
                account_matches=current.account_matches,
                mapping=current.mapping,
            )
            updated = replace(
                current,
                status=CsvImportStatus.NEEDS_INPUT,
                counts=counts,
                mapping=_mapping_with_row_review_question(current.mapping),
                progress=replace(
                    current.progress,
                    stage=CsvImportStatus.NEEDS_INPUT.value,
                    completed=4,
                    total=4,
                ),
                task_id=None,
                last_error=None,
                allowed_actions=_analysis_actions(
                    status=CsvImportStatus.NEEDS_INPUT,
                    included=int(counts["pending"]),
                ),
            )
            self._sessions[session_id] = updated
            self._commit_keys.pop(session_id, None)
            return updated
        updated = replace(
            current,
            status=CsvImportStatus.COMMITTED,
            counts=counts,
            progress=replace(
                current.progress,
                stage="committed",
                completed=pending_count,
                total=total,
            ),
            allowed_actions=("view", "delete_raw_data"),
        )
        self._sessions[session_id] = updated
        if current.schema_fingerprint:
            self._learned_mappings[
                (
                    current.owner_user_id,
                    current.ledger_id,
                    current.schema_fingerprint,
                )
            ] = dict(current.mapping)
        return updated

    async def get_raw_bytes(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bytes | None:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        return self._blobs.get(session_id) if session is not None else None

    async def get_learned_mapping(
        self,
        *,
        owner_user_id: str,
        ledger_id: UUID,
        schema_fingerprint: str,
    ) -> dict | None:
        value = self._learned_mappings.get(
            (owner_user_id, ledger_id, schema_fingerprint)
        )
        return dict(value) if value is not None else None

    async def complete_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        profile: CsvProfile,
        schema_fingerprint: str,
        mapping: dict,
        status: CsvImportStatus,
        rows: tuple[CsvImportRow, ...] | None = None,
        account_matches: tuple[dict, ...] = (),
        category_matches: tuple[dict, ...] = (),
    ) -> CsvImportSession:
        current = self._sessions[session_id]
        if current.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if (
            current.version != version
            or current.status not in _ANALYSIS_IN_PROGRESS_STATUSES
        ):
            return current
        if any(
            row.transaction_id is not None for row in self._rows.get(session_id, [])
        ):
            raise CsvImportStateError(
                "CSV imports with posted rows cannot replace staged analysis"
            )
        staged_rows: list[CsvImportRow] = list(rows or ())
        if rows is None:
            for index, parsed_row in enumerate(profile.rows, start=1):
                staged_rows.append(
                    CsvImportRow(
                        id=UUID(int=index),
                        row_number=index,
                        raw_data=dict(
                            zip(profile.headers, parsed_row.values, strict=False)
                        ),
                        normalized_data={},
                        confidence=None,
                        decision="include",
                        issues=(),
                        duplicate=None,
                        relationship=None,
                        fingerprint=None,
                        transaction_id=None,
                    )
                )
        self._rows[session_id] = staged_rows
        included = sum(row.decision == "include" for row in staged_rows)
        excluded = sum(row.decision == "exclude" for row in staged_rows)
        duplicates = sum(row.duplicate is not None for row in staged_rows)
        issues = sum(_row_has_non_duplicate_issue(row) for row in staged_rows)
        updated = replace(
            current,
            status=status,
            schema_fingerprint=schema_fingerprint,
            encoding=profile.encoding,
            delimiter=profile.delimiter,
            header_row=profile.header_row_index,
            mapping=mapping,
            counts=_with_to_review_count(
                {
                    "total": profile.row_count,
                    "included": included,
                    "excluded": excluded,
                    "duplicates": duplicates,
                    "issues": issues,
                },
                staged_rows,
                account_matches=account_matches,
                mapping=mapping,
            ),
            account_matches=account_matches,
            category_matches=category_matches,
            progress=replace(
                current.progress, stage=status.value, completed=4, total=4
            ),
            allowed_actions=_analysis_actions(
                status=status,
                included=included,
            ),
        )
        self._sessions[session_id] = updated
        return updated

    async def list_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        page: int,
        page_size: int,
        decision: str | None = None,
        attention: str | None = None,
        resolution_status: str | None = None,
        pending_only: bool = False,
        recurring_only: bool = False,
        transaction_type: str | None = None,
        confidence: str | None = None,
        account_id: UUID | None = None,
        category_id: UUID | None = None,
    ) -> CsvImportRowPage | None:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            return None
        all_rows = self._rows.get(session_id, [])
        rows = all_rows
        if attention == "incomplete":
            ordinary_reviews = [
                row
                for row in all_rows
                if row_needs_status_review(row, account_matches=session.account_matches)
            ]
            recurring_reviews = _group_recurring_rows(
                (
                    row
                    for row in all_rows
                    if row.decision != "exclude" and row.transaction_id is None
                ),
                mapping=session.mapping,
                review_status="pending",
            )
            rows_by_id = {row.id: row for row in ordinary_reviews}
            rows_by_id.update({row.id: row for row in recurring_reviews})
            rows = sorted(rows_by_id.values(), key=lambda row: row.row_number)
        elif decision is not None:
            rows = [row for row in rows if row.decision == decision]
        latest_statuses: dict[UUID, str] = {}
        seen_resolution_rows: set[UUID] = set()
        for run in sorted(
            self._review_resolution_runs.values(),
            key=lambda value: value.created_at,
            reverse=True,
        ):
            if run.session_id != session_id or run.owner_user_id != owner_user_id:
                continue
            for row_id in run.selected_row_ids:
                if row_id in seen_resolution_rows:
                    continue
                seen_resolution_rows.add(row_id)
                status = run.row_statuses.get(str(row_id))
                if status is not None:
                    latest_statuses[row_id] = status
        if pending_only:
            rows = [row for row in rows if row.transaction_id is None]
        if confidence is not None:
            rows = [
                row for row in rows if _confidence_matches(row.confidence, confidence)
            ]
        if account_id is not None:
            rows = [
                row
                for row in rows
                if str((row.normalized_data.get("account") or {}).get("id"))
                == str(account_id)
            ]
        if category_id is not None:
            rows = [
                row
                for row in rows
                if str((row.normalized_data.get("category") or {}).get("id"))
                == str(category_id)
            ]
        recurring_rows = _group_recurring_rows(rows, mapping=session.mapping)
        if recurring_only:
            rows = recurring_rows
        resolution_count_rows = rows
        if transaction_type is not None:
            resolution_count_rows = [
                row
                for row in resolution_count_rows
                if _row_transaction_type(row) == transaction_type
            ]
        resolution_status_counts = _resolution_status_counts(
            (row.id for row in resolution_count_rows), latest_statuses
        )
        if resolution_status is not None:
            rows = [
                row
                for row in rows
                if _resolution_status_matches(
                    latest_statuses.get(row.id), resolution_status
                )
            ]
        recurring_count = len(_group_recurring_rows(rows, mapping=session.mapping))
        transaction_type_counts = _transaction_type_counts(rows)
        if transaction_type is not None:
            rows = [
                row for row in rows if _row_transaction_type(row) == transaction_type
            ]
        total = len(rows)
        start = (page - 1) * page_size
        page_rows = rows[start : start + page_size]
        matches = tuple(session.account_matches)
        return CsvImportRowPage(
            items=tuple(
                _present_row(
                    row,
                    account_matches=matches,
                    mapping=session.mapping,
                )
                for row in page_rows
            ),
            page=page,
            page_size=page_size,
            total=total,
            pages=max(1, (total + page_size - 1) // page_size),
            transaction_type_counts=transaction_type_counts,
            recurring_count=recurring_count,
            resolution_status_counts=resolution_status_counts,
        )

    async def get_row(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_id: UUID,
    ) -> CsvImportRow | None:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            return None
        row = next(
            (item for item in self._rows.get(session_id, []) if item.id == row_id),
            None,
        )
        if row is None:
            return None
        return _present_row(
            row,
            account_matches=session.account_matches,
            mapping=session.mapping,
        )

    async def get_rows_by_numbers(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_numbers: set[int],
    ) -> dict[int, CsvImportRow]:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            raise CsvImportNotFoundError(session_id)
        matches = tuple(session.account_matches)
        return {
            row.row_number: _present_row(
                row,
                account_matches=matches,
                mapping=session.mapping,
            )
            for row in self._rows.get(session_id, [])
            if row.row_number in row_numbers
        }

    async def get_rows_by_ids(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_ids: set[UUID],
    ) -> tuple[CsvImportRow, ...]:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            raise CsvImportNotFoundError(session_id)
        rows = [row for row in self._rows.get(session_id, []) if row.id in row_ids]
        if len(rows) != len(row_ids):
            raise CsvImportNotFoundError("CSV import row not found")
        return tuple(
            _present_row(
                row,
                account_matches=session.account_matches,
                mapping=session.mapping,
            )
            for row in sorted(rows, key=lambda value: value.row_number)
        )

    def _resolution_run_with_items(
        self, run: CsvReviewResolutionRun
    ) -> CsvReviewResolutionRun:
        items = tuple(
            sorted(
                (
                    item
                    for item in self._review_resolution_items.values()
                    if item.run_id == run.id
                ),
                key=lambda value: (value.created_at, str(value.id)),
            )
        )
        return replace(run, items=items)

    async def begin_review_resolution_run(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: tuple[UUID, ...],
        provider: str,
        model: str,
    ) -> CsvReviewResolutionDispatchClaim:
        current = self._editable_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        if not row_ids or len(row_ids) != len(set(row_ids)):
            raise CsvImportStateError("Select one or more distinct CSV rows")
        if not current.entity_setup.get("accounts_confirmed_at"):
            raise CsvImportStateError("Confirm accounts before resolving reviews")
        if not current.entity_setup.get("categories_confirmed_at"):
            raise CsvImportStateError("Confirm categories before resolving reviews")
        await self.get_rows_by_ids(
            session_id=session_id,
            owner_user_id=owner_user_id,
            row_ids=set(row_ids),
        )
        ordered_ids = tuple(sorted(row_ids, key=str))
        selection_hash = csv_review_resolution_selection_hash(
            session_id=session_id,
            version=version,
            row_ids=ordered_ids,
            provider=provider,
            model=model,
        )
        candidate = next(
            (
                run
                for run in sorted(
                    self._review_resolution_runs.values(),
                    key=lambda value: value.created_at,
                    reverse=True,
                )
                if run.session_id == session_id
                and run.owner_user_id == owner_user_id
                and run.selection_hash == selection_hash
                and run.status
                in {
                    CsvReviewResolutionRunStatus.QUEUED,
                    CsvReviewResolutionRunStatus.WORKING,
                    CsvReviewResolutionRunStatus.READY,
                }
            ),
            None,
        )
        if candidate is not None:
            reusable = all(
                candidate.row_statuses.get(str(row_id)) not in {None, "unprocessed"}
                for row_id in ordered_ids
            ) and (
                candidate.status is CsvReviewResolutionRunStatus.READY
                or candidate.task_id is not None
            )
            if reusable:
                return CsvReviewResolutionDispatchClaim(
                    self._resolution_run_with_items(candidate),
                    should_dispatch=False,
                )
            now = datetime.now(timezone.utc)
            self._review_resolution_runs[candidate.id] = replace(
                candidate,
                status=CsvReviewResolutionRunStatus.FAILED,
                row_statuses={
                    str(row_id): "failed" for row_id in candidate.selected_row_ids
                },
                error="The prior resolution can no longer be resumed.",
                updated_at=now,
            )
        now = datetime.now(timezone.utc)
        run_id = uuid.uuid4()
        run = CsvReviewResolutionRun(
            id=run_id,
            session_id=session_id,
            owner_user_id=owner_user_id,
            base_session_version=version,
            selection_hash=selection_hash,
            selected_row_ids=ordered_ids,
            status=CsvReviewResolutionRunStatus.QUEUED,
            provider=provider,
            model=model,
            row_statuses={str(row_id): "queued" for row_id in ordered_ids},
            token_usage={},
            task_id=str(run_id),
            error=None,
            created_at=now,
            updated_at=now,
        )
        for item_id, item in tuple(self._review_resolution_items.items()):
            if (
                item.session_id == session_id
                and item.row_id in set(ordered_ids)
                and item.status is CsvReviewResolutionItemStatus.RESOLVED
            ):
                self._review_resolution_items[item_id] = replace(
                    item,
                    status=CsvReviewResolutionItemStatus.STALE,
                    updated_at=now,
                )
        self._review_resolution_runs[run.id] = run
        return CsvReviewResolutionDispatchClaim(run, should_dispatch=True)

    async def mark_review_resolution_working(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        if run.status is CsvReviewResolutionRunStatus.QUEUED:
            run = replace(
                run,
                status=CsvReviewResolutionRunStatus.WORKING,
                row_statuses={
                    str(row_id): "working" for row_id in run.selected_row_ids
                },
                updated_at=datetime.now(timezone.utc),
            )
            self._review_resolution_runs[run_id] = run
        return self._resolution_run_with_items(run)

    async def record_review_resolution_row(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        row_id: UUID,
        items: tuple[CsvReviewResolutionItem, ...],
        status: str,
    ) -> CsvReviewResolutionRun:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        if run.status is CsvReviewResolutionRunStatus.FAILED:
            raise CsvImportStateError("Failed review resolution runs cannot progress")
        if row_id not in run.selected_row_ids:
            raise CsvImportStateError("Review resolution row is outside this run")
        if status not in _COMPLETED_RESOLUTION_ROW_STATUSES:
            raise CsvImportStateError("Invalid completed review resolution row status")
        for item in items:
            if item.run_id != run_id or item.row_id != row_id:
                raise CsvImportStateError("Review resolution item is outside this row")
            self._review_resolution_items[item.id] = item
        next_statuses = dict(run.row_statuses)
        next_statuses[str(row_id)] = status
        run = replace(
            run,
            row_statuses=next_statuses,
            updated_at=datetime.now(timezone.utc),
        )
        self._review_resolution_runs[run_id] = run
        return self._resolution_run_with_items(run)

    async def complete_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        items: tuple[CsvReviewResolutionItem, ...],
        row_statuses: dict[str, str],
        provider: str,
        model: str,
        token_usage: dict[str, int],
        trajectory: tuple[dict[str, Any], ...] = (),
        prompt_version: str | None = None,
    ) -> CsvReviewResolutionRun:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        if run.status is CsvReviewResolutionRunStatus.READY:
            return self._resolution_run_with_items(run)
        if run.status is CsvReviewResolutionRunStatus.FAILED:
            raise CsvImportStateError("Failed review resolution runs cannot complete")
        _validate_completed_resolution_row_statuses(
            run.selected_row_ids,
            row_statuses,
        )
        for item in items:
            if item.run_id != run_id or item.row_id not in run.selected_row_ids:
                raise CsvImportStateError("Review resolution item is outside this run")
            self._review_resolution_items[item.id] = item
        run = replace(
            run,
            status=CsvReviewResolutionRunStatus.READY,
            provider=provider,
            model=model,
            row_statuses=dict(row_statuses),
            token_usage=dict(token_usage),
            trajectory=tuple(dict(event) for event in trajectory),
            prompt_version=prompt_version,
            error=None,
            updated_at=datetime.now(timezone.utc),
        )
        self._review_resolution_runs[run_id] = run
        return self._resolution_run_with_items(run)

    async def fail_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        error: str,
    ) -> CsvReviewResolutionRun:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        if run.status is not CsvReviewResolutionRunStatus.READY:
            run = replace(
                run,
                status=CsvReviewResolutionRunStatus.FAILED,
                row_statuses={str(row_id): "failed" for row_id in run.selected_row_ids},
                error=error,
                updated_at=datetime.now(timezone.utc),
            )
            self._review_resolution_runs[run_id] = run
        return self._resolution_run_with_items(run)

    async def get_review_resolution_run(
        self,
        *,
        session_id: UUID,
        run_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun | None:
        run = self._review_resolution_runs.get(run_id)
        if (
            run is None
            or run.session_id != session_id
            or run.owner_user_id != owner_user_id
        ):
            return None
        return self._resolution_run_with_items(run)

    async def get_latest_active_review_resolution_run(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun | None:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            raise CsvImportNotFoundError(session_id)
        active = next(
            (
                run
                for run in sorted(
                    self._review_resolution_runs.values(),
                    key=lambda value: value.created_at,
                    reverse=True,
                )
                if run.session_id == session_id
                and run.owner_user_id == owner_user_id
                and run.base_session_version == session.version
                and run.status
                in {
                    CsvReviewResolutionRunStatus.QUEUED,
                    CsvReviewResolutionRunStatus.WORKING,
                    CsvReviewResolutionRunStatus.READY,
                }
                and any(
                    status in {"queued", "working", "ready", "needs_user"}
                    for status in run.row_statuses.values()
                )
            ),
            None,
        )
        return self._resolution_run_with_items(active) if active is not None else None

    async def get_review_resolution_overlay(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_ids: set[UUID],
    ) -> tuple[dict[UUID, str], dict[UUID, tuple[CsvReviewResolutionItem, ...]]]:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            raise CsvImportNotFoundError(session_id)
        statuses: dict[UUID, str] = {}
        latest_run_ids: dict[UUID, UUID] = {}
        seen_resolution_rows: set[UUID] = set()
        for run in sorted(
            self._review_resolution_runs.values(),
            key=lambda value: value.created_at,
            reverse=True,
        ):
            if run.session_id != session_id or run.owner_user_id != owner_user_id:
                continue
            for row_id in run.selected_row_ids:
                if row_id not in row_ids or row_id in seen_resolution_rows:
                    continue
                seen_resolution_rows.add(row_id)
                status = run.row_statuses.get(str(row_id))
                if status is not None:
                    statuses[row_id] = status
                    latest_run_ids[row_id] = run.id
        by_row: dict[UUID, list[CsvReviewResolutionItem]] = {}
        for item in self._review_resolution_items.values():
            if (
                item.session_id == session_id
                and item.row_id in row_ids
                and latest_run_ids.get(item.row_id) == item.run_id
                and item.status is CsvReviewResolutionItemStatus.RESOLVED
            ):
                by_row.setdefault(item.row_id, []).append(item)
        return statuses, {
            row_id: tuple(sorted(values, key=lambda value: value.created_at))
            for row_id, values in by_row.items()
        }

    async def accept_review_resolution_run(
        self,
        *,
        session_id: UUID,
        run_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, CsvReviewResolutionRun]:
        current = self._editable_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        run = self._review_resolution_runs.get(run_id)
        if (
            run is None
            or run.session_id != session_id
            or run.owner_user_id != owner_user_id
        ):
            raise CsvImportNotFoundError(run_id)
        if run.status is not CsvReviewResolutionRunStatus.READY:
            raise CsvImportStateError("Review resolution run is not ready")
        rows = self._rows.get(session_id, [])
        run_items = tuple(
            item
            for item in self._review_resolution_items.values()
            if item.run_id == run_id
        )
        presented_rows = [
            _present_row(
                row,
                account_matches=current.account_matches,
                mapping=current.mapping,
            )
            for row in rows
        ]
        next_mapping, mapped_items, recurring_changed_ids = (
            _apply_recurring_resolution_items(
                current.mapping,
                presented_rows,
                run_items,
            )
        )
        next_rows, next_items, changed_ids = _apply_resolution_items_to_rows(
            presented_rows,
            mapped_items,
            account_matches=current.account_matches,
        )
        for item in next_items:
            self._review_resolution_items[item.id] = item
        row_statuses = dict(run.row_statuses)
        next_by_id = {row.id: row for row in next_rows}
        for row_id in run.selected_row_ids:
            row_items = [item for item in next_items if item.row_id == row_id]
            row_statuses[str(row_id)] = _applied_row_resolution_status(
                next_by_id[row_id],
                row_items,
                mapping=next_mapping,
                account_matches=current.account_matches,
            )
        run = replace(
            run,
            row_statuses=row_statuses,
            updated_at=datetime.now(timezone.utc),
        )
        self._review_resolution_runs[run_id] = run
        if changed_ids or recurring_changed_ids:
            self._rows[session_id] = next_rows
            current = replace(current, mapping=next_mapping)
            current = _apply_review_session_state(current, next_rows)
            self._sessions[session_id] = current
        return current, self._resolution_run_with_items(run)

    async def accept_review_resolution_rows(
        self,
        *,
        session_id: UUID,
        row_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, int]:
        current = self._editable_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        selected_ids = set(row_ids)
        rows = self._rows.get(session_id, [])
        rows_by_id = {row.id: row for row in rows}
        if not selected_ids or not selected_ids.issubset(rows_by_id):
            raise CsvImportNotFoundError("CSV import row not found")

        latest_runs_by_row: dict[UUID, CsvReviewResolutionRun] = {}
        for run in sorted(
            self._review_resolution_runs.values(),
            key=lambda value: value.created_at,
            reverse=True,
        ):
            if run.session_id != session_id or run.owner_user_id != owner_user_id:
                continue
            for row_id in run.selected_row_ids:
                latest_runs_by_row.setdefault(row_id, run)
        for row_id in selected_ids:
            run = latest_runs_by_row.get(row_id)
            status = run.row_statuses.get(str(row_id)) if run else None
            if status != "ready":
                raise CsvImportStateError(
                    "Every selected row must have a ready AI resolution"
                )

        selected_items = tuple(
            item
            for item in self._review_resolution_items.values()
            if item.row_id in selected_ids
            and latest_runs_by_row[item.row_id].id == item.run_id
            and item.status is CsvReviewResolutionItemStatus.RESOLVED
        )
        if (
            not selected_items
            or {item.row_id for item in selected_items} != selected_ids
        ):
            raise CsvImportStateError(
                "Every selected row must have an actionable AI resolution"
            )
        atomic_groups = {
            item.atomic_group_id for item in selected_items if item.atomic_group_id
        }
        if atomic_groups:
            for item in self._review_resolution_items.values():
                if (
                    item.session_id == session_id
                    and item.atomic_group_id in atomic_groups
                    and latest_runs_by_row.get(item.row_id) is not None
                    and latest_runs_by_row[item.row_id].id == item.run_id
                    and item.status is CsvReviewResolutionItemStatus.RESOLVED
                    and item.row_id not in selected_ids
                ):
                    raise CsvImportStateError(
                        "Linked transfer suggestions must be accepted together"
                    )

        target_rows = [
            _present_row(
                rows_by_id[row_id],
                account_matches=current.account_matches,
                mapping=current.mapping,
            )
            for row_id in selected_ids
        ]
        next_mapping, mapped_items, recurring_changed_ids = (
            _apply_recurring_resolution_items(
                current.mapping,
                target_rows,
                selected_items,
            )
        )
        next_target_rows, next_items, changed_ids = _apply_resolution_items_to_rows(
            target_rows,
            mapped_items,
            account_matches=current.account_matches,
        )
        incomplete_row_ids = {
            row.id
            for row in next_target_rows
            if not _row_review_is_complete(
                row,
                mapping=next_mapping,
                account_matches=current.account_matches,
            )
        }
        if incomplete_row_ids:
            now = datetime.now(timezone.utc)
            for item in selected_items:
                if item.row_id in incomplete_row_ids:
                    self._review_resolution_items[item.id] = replace(
                        item,
                        status=CsvReviewResolutionItemStatus.STALE,
                        updated_at=now,
                    )
            for row_id in incomplete_row_ids:
                run = latest_runs_by_row[row_id]
                row_statuses = dict(run.row_statuses)
                row_statuses[str(row_id)] = "unprocessed"
                self._review_resolution_runs[run.id] = replace(
                    run,
                    row_statuses=row_statuses,
                    updated_at=now,
                )
            raise CsvImportStateError(
                "A selected resolution no longer clears every review; run it again"
            )
        for item in next_items:
            self._review_resolution_items[item.id] = item
        next_by_id = {row.id: row for row in next_target_rows}
        next_rows = [next_by_id.get(row.id, row) for row in rows]

        statuses_by_run: dict[UUID, dict[str, str]] = {}
        for row_id in selected_ids:
            row_items = [item for item in next_items if item.row_id == row_id]
            status = _applied_row_resolution_status(
                next_by_id[row_id],
                row_items,
                mapping=next_mapping,
                account_matches=current.account_matches,
            )
            run = latest_runs_by_row[row_id]
            statuses_by_run.setdefault(run.id, dict(run.row_statuses))[str(row_id)] = (
                status
            )
        for run_id, row_statuses in statuses_by_run.items():
            run = self._review_resolution_runs[run_id]
            self._review_resolution_runs[run_id] = replace(
                run,
                row_statuses=row_statuses,
                updated_at=datetime.now(timezone.utc),
            )

        accepted_item_count = sum(
            item.status is CsvReviewResolutionItemStatus.ACCEPTED for item in next_items
        )
        if changed_ids or recurring_changed_ids:
            self._rows[session_id] = next_rows
            current = replace(current, mapping=next_mapping)
            current = _apply_review_session_state(current, next_rows)
            self._sessions[session_id] = current
        return current, accepted_item_count

    async def reject_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionItem:
        item = self._review_resolution_items.get(item_id)
        run = self._review_resolution_runs.get(item.run_id) if item else None
        if (
            item is None
            or run is None
            or item.session_id != session_id
            or run.owner_user_id != owner_user_id
        ):
            raise CsvImportNotFoundError(item_id)
        if item.status is CsvReviewResolutionItemStatus.RESOLVED:
            item = replace(
                item,
                status=CsvReviewResolutionItemStatus.REJECTED,
                updated_at=datetime.now(timezone.utc),
            )
            self._review_resolution_items[item_id] = item
            has_remaining = any(
                candidate.run_id == item.run_id
                and candidate.row_id == item.row_id
                and candidate.status is CsvReviewResolutionItemStatus.RESOLVED
                for candidate in self._review_resolution_items.values()
            )
            if not has_remaining:
                row_statuses = dict(run.row_statuses)
                row_statuses[str(item.row_id)] = "needs_user"
                self._review_resolution_runs[run.id] = replace(
                    run,
                    row_statuses=row_statuses,
                    updated_at=datetime.now(timezone.utc),
                )
        return item

    async def record_post_commit_proposals(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        proposal_groups: list[dict],
        warnings: list[str],
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        mapping = dict(current.mapping)
        mapping["proposal_groups"] = [dict(value) for value in proposal_groups]
        mapping["proposal_generation_warnings"] = list(warnings)
        mapping["recurring_proposal_generation_complete"] = True
        updated = replace(current, mapping=mapping)
        self._sessions[session_id] = updated
        return updated

    async def delete_raw_data(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            return False
        self._blobs.pop(session_id, None)
        self._rows[session_id] = [
            replace(row, raw_data={}) for row in self._rows.get(session_id, [])
        ]
        return True

    async def delete_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        session = await self.get_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
        )
        if session is None:
            return False
        self._sessions.pop(session_id, None)
        self._blobs.pop(session_id, None)
        self._rows.pop(session_id, None)
        run_ids = {
            run_id
            for run_id, run in self._review_resolution_runs.items()
            if run.session_id == session_id
        }
        for run_id in run_ids:
            self._review_resolution_runs.pop(run_id, None)
        for item_id, item in tuple(self._review_resolution_items.items()):
            if item.session_id == session_id:
                self._review_resolution_items.pop(item_id, None)
        return True

    async def mark_failed(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        error: str,
    ) -> CsvImportSession:
        current = self._sessions[session_id]
        if current.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if (
            current.version != version
            or current.status not in _in_progress_statuses_for_operation(operation)
        ):
            return current
        counts = current.counts
        if operation == "commit":
            counts = _with_to_review_count(
                current.counts,
                self._rows.get(session_id, []),
                account_matches=current.account_matches,
                mapping=current.mapping,
            )
        updated = replace(
            current,
            status=CsvImportStatus.FAILED,
            task_id=None,
            mapping={**current.mapping, "failed_operation": operation},
            progress=replace(
                current.progress,
                stage=CsvImportStatus.FAILED.value,
            ),
            counts=counts,
            last_error=error,
            allowed_actions=("retry", "delete_raw_data"),
            updated_at=datetime.now(tz=current.updated_at.tzinfo),
        )
        self._sessions[session_id] = updated
        return updated

    async def recover_failed_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        marker = current.mapping.get("failed_operation")
        has_commit_evidence = bool(self._commit_keys.get(session_id)) or any(
            row.transaction_id is not None for row in self._rows.get(session_id, [])
        )
        if current.status is not CsvImportStatus.FAILED or (
            marker != "commit" and not (marker is None and has_commit_evidence)
        ):
            raise CsvImportStateError("CSV import does not have a failed commit")
        mapping = dict(current.mapping)
        mapping.pop("failed_operation", None)
        rows = [
            _present_row(
                row,
                account_matches=current.account_matches,
                mapping=current.mapping,
            )
            for row in self._rows.get(session_id, [])
        ]
        self._rows[session_id] = rows
        recovered = _recover_failed_commit_state(
            replace(
                current,
                mapping=mapping,
                task_id=None,
                last_error=None,
            ),
            rows,
        )
        self._sessions[session_id] = recovered
        self._commit_keys.pop(session_id, None)
        return recovered

    async def fail_stale_in_progress(self, *, stale_before: datetime) -> int:
        recovered = 0
        for session_id, current in tuple(self._sessions.items()):
            if (
                current.status not in _IN_PROGRESS_STATUSES
                or current.updated_at > stale_before
            ):
                continue
            counts = (
                _with_to_review_count(
                    current.counts,
                    self._rows.get(session_id, []),
                    account_matches=current.account_matches,
                    mapping=current.mapping,
                )
                if current.status is CsvImportStatus.COMMITTING
                else current.counts
            )
            self._sessions[session_id] = replace(
                current,
                status=CsvImportStatus.FAILED,
                version=current.version + 1,
                task_id=None,
                counts=counts,
                mapping={
                    **current.mapping,
                    "failed_operation": (
                        "commit"
                        if current.status is CsvImportStatus.COMMITTING
                        else "analysis"
                    ),
                },
                progress=replace(
                    current.progress,
                    stage=CsvImportStatus.FAILED.value,
                ),
                last_error=_STALE_PROCESSING_ERROR,
                allowed_actions=("retry", "delete_raw_data"),
                updated_at=datetime.now(tz=current.updated_at.tzinfo),
            )
            recovered += 1
        for run_id, run in tuple(self._review_resolution_runs.items()):
            if (
                run.status
                not in {
                    CsvReviewResolutionRunStatus.QUEUED,
                    CsvReviewResolutionRunStatus.WORKING,
                }
                or run.updated_at > stale_before
            ):
                continue
            self._review_resolution_runs[run_id] = replace(
                run,
                status=CsvReviewResolutionRunStatus.FAILED,
                row_statuses={str(row_id): "failed" for row_id in run.selected_row_ids},
                error=_STALE_RESOLUTION_ERROR,
                updated_at=datetime.now(tz=run.updated_at.tzinfo),
            )
            recovered += 1
        return recovered

    async def purge_expired_raw_data(self, *, now: datetime) -> int:
        expired_ids = [
            session_id
            for session_id, session in self._sessions.items()
            if session.raw_expires_at <= now and session_id in self._blobs
        ]
        for session_id in expired_ids:
            self._blobs.pop(session_id, None)
        return len(expired_ids)

    async def apply_row_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        decisions: dict[UUID, str],
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        known_ids = {row.id for row in rows}
        if not decisions.keys() <= known_ids:
            raise CsvImportNotFoundError("CSV import row not found")
        _ensure_rows_are_unposted(row for row in rows if row.id in decisions)
        updated_rows = [
            replace(row, decision=decisions.get(row.id, row.decision)) for row in rows
        ]
        self._rows[session_id] = updated_rows
        updated = _apply_review_session_state(current, updated_rows)
        self._sessions[session_id] = updated
        return updated

    async def update_row_description(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        description: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        target = next((row for row in rows if row.id == row_id), None)
        if target is None:
            raise CsvImportNotFoundError("CSV import row not found")
        _ensure_rows_are_unposted((target,))
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data={
                        **row.normalized_data,
                        "description": description,
                    },
                ),
                account_matches=current.account_matches,
            )
            if row.id == row_id
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    async def update_row_currency(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        currency: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        target = next((row for row in rows if row.id == row_id), None)
        if target is None:
            raise CsvImportNotFoundError("CSV import row not found")
        _ensure_rows_are_unposted((target,))
        # Confirming a session-level currency guess resolves every row that
        # inherited the same unconfirmed default, not just the edited row.
        propagate = _needs_currency_confirmation(target.issues)
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data={
                        **row.normalized_data,
                        "currency": currency,
                        "currency_confirmed": True,
                        "_currency_provenance": CURRENCY_PROVENANCE_USER,
                    },
                ),
                account_matches=current.account_matches,
            )
            if row.id == row_id
            or (
                propagate
                and row.transaction_id is None
                and _needs_currency_confirmation(row.issues)
            )
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        mapping = dict(current.mapping)
        if propagate:
            mapping["default_currency"] = currency
            mapping.pop("currency_requires_confirmation", None)
        updated = _apply_review_session_state(
            replace(current, mapping=mapping), next_rows
        )
        self._sessions[session_id] = updated
        return updated

    async def update_row_settlement(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        settled_amount: float,
        settled_currency: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        target = next((row for row in rows if row.id == row_id), None)
        if target is None:
            raise CsvImportNotFoundError("CSV import row not found")
        _ensure_rows_are_unposted((target,))
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data={
                        **row.normalized_data,
                        "settled_amount": settled_amount,
                        "settled_currency": settled_currency,
                        "settlement_confirmed": True,
                        "_settlement_source": "user",
                    },
                ),
                account_matches=current.account_matches,
            )
            if row.id == row_id
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    async def update_row_transaction_type(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        transaction_type: str,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        target = next((row for row in rows if row.id == row_id), None)
        if target is None:
            raise CsvImportNotFoundError("CSV import row not found")
        _ensure_rows_are_unposted((target,))
        next_rows = [
            reconcile_row_issues(
                replace(
                    row,
                    normalized_data=_normalized_data_with_transaction_type(
                        row.normalized_data, transaction_type
                    ),
                ),
                account_matches=current.account_matches,
            )
            if row.id == row_id
            else row
            for row in rows
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    async def apply_duplicate_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        decision: str,
        match_transaction_id: str | None = None,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        known_ids = {row.id for row in rows}
        if not row_ids <= known_ids:
            raise CsvImportNotFoundError("CSV import row not found")
        _ensure_rows_are_unposted(row for row in rows if row.id in row_ids)
        next_rows: list[CsvImportRow] = []
        for row in rows:
            if row.id not in row_ids:
                next_rows.append(row)
                continue
            duplicate = _duplicate_with_decision(
                row.duplicate,
                decision,
                match_transaction_id=match_transaction_id,
            )
            if duplicate is None:
                next_rows.append(row)
                continue
            updated_row = replace(row, duplicate=duplicate)
            if duplicate.get("decision") == "confirmed_duplicate":
                updated_row = replace(updated_row, decision="exclude")
            elif duplicate.get("decision") == "not_duplicate":
                updated_row = replace(updated_row, decision="include")
            next_rows.append(updated_row)
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    async def assign_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        field: str,
        entity: dict[str, Any],
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        selected = [row for row in rows if row.id in row_ids]
        if len(selected) != len(row_ids):
            raise CsvImportNotFoundError("CSV import row not found")
        _ensure_rows_are_unposted(selected)
        _validate_row_assignment(selected, field=field, entity=entity)
        next_rows: list[CsvImportRow] = []
        for row in rows:
            if row.id not in row_ids:
                next_rows.append(row)
                continue
            assigned = replace(
                row,
                normalized_data={
                    **row.normalized_data,
                    field: dict(entity),
                },
            )
            if field == "account":
                assigned = _apply_confirmed_account_currency(
                    assigned,
                    account_matches=current.account_matches,
                    mapping=current.mapping,
                )
            next_rows.append(
                reconcile_row_issues(
                    assigned,
                    account_matches=current.account_matches,
                )
            )
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(current, next_rows)
        self._sessions[session_id] = updated
        return updated

    def _editable_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in _ANALYSIS_IN_PROGRESS_STATUSES:
            raise CsvImportStateError("CSV import is still being analyzed")
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        return current

    def _rewrite_rows(
        self,
        session_id: UUID,
        *,
        account_resolutions: dict[str, dict[str, Any]],
        category_resolutions: dict[str, dict[str, Any]],
    ) -> None:
        rewritten = []
        for row in self._rows.get(session_id, []):
            if row.transaction_id is not None:
                rewritten.append(row)
                continue
            normalized_data = _rewrite_row_entity_references(
                row.normalized_data,
                account_resolutions=account_resolutions,
                category_resolutions=category_resolutions,
            )
            rewritten.append(
                row
                if normalized_data is None
                else replace(row, normalized_data=normalized_data)
            )
        self._rows[session_id] = rewritten

    async def confirm_accounts(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        assignments: list[dict[str, Any]],
    ) -> CsvImportSession:
        current = self._editable_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        resolutions: dict[str, dict[str, Any]] = {}
        merged_resolutions: dict[str, dict[str, Any]] = {}
        for assignment in assignments:
            _validate_confirmed_account_assignment(assignment)
            merge_key = str(assignment.get("merge_key") or "").strip()
            resolution = merged_resolutions.get(merge_key) if merge_key else None
            if resolution is None:
                entity_id = assignment.get("entity_id")
                name = str(
                    assignment.get("name") or assignment.get("source_value") or ""
                ).strip()
                resolution = {
                    "id": str(entity_id) if entity_id else str(uuid.uuid4()),
                    "name": name,
                    "currency": _required_assignment_currency(assignment),
                }
                if merge_key:
                    merged_resolutions[merge_key] = resolution
            for key in _resolution_keys(assignment, include_name=True):
                resolutions[key] = resolution
        account_matches = _apply_match_resolutions(current.account_matches, resolutions)
        self._rewrite_rows(
            session_id,
            account_resolutions=resolutions,
            category_resolutions={},
        )
        next_rows = [
            row
            if row.transaction_id is not None
            else reconcile_row_issues(
                _apply_confirmed_account_currency(
                    row,
                    account_matches=tuple(account_matches),
                    mapping=current.mapping,
                ),
                account_matches=tuple(account_matches),
            )
            for row in self._rows.get(session_id, [])
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(
            replace(
                current,
                account_matches=tuple(account_matches),
                entity_setup=_confirmed_entity_setup(
                    current.entity_setup,
                    accounts_confirmed_at=datetime.now(timezone.utc).isoformat(),
                ),
            ),
            next_rows,
        )
        self._sessions[session_id] = updated
        return updated

    async def confirm_categories(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        source: str,
        strategy_id: str | None,
        tree: list[dict[str, Any]],
    ) -> CsvImportSession:
        current = self._editable_session(
            session_id=session_id,
            owner_user_id=owner_user_id,
            version=version,
        )
        if not current.entity_setup.get("accounts_confirmed_at"):
            raise CsvImportStateError("Confirm accounts before confirming categories")
        resolutions: dict[str, dict[str, Any]] = {}

        def walk(nodes: list[dict[str, Any]], parent_path: tuple[str, ...]) -> None:
            for node in nodes:
                name = str(node.get("name") or "").strip()
                if not name:
                    raise CsvImportStateError("Confirmed category name is empty")
                entity_id = node.get("entity_id")
                path = (*parent_path, name)
                resolution = {
                    "id": str(entity_id) if entity_id else str(uuid.uuid4()),
                    "name": name,
                    "path": list(path),
                    "type": str(node.get("category_type") or "expense"),
                }
                for source_value in node.get("source_values") or []:
                    text = str(source_value).strip().casefold()
                    if text:
                        resolutions[f"sv:{text}"] = resolution
                walk(list(node.get("children") or []), path)

        walk(tree, ())
        category_matches = _apply_match_resolutions(
            current.category_matches, resolutions
        )
        self._rewrite_rows(
            session_id,
            account_resolutions={},
            category_resolutions=resolutions,
        )
        next_rows = [
            row
            if row.transaction_id is not None
            else reconcile_row_issues(row, account_matches=current.account_matches)
            for row in self._rows.get(session_id, [])
        ]
        self._rows[session_id] = next_rows
        updated = _apply_review_session_state(
            replace(
                current,
                category_matches=tuple(category_matches),
                entity_setup=_confirmed_entity_setup(
                    current.entity_setup,
                    categories_confirmed_at=datetime.now(timezone.utc).isoformat(),
                    category_source=source,
                    strategy_id=strategy_id,
                ),
            ),
            next_rows,
        )
        self._sessions[session_id] = updated
        return updated

    async def review_recurring_candidate(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        candidate_id: str,
        classification: str,
        details: dict[str, Any],
        confirmed_fields: list[str] | None = None,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        rows = self._rows.get(session_id, [])
        _ensure_rows_are_unposted(rows)
        try:
            mapping = with_recurring_review(
                current.mapping,
                candidate_id=candidate_id,
                classification=classification,
                details=details,
                confirmed_fields=confirmed_fields,
            )
        except ValueError as exc:
            raise CsvImportStateError(str(exc)) from exc
        updated = _apply_review_session_state(
            replace(current, mapping=mapping),
            rows,
        )
        self._sessions[session_id] = updated
        return updated

    async def update_mapping(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        mapping: dict,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        if any(
            row.transaction_id is not None for row in self._rows.get(session_id, [])
        ):
            raise CsvImportStateError(
                "CSV imports with posted rows cannot change their mapping"
            )
        updated = replace(
            current,
            status=CsvImportStatus.NEEDS_INPUT,
            version=current.version + 1,
            mapping=dict(mapping),
            entity_setup=_mapping_confirmed_entity_setup(current.entity_setup),
            progress=replace(
                current.progress,
                stage=CsvImportStatus.NEEDS_INPUT.value,
            ),
            allowed_actions=("view", "reanalyze", "delete_raw_data"),
        )
        self._sessions[session_id] = updated
        return updated

    async def queue_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        if current.version != version:
            raise CsvImportVersionConflictError(current.version)
        if current.status in _ANALYSIS_IN_PROGRESS_STATUSES:
            raise CsvImportStateError("CSV import is already being analyzed")
        if current.status in {CsvImportStatus.COMMITTING, CsvImportStatus.COMMITTED}:
            raise CsvImportStateError("Committed CSV imports cannot be reanalyzed")
        if any(
            row.transaction_id is not None for row in self._rows.get(session_id, [])
        ):
            raise CsvImportStateError(
                "CSV imports with posted rows cannot be reanalyzed"
            )
        mapping = dict(current.mapping)
        mapping.pop("failed_operation", None)
        updated = replace(
            current,
            status=CsvImportStatus.QUEUED,
            version=current.version + 1,
            task_id=None,
            mapping=mapping,
            progress=replace(current.progress, stage="queued", completed=0, total=4),
            last_error=None,
            allowed_actions=("view", "delete_raw_data"),
        )
        self._sessions[session_id] = updated
        return updated


class PostgresCsvImportStore:
    """Owner-scoped PostgreSQL persistence used by API and Celery workers."""

    @staticmethod
    def _to_domain(row: CsvImportSessionModel) -> CsvImportSession:
        from vestry.imports.contracts import CsvImportProgress, CsvImportStatus

        return CsvImportSession(
            id=row.id,
            owner_user_id=row.owner_user_id,
            ledger_id=row.ledger_id,
            status=CsvImportStatus(row.status),
            filename=row.filename,
            content_type=row.content_type,
            file_size_bytes=row.file_size_bytes,
            file_sha256=row.file_sha256,
            schema_fingerprint=row.schema_fingerprint,
            encoding=row.encoding,
            delimiter=row.delimiter,
            header_row=row.header_row,
            version=row.version,
            progress=CsvImportProgress(
                stage=row.progress_stage,
                completed=row.progress_completed,
                total=row.progress_total,
            ),
            task_id=row.task_id,
            counts={str(key): int(value) for key, value in row.counts.items()},
            mapping=dict(row.mapping),
            account_matches=tuple(row.account_matches),
            category_matches=tuple(row.category_matches),
            allowed_actions=tuple(str(value) for value in row.allowed_actions),
            last_error=row.last_error,
            raw_expires_at=row.raw_expires_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            entity_setup=dict(row.entity_setup or {}),
        )

    @staticmethod
    def _resolution_item_to_domain(
        row: CsvReviewResolutionItemModel,
    ) -> CsvReviewResolutionItem:
        return CsvReviewResolutionItem(
            id=row.id,
            run_id=row.run_id,
            session_id=row.session_id,
            row_id=row.row_id,
            checklist_id=row.checklist_id,
            field=row.field,
            proposed_value=dict(row.proposed_value or {}),
            source=row.source,
            confidence=float(row.confidence) if row.confidence is not None else None,
            evidence=row.evidence,
            basis_fingerprint=row.basis_fingerprint,
            atomic_group_id=row.atomic_group_id,
            status=CsvReviewResolutionItemStatus(row.status),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _resolution_item_to_model(
        item: CsvReviewResolutionItem,
        *,
        owner_user_id: str,
    ) -> CsvReviewResolutionItemModel:
        return CsvReviewResolutionItemModel(
            id=item.id,
            run_id=item.run_id,
            session_id=item.session_id,
            row_id=item.row_id,
            owner_user_id=owner_user_id,
            checklist_id=item.checklist_id,
            field=item.field,
            proposed_value=dict(item.proposed_value),
            source=item.source,
            confidence=item.confidence,
            evidence=item.evidence,
            basis_fingerprint=item.basis_fingerprint,
            atomic_group_id=item.atomic_group_id,
            status=item.status.value,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )

    @staticmethod
    def _resolution_run_to_domain(
        row: CsvReviewResolutionRunModel,
        *,
        run_rows: tuple[CsvReviewResolutionRowModel, ...] = (),
        items: tuple[CsvReviewResolutionItem, ...] = (),
    ) -> CsvReviewResolutionRun:
        return CsvReviewResolutionRun(
            id=row.id,
            session_id=row.session_id,
            owner_user_id=row.owner_user_id,
            base_session_version=row.base_session_version,
            selection_hash=row.selection_hash,
            selected_row_ids=tuple(value.row_id for value in run_rows),
            status=CsvReviewResolutionRunStatus(row.status),
            provider=row.provider,
            model=row.model,
            row_statuses={str(value.row_id): value.status for value in run_rows},
            token_usage={
                str(key): int(value) for key, value in (row.token_usage or {}).items()
            },
            task_id=row.task_id,
            error=row.error,
            created_at=row.created_at,
            updated_at=row.updated_at,
            items=items,
            trajectory=tuple(dict(event) for event in (row.trajectory or [])),
            prompt_version=row.prompt_version,
        )

    async def _loaded_resolution_run(
        self,
        db: Any,
        row: CsvReviewResolutionRunModel,
    ) -> CsvReviewResolutionRun:
        run_row_models = (
            (
                await db.execute(
                    select(CsvReviewResolutionRowModel)
                    .where(CsvReviewResolutionRowModel.run_id == row.id)
                    .order_by(CsvReviewResolutionRowModel.position)
                )
            )
            .scalars()
            .all()
        )
        item_rows = (
            (
                await db.execute(
                    select(CsvReviewResolutionItemModel)
                    .where(CsvReviewResolutionItemModel.run_id == row.id)
                    .order_by(
                        CsvReviewResolutionItemModel.created_at,
                        CsvReviewResolutionItemModel.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        return self._resolution_run_to_domain(
            row,
            run_rows=tuple(run_row_models),
            items=tuple(self._resolution_item_to_domain(item) for item in item_rows),
        )

    async def create_session(
        self,
        session: CsvImportSession,
        *,
        raw_bytes: bytes,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = CsvImportSessionModel(
                id=session.id,
                owner_user_id=session.owner_user_id,
                ledger_id=session.ledger_id,
                status=session.status.value,
                filename=session.filename,
                content_type=session.content_type,
                file_size_bytes=session.file_size_bytes,
                file_sha256=session.file_sha256,
                mapping=session.mapping,
                source_profile={},
                counts=session.counts,
                account_matches=list(session.account_matches),
                category_matches=list(session.category_matches),
                entity_setup=dict(session.entity_setup),
                allowed_actions=list(session.allowed_actions),
                progress_stage=session.progress.stage,
                progress_completed=session.progress.completed,
                progress_total=session.progress.total,
                task_id=session.task_id,
                version=session.version,
                last_error=session.last_error,
                raw_expires_at=session.raw_expires_at,
                created_at=session.created_at,
                updated_at=session.updated_at,
            )
            db.add(row)
            await db.flush()
            db.add(CsvImportBlobModel(session_id=session.id, payload=raw_bytes))
            await db.flush()
            return self._to_domain(row)

    async def set_task_id(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        task_id: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise KeyError(session_id)
            if row.version != version or CsvImportStatus(
                row.status
            ) not in _in_progress_statuses_for_operation(operation):
                return self._to_domain(row)
            row.task_id = task_id
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def get_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvImportSession | None:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if row is None:
                return None
            current = self._to_domain(row)
            if current.status not in {
                CsvImportStatus.NEEDS_INPUT,
                CsvImportStatus.READY,
            }:
                return current
            row_models = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return _heal_editable_review_snapshot(
                current,
                [_row_to_domain(item) for item in row_models],
            )

    async def infer_failed_operation(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> str | None:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if row is None:
                return None
            marker = str((row.mapping or {}).get("failed_operation") or "")
            if marker in {"analysis", "commit"}:
                return marker
            posted_row_id = await db.scalar(
                select(CsvImportRowModel.id)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.transaction_id.is_not(None),
                )
                .limit(1)
            )
            if row.commit_idempotency_key is not None or posted_row_id is not None:
                return "commit"
            return "analysis"

    async def list_sessions(
        self,
        *,
        owner_user_id: str,
        limit: int,
    ) -> tuple[CsvImportSession, ...]:
        async with session_scope() as db:
            rows = (
                (
                    await db.execute(
                        select(CsvImportSessionModel)
                        .where(CsvImportSessionModel.owner_user_id == owner_user_id)
                        .order_by(
                            CsvImportSessionModel.updated_at.desc(),
                            CsvImportSessionModel.created_at.desc(),
                            CsvImportSessionModel.id.desc(),
                        )
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            return tuple(self._to_domain(row) for row in rows)

    async def get_raw_bytes(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bytes | None:
        async with session_scope() as db:
            payload = await db.scalar(
                select(CsvImportBlobModel.payload)
                .join(
                    CsvImportSessionModel,
                    CsvImportSessionModel.id == CsvImportBlobModel.session_id,
                )
                .where(
                    CsvImportBlobModel.session_id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            return bytes(payload) if payload is not None else None

    async def get_learned_mapping(
        self,
        *,
        owner_user_id: str,
        ledger_id: UUID,
        schema_fingerprint: str,
    ) -> dict | None:
        async with session_scope() as db:
            mapping = await db.scalar(
                select(CsvImportProfileModel.mapping).where(
                    CsvImportProfileModel.owner_user_id == owner_user_id,
                    CsvImportProfileModel.ledger_id == ledger_id,
                    CsvImportProfileModel.schema_fingerprint == schema_fingerprint,
                )
            )
            return dict(mapping) if mapping is not None else None

    async def complete_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        profile: CsvProfile,
        schema_fingerprint: str,
        mapping: dict,
        status: CsvImportStatus,
        rows: tuple[CsvImportRow, ...] | None = None,
        account_matches: tuple[dict, ...] = (),
        category_matches: tuple[dict, ...] = (),
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise KeyError(session_id)
            if (
                session_row.version != version
                or CsvImportStatus(session_row.status)
                not in _ANALYSIS_IN_PROGRESS_STATUSES
            ):
                return self._to_domain(session_row)

            posted_row_id = await db.scalar(
                select(CsvImportRowModel.id)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.transaction_id.is_not(None),
                )
                .limit(1)
            )
            if posted_row_id is not None:
                raise CsvImportStateError(
                    "CSV imports with posted rows cannot replace staged analysis"
                )

            await db.execute(
                delete(CsvImportRowModel).where(
                    CsvImportRowModel.session_id == session_id
                )
            )
            staged_rows = rows
            if staged_rows is None:
                staged_rows = tuple(
                    CsvImportRow(
                        id=UUID(int=index),
                        row_number=index,
                        raw_data=dict(
                            zip(profile.headers, parsed.values, strict=False)
                        ),
                        normalized_data={},
                        confidence=None,
                        decision="include",
                        issues=(),
                        duplicate=None,
                        relationship=None,
                        fingerprint=None,
                        transaction_id=None,
                    )
                    for index, parsed in enumerate(profile.rows, start=1)
                )
            for offset in range(0, len(staged_rows), 1000):
                batch = staged_rows[offset : offset + 1000]
                db.add_all(
                    [
                        CsvImportRowModel(
                            id=staged.id,
                            session_id=session_id,
                            row_number=staged.row_number,
                            raw_data=staged.raw_data,
                            normalized_data=staged.normalized_data,
                            confidence=staged.confidence,
                            decision=staged.decision,
                            issues=list(staged.issues),
                            duplicate=staged.duplicate,
                            relationship=staged.relationship,
                            fingerprint=staged.fingerprint,
                            review_complete=row_readiness_complete(
                                staged,
                                account_matches=account_matches,
                            ),
                            review_transaction_type=_row_transaction_type(staged),
                        )
                        for staged in batch
                    ]
                )
                await db.flush()

            session_row.status = status.value
            session_row.schema_fingerprint = schema_fingerprint
            session_row.encoding = profile.encoding
            session_row.delimiter = profile.delimiter
            session_row.header_row = profile.header_row_index
            session_row.mapping = mapping
            session_row.account_matches = list(account_matches)
            session_row.category_matches = list(category_matches)
            session_row.source_profile = _serialize_profile(profile)
            session_row.counts = _with_to_review_count(
                {
                    "total": profile.row_count,
                    "included": sum(row.decision == "include" for row in staged_rows),
                    "excluded": sum(row.decision == "exclude" for row in staged_rows),
                    "duplicates": sum(row.duplicate is not None for row in staged_rows),
                    "issues": sum(
                        _row_has_non_duplicate_issue(row) for row in staged_rows
                    ),
                },
                staged_rows,
                account_matches=account_matches,
                mapping=mapping,
            )
            session_row.progress_stage = status.value
            session_row.progress_completed = 4
            session_row.progress_total = 4
            session_row.allowed_actions = list(
                _analysis_actions(
                    status=status,
                    included=int(session_row.counts["pending"]),
                )
            )
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def list_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        page: int,
        page_size: int,
        decision: str | None = None,
        attention: str | None = None,
        resolution_status: str | None = None,
        pending_only: bool = False,
        recurring_only: bool = False,
        transaction_type: str | None = None,
        confidence: str | None = None,
        account_id: UUID | None = None,
        category_id: UUID | None = None,
    ) -> CsvImportRowPage | None:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if session_row is None:
                return None
            account_matches = tuple(session_row.account_matches or [])
            row_mapping = dict(session_row.mapping or {})
            recurring_groups = recurring_candidate_row_groups_from_mapping(row_mapping)
            recurring_representatives = tuple(
                group[0] for group in recurring_groups if group
            )
            pending_recurring_representatives = tuple(
                group[0]
                for group in recurring_candidate_row_groups_from_mapping(
                    row_mapping,
                    review_status="pending",
                )
                if group
            )
            filters = [CsvImportRowModel.session_id == session_id]
            if attention == "incomplete":
                incomplete_filter = CsvImportRowModel.review_complete.is_(False)
                if pending_recurring_representatives:
                    incomplete_filter = incomplete_filter | (
                        CsvImportRowModel.row_number.in_(
                            pending_recurring_representatives
                        )
                    )
                filters.extend(
                    (
                        CsvImportRowModel.transaction_id.is_(None),
                        CsvImportRowModel.decision != "exclude",
                        incomplete_filter,
                    )
                )
            elif decision is not None:
                filters.append(CsvImportRowModel.decision == decision)
            if pending_only:
                filters.append(CsvImportRowModel.transaction_id.is_(None))
            if confidence == "high":
                filters.append(
                    CsvImportRowModel.confidence >= _HIGH_CONFIDENCE_THRESHOLD
                )
            elif confidence == "medium":
                filters.extend(
                    (
                        CsvImportRowModel.confidence >= _MEDIUM_CONFIDENCE_THRESHOLD,
                        CsvImportRowModel.confidence < _HIGH_CONFIDENCE_THRESHOLD,
                    )
                )
            elif confidence == "low":
                filters.append(
                    (CsvImportRowModel.confidence < _MEDIUM_CONFIDENCE_THRESHOLD)
                    | CsvImportRowModel.confidence.is_(None)
                )
            if account_id is not None:
                filters.append(
                    CsvImportRowModel.normalized_data["account"]["id"].astext
                    == str(account_id)
                )
            if category_id is not None:
                filters.append(
                    CsvImportRowModel.normalized_data["category"]["id"].astext
                    == str(category_id)
                )
            if recurring_only:
                filters.append(
                    CsvImportRowModel.row_number.in_(recurring_representatives or (-1,))
                )

            resolution_count_filters = list(filters)
            if transaction_type is not None:
                resolution_count_filters.append(
                    CsvImportRowModel.review_transaction_type == transaction_type
                )
            resolution_bucket = _resolution_bucket_sql(
                CsvImportRowModel.ai_resolution_status
            )
            resolution_count_rows = (
                await db.execute(
                    select(resolution_bucket, func.count(CsvImportRowModel.id))
                    .where(*resolution_count_filters)
                    .group_by(resolution_bucket)
                )
            ).all()
            resolution_status_counts = dict.fromkeys(_RESOLUTION_FILTERS, 0)
            for bucket, count in resolution_count_rows:
                if bucket in resolution_status_counts:
                    resolution_status_counts[str(bucket)] = int(count)
            if resolution_status is not None:
                filters.append(
                    _resolution_status_sql(
                        CsvImportRowModel.ai_resolution_status,
                        resolution_status,
                    )
                )

            recurring_count = int(
                await db.scalar(
                    select(func.count(CsvImportRowModel.id)).where(
                        *filters,
                        CsvImportRowModel.row_number.in_(
                            recurring_representatives or (-1,)
                        ),
                    )
                )
                or 0
            )
            type_count_rows = (
                await db.execute(
                    select(
                        CsvImportRowModel.review_transaction_type,
                        func.count(CsvImportRowModel.id),
                    )
                    .where(*filters)
                    .group_by(CsvImportRowModel.review_transaction_type)
                )
            ).all()
            transaction_type_counts = dict.fromkeys(_TRANSACTION_TYPES, 0)
            for raw_transaction_type, count in type_count_rows:
                if raw_transaction_type in transaction_type_counts:
                    transaction_type_counts[raw_transaction_type] = int(count)
            if transaction_type is not None:
                filters.append(
                    CsvImportRowModel.review_transaction_type == transaction_type
                )

            total = int(
                await db.scalar(
                    select(func.count(CsvImportRowModel.id)).where(*filters)
                )
                or 0
            )
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(*filters)
                        .order_by(CsvImportRowModel.row_number.asc())
                        .offset((page - 1) * page_size)
                        .limit(page_size)
                    )
                )
                .scalars()
                .all()
            )
            return CsvImportRowPage(
                items=tuple(
                    _present_row(
                        _row_to_domain(row),
                        account_matches=account_matches,
                        mapping=row_mapping,
                    )
                    for row in rows
                ),
                page=page,
                page_size=page_size,
                total=total,
                pages=max(1, (total + page_size - 1) // page_size),
                transaction_type_counts=transaction_type_counts,
                recurring_count=recurring_count,
                resolution_status_counts=resolution_status_counts,
            )

    async def get_row(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_id: UUID,
    ) -> CsvImportRow | None:
        async with session_scope() as db:
            result = await db.execute(
                select(CsvImportSessionModel, CsvImportRowModel)
                .join(
                    CsvImportRowModel,
                    CsvImportRowModel.session_id == CsvImportSessionModel.id,
                )
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                    CsvImportRowModel.id == row_id,
                )
            )
            record = result.one_or_none()
            if record is None:
                return None
            session_row, row_model = record
            return _present_row(
                _row_to_domain(row_model),
                account_matches=tuple(session_row.account_matches or []),
                mapping=dict(session_row.mapping or {}),
            )

    async def get_rows_by_numbers(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_numbers: set[int],
    ) -> dict[int, CsvImportRow]:
        if not row_numbers:
            return {}
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            account_matches = tuple(session_row.account_matches or [])
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.row_number.in_(row_numbers),
                        )
                    )
                )
                .scalars()
                .all()
            )
            return {
                row.row_number: _present_row(
                    _row_to_domain(row),
                    account_matches=account_matches,
                    mapping=dict(session_row.mapping or {}),
                )
                for row in rows
            }

    async def get_rows_by_ids(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_ids: set[UUID],
    ) -> tuple[CsvImportRow, ...]:
        if not row_ids:
            return ()
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            row_models = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(row_ids),
                        )
                        .order_by(CsvImportRowModel.row_number)
                    )
                )
                .scalars()
                .all()
            )
            if len(row_models) != len(row_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            account_matches = tuple(session_row.account_matches or [])
            return tuple(
                _present_row(
                    _row_to_domain(row),
                    account_matches=account_matches,
                    mapping=dict(session_row.mapping or {}),
                )
                for row in row_models
            )

    async def begin_review_resolution_run(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: tuple[UUID, ...],
        provider: str,
        model: str,
    ) -> CsvReviewResolutionDispatchClaim:
        if not row_ids or len(row_ids) != len(set(row_ids)):
            raise CsvImportStateError("Select one or more distinct CSV rows")
        ordered_ids = tuple(sorted(row_ids, key=str))
        selection_hash = csv_review_resolution_selection_hash(
            session_id=session_id,
            version=version,
            row_ids=ordered_ids,
            provider=provider,
            model=model,
        )
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            setup = dict(session_row.entity_setup or {})
            if not setup.get("accounts_confirmed_at"):
                raise CsvImportStateError("Confirm accounts before resolving reviews")
            if not setup.get("categories_confirmed_at"):
                raise CsvImportStateError("Confirm categories before resolving reviews")
            await db.execute(
                select(
                    func.pg_advisory_xact_lock(func.hashtextextended(selection_hash, 0))
                )
            )
            known_ids = set(
                (
                    await db.execute(
                        select(CsvImportRowModel.id).where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(ordered_ids),
                            CsvImportRowModel.transaction_id.is_(None),
                        )
                    )
                ).scalars()
            )
            if known_ids != set(ordered_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            candidate = await db.scalar(
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.session_id == session_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                    CsvReviewResolutionRunModel.selection_hash == selection_hash,
                    CsvReviewResolutionRunModel.status.in_(
                        [
                            CsvReviewResolutionRunStatus.QUEUED.value,
                            CsvReviewResolutionRunStatus.WORKING.value,
                            CsvReviewResolutionRunStatus.READY.value,
                        ]
                    ),
                )
                .with_for_update()
            )
            if candidate is not None:
                candidate_statuses = tuple(
                    (
                        await db.execute(
                            select(CsvReviewResolutionRowModel.status).where(
                                CsvReviewResolutionRowModel.run_id == candidate.id
                            )
                        )
                    ).scalars()
                )
                reusable = (
                    candidate_statuses
                    and all(status != "unprocessed" for status in candidate_statuses)
                    and (
                        candidate.status == CsvReviewResolutionRunStatus.READY.value
                        or candidate.task_id is not None
                    )
                )
                if reusable:
                    return CsvReviewResolutionDispatchClaim(
                        await self._loaded_resolution_run(db, candidate),
                        should_dispatch=False,
                    )
                candidate.status = CsvReviewResolutionRunStatus.FAILED.value
                candidate.error = "The prior resolution can no longer be resumed."
                await db.execute(
                    update(CsvReviewResolutionRowModel)
                    .where(CsvReviewResolutionRowModel.run_id == candidate.id)
                    .values(status="failed")
                )
                await db.flush()

            await db.execute(
                update(CsvReviewResolutionItemModel)
                .where(
                    CsvReviewResolutionItemModel.session_id == session_id,
                    CsvReviewResolutionItemModel.row_id.in_(ordered_ids),
                    CsvReviewResolutionItemModel.status
                    == CsvReviewResolutionItemStatus.RESOLVED.value,
                )
                .values(status=CsvReviewResolutionItemStatus.STALE.value)
            )
            run_id = uuid.uuid4()
            run_row = CsvReviewResolutionRunModel(
                id=run_id,
                session_id=session_id,
                owner_user_id=owner_user_id,
                base_session_version=version,
                selection_hash=selection_hash,
                status=CsvReviewResolutionRunStatus.QUEUED.value,
                provider=provider,
                model=model,
                token_usage={},
                task_id=str(run_id),
            )
            db.add(run_row)
            await db.flush()
            db.add_all(
                [
                    CsvReviewResolutionRowModel(
                        run_id=run_row.id,
                        row_id=row_id,
                        session_id=session_id,
                        owner_user_id=owner_user_id,
                        position=position,
                        status="queued",
                    )
                    for position, row_id in enumerate(ordered_ids)
                ]
            )
            await db.execute(
                update(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id.in_(ordered_ids),
                )
                .values(
                    ai_resolution_run_id=run_row.id,
                    ai_resolution_status="queued",
                )
            )
            await db.flush()
            await db.refresh(run_row)
            return CsvReviewResolutionDispatchClaim(
                await self._loaded_resolution_run(db, run_row),
                should_dispatch=True,
            )

    async def mark_review_resolution_working(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.id == run_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(run_id)
            if row.status == CsvReviewResolutionRunStatus.QUEUED.value:
                row.status = CsvReviewResolutionRunStatus.WORKING.value
                await db.execute(
                    update(CsvReviewResolutionRowModel)
                    .where(CsvReviewResolutionRowModel.run_id == run_id)
                    .values(status="working")
                )
                await db.execute(
                    update(CsvImportRowModel)
                    .where(CsvImportRowModel.ai_resolution_run_id == run_id)
                    .values(ai_resolution_status="working")
                )
                await db.flush()
                await db.refresh(row)
            return await self._loaded_resolution_run(db, row)

    async def record_review_resolution_row(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        row_id: UUID,
        items: tuple[CsvReviewResolutionItem, ...],
        status: str,
    ) -> CsvReviewResolutionRun:
        if status not in _COMPLETED_RESOLUTION_ROW_STATUSES:
            raise CsvImportStateError("Invalid completed review resolution row status")
        async with session_scope() as db:
            run_row = await db.scalar(
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.id == run_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if run_row is None:
                raise CsvImportNotFoundError(run_id)
            if run_row.status == CsvReviewResolutionRunStatus.FAILED.value:
                raise CsvImportStateError(
                    "Failed review resolution runs cannot progress"
                )
            resolution_row = await db.scalar(
                select(CsvReviewResolutionRowModel)
                .where(
                    CsvReviewResolutionRowModel.run_id == run_id,
                    CsvReviewResolutionRowModel.row_id == row_id,
                )
                .with_for_update()
            )
            if resolution_row is None:
                raise CsvImportStateError("Review resolution row is outside this run")
            for item in items:
                if item.run_id != run_id or item.row_id != row_id:
                    raise CsvImportStateError(
                        "Review resolution item is outside this row"
                    )
            existing_ids = set(
                (
                    await db.execute(
                        select(CsvReviewResolutionItemModel.id).where(
                            CsvReviewResolutionItemModel.id.in_(
                                tuple(item.id for item in items)
                            )
                        )
                    )
                )
                .scalars()
                .all()
            )
            db.add_all(
                [
                    self._resolution_item_to_model(
                        item,
                        owner_user_id=owner_user_id,
                    )
                    for item in items
                    if item.id not in existing_ids
                ]
            )
            resolution_row.status = status
            run_row.updated_at = datetime.now(timezone.utc)
            await db.execute(
                update(CsvImportRowModel)
                .where(
                    CsvImportRowModel.ai_resolution_run_id == run_id,
                    CsvImportRowModel.id == row_id,
                )
                .values(ai_resolution_status=status)
            )
            await db.flush()
            await db.refresh(run_row)
            return await self._loaded_resolution_run(db, run_row)

    async def complete_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        items: tuple[CsvReviewResolutionItem, ...],
        row_statuses: dict[str, str],
        provider: str,
        model: str,
        token_usage: dict[str, int],
        trajectory: tuple[dict[str, Any], ...] = (),
        prompt_version: str | None = None,
    ) -> CsvReviewResolutionRun:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.id == run_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(run_id)
            if row.status == CsvReviewResolutionRunStatus.READY.value:
                return await self._loaded_resolution_run(db, row)
            if row.status == CsvReviewResolutionRunStatus.FAILED.value:
                raise CsvImportStateError(
                    "Failed review resolution runs cannot complete"
                )
            run_row_models = (
                (
                    await db.execute(
                        select(CsvReviewResolutionRowModel)
                        .where(CsvReviewResolutionRowModel.run_id == run_id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            selected_ids = {value.row_id for value in run_row_models}
            _validate_completed_resolution_row_statuses(selected_ids, row_statuses)
            existing_item_ids = set(
                (
                    await db.execute(
                        select(CsvReviewResolutionItemModel.id).where(
                            CsvReviewResolutionItemModel.run_id == run_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            for item in items:
                if item.run_id != run_id or item.row_id not in selected_ids:
                    raise CsvImportStateError(
                        "Review resolution item is outside this run"
                    )
                if item.id not in existing_item_ids:
                    db.add(
                        self._resolution_item_to_model(
                            item,
                            owner_user_id=owner_user_id,
                        )
                    )
            row.status = CsvReviewResolutionRunStatus.READY.value
            row.provider = provider
            row.model = model
            row.token_usage = dict(token_usage)
            row.trajectory = [dict(event) for event in trajectory]
            row.prompt_version = prompt_version
            row.error = None
            for run_row_model in run_row_models:
                run_row_model.status = row_statuses[str(run_row_model.row_id)]
            for status_value in _COMPLETED_RESOLUTION_ROW_STATUSES:
                status_ids = tuple(
                    UUID(row_id)
                    for row_id, value in row_statuses.items()
                    if value == status_value
                )
                if status_ids:
                    await db.execute(
                        update(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.ai_resolution_run_id == run_id,
                            CsvImportRowModel.id.in_(status_ids),
                        )
                        .values(ai_resolution_status=status_value)
                    )
            await db.flush()
            await db.refresh(row)
            return await self._loaded_resolution_run(db, row)

    async def fail_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        error: str,
    ) -> CsvReviewResolutionRun:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.id == run_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(run_id)
            if row.status != CsvReviewResolutionRunStatus.READY.value:
                row.status = CsvReviewResolutionRunStatus.FAILED.value
                await db.execute(
                    update(CsvReviewResolutionRowModel)
                    .where(CsvReviewResolutionRowModel.run_id == run_id)
                    .values(status="failed")
                )
                await db.execute(
                    update(CsvImportRowModel)
                    .where(CsvImportRowModel.ai_resolution_run_id == run_id)
                    .values(ai_resolution_status="failed")
                )
                row.error = error
                await db.flush()
                await db.refresh(row)
            return await self._loaded_resolution_run(db, row)

    async def get_review_resolution_run(
        self,
        *,
        session_id: UUID,
        run_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun | None:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvReviewResolutionRunModel).where(
                    CsvReviewResolutionRunModel.id == run_id,
                    CsvReviewResolutionRunModel.session_id == session_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                )
            )
            if row is None:
                return None
            return await self._loaded_resolution_run(db, row)

    async def get_latest_active_review_resolution_run(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionRun | None:
        async with session_scope() as db:
            session_version = await db.scalar(
                select(CsvImportSessionModel.version).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if session_version is None:
                raise CsvImportNotFoundError(session_id)
            active_row_exists = (
                select(CsvReviewResolutionRowModel.run_id)
                .where(
                    CsvReviewResolutionRowModel.run_id
                    == CsvReviewResolutionRunModel.id,
                    CsvReviewResolutionRowModel.status.in_(
                        ["queued", "working", "ready", "needs_user"]
                    ),
                )
                .exists()
            )
            row = await db.scalar(
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.session_id == session_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                    CsvReviewResolutionRunModel.base_session_version == session_version,
                    CsvReviewResolutionRunModel.status.in_(
                        [
                            CsvReviewResolutionRunStatus.QUEUED.value,
                            CsvReviewResolutionRunStatus.WORKING.value,
                            CsvReviewResolutionRunStatus.READY.value,
                        ]
                    ),
                    active_row_exists,
                )
                .order_by(CsvReviewResolutionRunModel.created_at.desc())
                .limit(1)
            )
            return await self._loaded_resolution_run(db, row) if row else None

    async def get_review_resolution_overlay(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        row_ids: set[UUID],
    ) -> tuple[dict[UUID, str], dict[UUID, tuple[CsvReviewResolutionItem, ...]]]:
        if not row_ids:
            return {}, {}
        async with session_scope() as db:
            exists = await db.scalar(
                select(CsvImportSessionModel.id).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if exists is None:
                raise CsvImportNotFoundError(session_id)
            current_rows = (
                await db.execute(
                    select(
                        CsvImportRowModel.id,
                        CsvImportRowModel.ai_resolution_run_id,
                        CsvImportRowModel.ai_resolution_status,
                    ).where(
                        CsvImportRowModel.session_id == session_id,
                        CsvImportRowModel.id.in_(row_ids),
                    )
                )
            ).all()
            statuses = {
                row_id: str(status)
                for row_id, _run_id, status in current_rows
                if status is not None
            }
            latest_run_ids = {
                row_id: run_id
                for row_id, run_id, _status in current_rows
                if run_id is not None
            }
            item_rows = (
                (
                    await db.execute(
                        select(CsvReviewResolutionItemModel)
                        .where(
                            CsvReviewResolutionItemModel.session_id == session_id,
                            CsvReviewResolutionItemModel.owner_user_id == owner_user_id,
                            CsvReviewResolutionItemModel.row_id.in_(row_ids),
                            CsvReviewResolutionItemModel.status
                            == CsvReviewResolutionItemStatus.RESOLVED.value,
                        )
                        .order_by(CsvReviewResolutionItemModel.created_at)
                    )
                )
                .scalars()
                .all()
            )
            by_row: dict[UUID, list[CsvReviewResolutionItem]] = {}
            for item_row in item_rows:
                if latest_run_ids.get(item_row.row_id) != item_row.run_id:
                    continue
                by_row.setdefault(item_row.row_id, []).append(
                    self._resolution_item_to_domain(item_row)
                )
            return statuses, {
                row_id: tuple(values) for row_id, values in by_row.items()
            }

    async def accept_review_resolution_run(
        self,
        *,
        session_id: UUID,
        run_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, CsvReviewResolutionRun]:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            run_row = await db.scalar(
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.id == run_id,
                    CsvReviewResolutionRunModel.session_id == session_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if run_row is None:
                raise CsvImportNotFoundError(run_id)
            if run_row.status != CsvReviewResolutionRunStatus.READY.value:
                raise CsvImportStateError("Review resolution run is not ready")
            item_rows = (
                (
                    await db.execute(
                        select(CsvReviewResolutionItemModel)
                        .where(CsvReviewResolutionItemModel.run_id == run_id)
                        .order_by(
                            CsvReviewResolutionItemModel.row_id,
                            CsvReviewResolutionItemModel.id,
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            resolution_rows = (
                (
                    await db.execute(
                        select(CsvReviewResolutionRowModel)
                        .where(CsvReviewResolutionRowModel.run_id == run_id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            selected_ids = {value.row_id for value in resolution_rows}
            target_models = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(selected_ids),
                        )
                        .order_by(CsvImportRowModel.id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if len(target_models) != len(selected_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            domain_items = tuple(
                self._resolution_item_to_domain(item) for item in item_rows
            )
            account_matches = tuple(session_row.account_matches or [])
            target_rows = [
                _present_row(
                    _row_to_domain(row),
                    account_matches=account_matches,
                    mapping=session_row.mapping or {},
                )
                for row in target_models
            ]
            next_mapping, mapped_items, recurring_changed_ids = (
                _apply_recurring_resolution_items(
                    session_row.mapping,
                    target_rows,
                    domain_items,
                )
            )
            next_rows, next_items, changed_ids = _apply_resolution_items_to_rows(
                target_rows,
                mapped_items,
                account_matches=account_matches,
            )
            next_by_id = {row.id: row for row in next_rows}
            for target in target_models:
                if target.id in changed_ids:
                    updated = next_by_id[target.id]
                    target.normalized_data = dict(updated.normalized_data)
                    target.issues = list(updated.issues)
            next_item_by_id = {item.id: item for item in next_items}
            for item_row in item_rows:
                item_row.status = next_item_by_id[item_row.id].status.value
                item_row.updated_at = next_item_by_id[item_row.id].updated_at

            row_statuses: dict[UUID, str] = {}
            for row_id in selected_ids:
                row_statuses[row_id] = _applied_row_resolution_status(
                    next_by_id[row_id],
                    (item for item in next_items if item.row_id == row_id),
                    mapping=next_mapping,
                    account_matches=account_matches,
                )
            for resolution_row in resolution_rows:
                resolution_row.status = row_statuses[resolution_row.row_id]
            for row_id, row_status in row_statuses.items():
                await db.execute(
                    update(CsvImportRowModel)
                    .where(
                        CsvImportRowModel.id == row_id,
                        CsvImportRowModel.ai_resolution_run_id == run_id,
                    )
                    .values(ai_resolution_status=row_status)
                )

            if changed_ids or recurring_changed_ids:
                await db.flush()
                all_models = (
                    (
                        await db.execute(
                            select(CsvImportRowModel).where(
                                CsvImportRowModel.session_id == session_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                session_row.mapping = next_mapping
                _set_session_to_review_count(session_row, all_models)
                session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            await db.refresh(run_row)
            return (
                self._to_domain(session_row),
                await self._loaded_resolution_run(db, run_row),
            )

    async def accept_review_resolution_rows(
        self,
        *,
        session_id: UUID,
        row_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, int]:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            selected_ids = set(row_ids)
            if not selected_ids:
                raise CsvImportStateError("Select at least one ready row")
            current_overlay_rows = (
                await db.execute(
                    select(
                        CsvImportRowModel.id,
                        CsvImportRowModel.ai_resolution_run_id,
                        CsvImportRowModel.ai_resolution_status,
                    )
                    .where(
                        CsvImportRowModel.session_id == session_id,
                        CsvImportRowModel.id.in_(selected_ids),
                    )
                    .with_for_update()
                )
            ).all()
            latest_run_ids_by_row = {
                row_id: current_run_id
                for row_id, current_run_id, _status in current_overlay_rows
                if current_run_id is not None
            }
            current_statuses = {
                row_id: status
                for row_id, _current_run_id, status in current_overlay_rows
            }
            for row_id in selected_ids:
                if current_statuses.get(row_id) != "ready":
                    raise CsvImportStateError(
                        "Every selected row must have a ready AI resolution"
                    )

            candidate_item_rows = (
                (
                    await db.execute(
                        select(CsvReviewResolutionItemModel)
                        .where(
                            CsvReviewResolutionItemModel.session_id == session_id,
                            CsvReviewResolutionItemModel.owner_user_id == owner_user_id,
                            CsvReviewResolutionItemModel.row_id.in_(selected_ids),
                            CsvReviewResolutionItemModel.status
                            == CsvReviewResolutionItemStatus.RESOLVED.value,
                        )
                        .order_by(
                            CsvReviewResolutionItemModel.row_id,
                            CsvReviewResolutionItemModel.id,
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            item_rows = [
                item_row
                for item_row in candidate_item_rows
                if latest_run_ids_by_row.get(item_row.row_id) == item_row.run_id
            ]
            if not item_rows or {item.row_id for item in item_rows} != selected_ids:
                raise CsvImportStateError(
                    "Every selected row must have an actionable AI resolution"
                )
            atomic_groups = {
                item.atomic_group_id for item in item_rows if item.atomic_group_id
            }
            if atomic_groups:
                linked_item_rows = (
                    (
                        await db.execute(
                            select(CsvReviewResolutionItemModel).where(
                                CsvReviewResolutionItemModel.session_id == session_id,
                                CsvReviewResolutionItemModel.owner_user_id
                                == owner_user_id,
                                CsvReviewResolutionItemModel.atomic_group_id.in_(
                                    atomic_groups
                                ),
                                CsvReviewResolutionItemModel.status
                                == CsvReviewResolutionItemStatus.RESOLVED.value,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for linked_item in linked_item_rows:
                    latest_run_id = latest_run_ids_by_row.get(linked_item.row_id)
                    if (
                        latest_run_id is not None
                        and latest_run_id == linked_item.run_id
                        and linked_item.row_id not in selected_ids
                    ):
                        raise CsvImportStateError(
                            "Linked transfer suggestions must be accepted together"
                        )

            target_models = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(selected_ids),
                        )
                        .order_by(CsvImportRowModel.id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if len(target_models) != len(selected_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            account_matches = tuple(session_row.account_matches or [])
            target_rows = [
                _present_row(
                    _row_to_domain(row),
                    account_matches=account_matches,
                    mapping=session_row.mapping or {},
                )
                for row in target_models
            ]
            domain_items = tuple(
                self._resolution_item_to_domain(item) for item in item_rows
            )
            next_mapping, mapped_items, recurring_changed_ids = (
                _apply_recurring_resolution_items(
                    session_row.mapping,
                    target_rows,
                    domain_items,
                )
            )
            next_rows, next_items, changed_ids = _apply_resolution_items_to_rows(
                target_rows,
                mapped_items,
                account_matches=account_matches,
            )
            incomplete_row_ids = {
                row.id
                for row in next_rows
                if not _row_review_is_complete(
                    row,
                    mapping=next_mapping,
                    account_matches=account_matches,
                )
            }
            if incomplete_row_ids:
                now = datetime.now(timezone.utc)
                for item_row in item_rows:
                    if item_row.row_id in incomplete_row_ids:
                        item_row.status = CsvReviewResolutionItemStatus.STALE.value
                        item_row.updated_at = now
                for row_id in incomplete_row_ids:
                    run_id = latest_run_ids_by_row[row_id]
                    await db.execute(
                        update(CsvReviewResolutionRowModel)
                        .where(
                            CsvReviewResolutionRowModel.run_id == run_id,
                            CsvReviewResolutionRowModel.row_id == row_id,
                        )
                        .values(status="unprocessed", updated_at=now)
                    )
                    await db.execute(
                        update(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.id == row_id,
                            CsvImportRowModel.ai_resolution_run_id == run_id,
                        )
                        .values(ai_resolution_status="unprocessed")
                    )
                # This state transition must survive the 409 below. The surrounding
                # session scope rolls back on exceptions, so commit the invalidation
                # before telling the client to run Intelligence Resolve again.
                await db.flush()
                await db.commit()
                raise CsvImportStateError(
                    "A selected resolution no longer clears every review; run it again"
                )
            next_by_id = {row.id: row for row in next_rows}
            for target in target_models:
                if target.id in changed_ids:
                    updated = next_by_id[target.id]
                    target.normalized_data = dict(updated.normalized_data)
                    target.issues = list(updated.issues)
            next_item_by_id = {item.id: item for item in next_items}
            for item_row in item_rows:
                next_item = next_item_by_id[item_row.id]
                item_row.status = next_item.status.value
                item_row.updated_at = next_item.updated_at

            for row_id in selected_ids:
                row_status = _applied_row_resolution_status(
                    next_by_id[row_id],
                    (item for item in next_items if item.row_id == row_id),
                    mapping=next_mapping,
                    account_matches=account_matches,
                )
                run_id = latest_run_ids_by_row[row_id]
                await db.execute(
                    update(CsvReviewResolutionRowModel)
                    .where(
                        CsvReviewResolutionRowModel.run_id == run_id,
                        CsvReviewResolutionRowModel.row_id == row_id,
                    )
                    .values(status=row_status)
                )
                await db.execute(
                    update(CsvImportRowModel)
                    .where(
                        CsvImportRowModel.id == row_id,
                        CsvImportRowModel.ai_resolution_run_id == run_id,
                    )
                    .values(ai_resolution_status=row_status)
                )

            accepted_item_count = sum(
                item.status is CsvReviewResolutionItemStatus.ACCEPTED
                for item in next_items
            )
            if changed_ids or recurring_changed_ids:
                await db.flush()
                all_models = (
                    (
                        await db.execute(
                            select(CsvImportRowModel).where(
                                CsvImportRowModel.session_id == session_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                session_row.mapping = next_mapping
                _set_session_to_review_count(session_row, all_models)
                session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row), accepted_item_count

    async def reject_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionItem:
        async with session_scope() as db:
            item_row = await db.scalar(
                select(CsvReviewResolutionItemModel)
                .where(
                    CsvReviewResolutionItemModel.id == item_id,
                    CsvReviewResolutionItemModel.session_id == session_id,
                    CsvReviewResolutionItemModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if item_row is None:
                raise CsvImportNotFoundError(item_id)
            if item_row.status == CsvReviewResolutionItemStatus.RESOLVED.value:
                item_row.status = CsvReviewResolutionItemStatus.REJECTED.value
                await db.flush()
                await db.refresh(item_row)
                remaining = await db.scalar(
                    select(func.count(CsvReviewResolutionItemModel.id)).where(
                        CsvReviewResolutionItemModel.run_id == item_row.run_id,
                        CsvReviewResolutionItemModel.row_id == item_row.row_id,
                        CsvReviewResolutionItemModel.status
                        == CsvReviewResolutionItemStatus.RESOLVED.value,
                    )
                )
                if int(remaining or 0) == 0:
                    await db.execute(
                        update(CsvReviewResolutionRowModel)
                        .where(
                            CsvReviewResolutionRowModel.run_id == item_row.run_id,
                            CsvReviewResolutionRowModel.row_id == item_row.row_id,
                        )
                        .values(status="needs_user")
                    )
                    await db.execute(
                        update(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.id == item_row.row_id,
                            CsvImportRowModel.ai_resolution_run_id == item_row.run_id,
                        )
                        .values(ai_resolution_status="needs_user")
                    )
                    await db.flush()
            return self._resolution_item_to_domain(item_row)

    async def record_post_commit_proposals(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        proposal_groups: list[dict],
        warnings: list[str],
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            mapping = dict(row.mapping)
            mapping["proposal_groups"] = [dict(value) for value in proposal_groups]
            mapping["proposal_generation_warnings"] = list(warnings)
            mapping["recurring_proposal_generation_complete"] = True
            row.mapping = mapping
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def delete_raw_data(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                return False
            await db.execute(
                delete(CsvImportBlobModel).where(
                    CsvImportBlobModel.session_id == session_id
                )
            )
            await db.execute(
                update(CsvImportRowModel)
                .where(CsvImportRowModel.session_id == session_id)
                .values(raw_data=None)
            )
            session_row.source_profile = _redact_source_profile(
                session_row.source_profile
            )
            return True

    async def delete_session(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
    ) -> bool:
        async with session_scope() as db:
            result = await db.execute(
                delete(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            return bool(result.rowcount)

    async def mark_failed(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        operation: str,
        error: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise KeyError(session_id)
            if row.version != version or CsvImportStatus(
                row.status
            ) not in _in_progress_statuses_for_operation(operation):
                return self._to_domain(row)
            row.status = CsvImportStatus.FAILED.value
            row.task_id = None
            row.mapping = {**dict(row.mapping or {}), "failed_operation": operation}
            if operation == "commit":
                row_models = (
                    (
                        await db.execute(
                            select(CsvImportRowModel)
                            .where(CsvImportRowModel.session_id == session_id)
                            .with_for_update()
                        )
                    )
                    .scalars()
                    .all()
                )
                _set_session_to_review_count(row, row_models)
            row.status = CsvImportStatus.FAILED.value
            row.progress_stage = CsvImportStatus.FAILED.value
            row.last_error = error
            row.allowed_actions = ["retry", "delete_raw_data"]
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def recover_failed_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            mapping = dict(session_row.mapping or {})
            row_models = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(CsvImportRowModel.session_id == session_id)
                        .order_by(CsvImportRowModel.row_number)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            marker = mapping.get("failed_operation")
            has_commit_evidence = session_row.commit_idempotency_key is not None or any(
                row.transaction_id is not None for row in row_models
            )
            if session_row.status != CsvImportStatus.FAILED.value or (
                marker != "commit" and not (marker is None and has_commit_evidence)
            ):
                raise CsvImportStateError("CSV import does not have a failed commit")
            domain_rows: list[CsvImportRow] = []
            matches = tuple(session_row.account_matches or [])
            for row_model in row_models:
                presented = _present_row(
                    _row_to_domain(row_model),
                    account_matches=matches,
                    mapping=session_row.mapping or {},
                )
                row_model.normalized_data = dict(presented.normalized_data)
                row_model.issues = list(presented.issues)
                row_model.review_complete = row_readiness_complete(
                    presented,
                    account_matches=matches,
                )
                row_model.review_transaction_type = _row_transaction_type(presented)
                domain_rows.append(presented)
            mapping.pop("failed_operation", None)
            recovered = _recover_failed_commit_state(
                replace(
                    self._to_domain(session_row),
                    mapping=mapping,
                    task_id=None,
                    last_error=None,
                ),
                domain_rows,
            )
            session_row.status = recovered.status.value
            session_row.version = recovered.version
            session_row.task_id = None
            session_row.counts = dict(recovered.counts)
            session_row.mapping = dict(recovered.mapping)
            session_row.progress_stage = recovered.progress.stage
            session_row.progress_completed = recovered.progress.completed
            session_row.progress_total = recovered.progress.total
            session_row.allowed_actions = list(recovered.allowed_actions)
            session_row.last_error = None
            session_row.commit_idempotency_key = None
            session_row.updated_at = recovered.updated_at
            if recovered.status is CsvImportStatus.COMMITTED:
                session_row.committed_at = recovered.updated_at
                await _learn_approved_mapping(db=db, session_row=session_row)
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def fail_stale_in_progress(self, *, stale_before: datetime) -> int:
        async with session_scope() as db:
            rows = list(
                (
                    await db.execute(
                        select(CsvImportSessionModel)
                        .where(
                            CsvImportSessionModel.status.in_(
                                status.value for status in _IN_PROGRESS_STATUSES
                            ),
                            CsvImportSessionModel.updated_at <= stale_before,
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            for row in rows:
                operation = (
                    "commit"
                    if row.status == CsvImportStatus.COMMITTING.value
                    else "analysis"
                )
                row.status = CsvImportStatus.FAILED.value
                row.version += 1
                row.task_id = None
                row.mapping = {
                    **dict(row.mapping or {}),
                    "failed_operation": operation,
                }
                if operation == "commit":
                    row_models = (
                        (
                            await db.execute(
                                select(CsvImportRowModel).where(
                                    CsvImportRowModel.session_id == row.id
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    _set_session_to_review_count(row, row_models)
                row.status = CsvImportStatus.FAILED.value
                row.progress_stage = CsvImportStatus.FAILED.value
                row.last_error = _STALE_PROCESSING_ERROR
                row.allowed_actions = ["retry", "delete_raw_data"]
                row.updated_at = datetime.now(timezone.utc)
            resolution_rows = list(
                (
                    await db.execute(
                        select(CsvReviewResolutionRunModel)
                        .where(
                            CsvReviewResolutionRunModel.status.in_(
                                [
                                    CsvReviewResolutionRunStatus.QUEUED.value,
                                    CsvReviewResolutionRunStatus.WORKING.value,
                                ]
                            ),
                            CsvReviewResolutionRunModel.updated_at <= stale_before,
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            resolution_run_ids = [row.id for row in resolution_rows]
            if resolution_run_ids:
                await db.execute(
                    update(CsvReviewResolutionRowModel)
                    .where(CsvReviewResolutionRowModel.run_id.in_(resolution_run_ids))
                    .values(status="failed")
                )
                await db.execute(
                    update(CsvImportRowModel)
                    .where(
                        CsvImportRowModel.ai_resolution_run_id.in_(resolution_run_ids)
                    )
                    .values(ai_resolution_status="failed")
                )
                for resolution_row in resolution_rows:
                    resolution_row.status = CsvReviewResolutionRunStatus.FAILED.value
                    resolution_row.error = _STALE_RESOLUTION_ERROR
                    resolution_row.updated_at = datetime.now(timezone.utc)
            return len(rows) + len(resolution_rows)

    async def purge_expired_raw_data(self, *, now: datetime) -> int:
        async with session_scope() as db:
            expired_sessions = list(
                (
                    await db.execute(
                        select(CsvImportSessionModel).where(
                            CsvImportSessionModel.raw_expires_at <= now
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not expired_sessions:
                return 0
            expired_ids = [row.id for row in expired_sessions]
            for session_row in expired_sessions:
                session_row.source_profile = _redact_source_profile(
                    session_row.source_profile
                )
            result = await db.execute(
                delete(CsvImportBlobModel).where(
                    CsvImportBlobModel.session_id.in_(expired_ids)
                )
            )
            await db.execute(
                update(CsvImportRowModel)
                .where(CsvImportRowModel.session_id.in_(expired_ids))
                .values(raw_data=None)
            )
            return int(result.rowcount or 0)

    async def apply_row_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        decisions: dict[UUID, str],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(decisions),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if len(rows) != len(decisions):
                raise CsvImportNotFoundError("CSV import row not found")
            _ensure_rows_are_unposted(_row_to_domain(row) for row in rows)
            for row in rows:
                row.decision = decisions[row.id]
            await db.flush()
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_description(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        description: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            _ensure_rows_are_unposted((_row_to_domain(row),))
            row.normalized_data = {
                **row.normalized_data,
                "description": description,
            }
            _reconcile_row_model(
                row, account_matches=tuple(session_row.account_matches or [])
            )
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_currency(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        currency: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            _ensure_rows_are_unposted((_row_to_domain(row),))
            # Confirming a session-level currency guess resolves every row
            # that inherited the same unconfirmed default, not just this row.
            propagate = _needs_currency_confirmation(tuple(row.issues or []))
            account_matches = tuple(session_row.account_matches or [])
            row.normalized_data = {
                **row.normalized_data,
                "currency": currency,
                "currency_confirmed": True,
                "_currency_provenance": CURRENCY_PROVENANCE_USER,
            }
            _reconcile_row_model(row, account_matches=account_matches)
            if propagate:
                siblings = (
                    await db.scalars(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id != row_id,
                        )
                        .with_for_update()
                    )
                ).all()
                for sibling in siblings:
                    if sibling.transaction_id is not None:
                        continue
                    issues = tuple(sibling.issues or [])
                    if not _needs_currency_confirmation(issues):
                        continue
                    sibling.normalized_data = {
                        **sibling.normalized_data,
                        "currency": currency,
                        "currency_confirmed": True,
                        "_currency_provenance": CURRENCY_PROVENANCE_USER,
                    }
                    _reconcile_row_model(sibling, account_matches=account_matches)
                mapping = dict(session_row.mapping or {})
                mapping["default_currency"] = currency
                mapping.pop("currency_requires_confirmation", None)
                session_row.mapping = mapping
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_settlement(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        settled_amount: float,
        settled_currency: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            _ensure_rows_are_unposted((_row_to_domain(row),))
            row.normalized_data = {
                **row.normalized_data,
                "settled_amount": settled_amount,
                "settled_currency": settled_currency,
                "settlement_confirmed": True,
                "_settlement_source": "user",
            }
            _reconcile_row_model(
                row, account_matches=tuple(session_row.account_matches or [])
            )
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_row_transaction_type(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_id: UUID,
        transaction_type: str,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            row = await db.scalar(
                select(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.id == row_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError("CSV import row not found")
            _ensure_rows_are_unposted((_row_to_domain(row),))
            row.normalized_data = _normalized_data_with_transaction_type(
                row.normalized_data, transaction_type
            )
            _reconcile_row_model(
                row, account_matches=tuple(session_row.account_matches or [])
            )
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def apply_duplicate_decisions(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        decision: str,
        match_transaction_id: str | None = None,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(row_ids),
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if len(rows) != len(row_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            _ensure_rows_are_unposted(_row_to_domain(row) for row in rows)
            for row in rows:
                duplicate = _duplicate_with_decision(
                    row.duplicate,
                    decision,
                    match_transaction_id=match_transaction_id,
                )
                if duplicate is None:
                    continue
                row.duplicate = duplicate
                if duplicate.get("decision") == "confirmed_duplicate":
                    row.decision = "exclude"
                elif duplicate.get("decision") == "not_duplicate":
                    row.decision = "include"
            await db.flush()
            decision_counts = dict(
                (
                    await db.execute(
                        select(
                            CsvImportRowModel.decision,
                            func.count(CsvImportRowModel.id),
                        )
                        .where(CsvImportRowModel.session_id == session_id)
                        .group_by(CsvImportRowModel.decision)
                    )
                ).all()
            )
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            session_row.counts = {
                **dict(session_row.counts),
                "included": int(decision_counts.get("include", 0)),
                "excluded": int(decision_counts.get("exclude", 0)),
            }
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def assign_rows(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        row_ids: set[UUID],
        field: str,
        entity: dict[str, Any],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                raise CsvImportVersionConflictError(session_row.version)
            if session_row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                            CsvImportRowModel.id.in_(row_ids),
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if len(rows) != len(row_ids):
                raise CsvImportNotFoundError("CSV import row not found")
            domain_rows = [_row_to_domain(row) for row in rows]
            _ensure_rows_are_unposted(domain_rows)
            _validate_row_assignment(domain_rows, field=field, entity=entity)
            account_matches = tuple(session_row.account_matches or [])
            for row in rows:
                row.normalized_data = {
                    **row.normalized_data,
                    field: dict(entity),
                }
                if field == "account":
                    assigned = _apply_confirmed_account_currency(
                        _row_to_domain(row),
                        account_matches=account_matches,
                        mapping=session_row.mapping or {},
                    )
                    row.normalized_data = dict(assigned.normalized_data)
                _reconcile_row_model(row, account_matches=account_matches)
            all_rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(session_row, all_rows)
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    @staticmethod
    async def _editable_session_row(
        db: Any,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSessionModel:
        session_row = await db.scalar(
            select(CsvImportSessionModel)
            .where(
                CsvImportSessionModel.id == session_id,
                CsvImportSessionModel.owner_user_id == owner_user_id,
            )
            .with_for_update()
        )
        if session_row is None:
            raise CsvImportNotFoundError(session_id)
        if session_row.version != version:
            raise CsvImportVersionConflictError(session_row.version)
        if CsvImportStatus(session_row.status) in _ANALYSIS_IN_PROGRESS_STATUSES:
            raise CsvImportStateError("CSV import is still being analyzed")
        if session_row.status in {
            CsvImportStatus.COMMITTING.value,
            CsvImportStatus.COMMITTED.value,
        }:
            raise CsvImportStateError("CSV import cannot be edited after approval")
        return session_row

    @staticmethod
    async def _rewrite_session_rows(
        db: Any,
        *,
        session_row: CsvImportSessionModel,
        account_resolutions: dict[str, dict[str, Any]],
        category_resolutions: dict[str, dict[str, Any]],
    ) -> None:
        rows = (
            (
                await db.execute(
                    select(CsvImportRowModel)
                    .where(CsvImportRowModel.session_id == session_row.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        account_matches = tuple(session_row.account_matches or [])
        for row in rows:
            if row.transaction_id is not None:
                continue
            normalized_data = _rewrite_row_entity_references(
                row.normalized_data,
                account_resolutions=account_resolutions,
                category_resolutions=category_resolutions,
            )
            if normalized_data is not None:
                row.normalized_data = normalized_data
            currency_rewritten = _apply_confirmed_account_currency(
                _row_to_domain(row),
                account_matches=account_matches,
                mapping=session_row.mapping or {},
            )
            if dict(currency_rewritten.normalized_data) != dict(
                row.normalized_data or {}
            ):
                row.normalized_data = dict(currency_rewritten.normalized_data)
            _reconcile_row_model(row, account_matches=account_matches)
        _set_session_to_review_count(session_row, rows)

    async def confirm_accounts(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        assignments: list[dict[str, Any]],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            resolutions: dict[str, dict[str, Any]] = {}
            merged_accounts: dict[str, AccountModel] = {}
            for assignment in assignments:
                _validate_confirmed_account_assignment(assignment)
                merge_key = str(assignment.get("merge_key") or "").strip()
                account = merged_accounts.get(merge_key) if merge_key else None
                if account is None:
                    account = await _resolve_confirmed_account(
                        db,
                        ledger_id=session_row.ledger_id,
                        assignment=assignment,
                    )
                    if merge_key:
                        merged_accounts[merge_key] = account
                resolution = {
                    "id": str(account.id),
                    "name": account.name,
                    "currency": account.currency.upper(),
                }
                for key in _resolution_keys(assignment, include_name=True):
                    resolutions[key] = resolution
            session_row.account_matches = _apply_match_resolutions(
                tuple(session_row.account_matches), resolutions
            )
            await self._rewrite_session_rows(
                db,
                session_row=session_row,
                account_resolutions=resolutions,
                category_resolutions={},
            )
            mapping = dict(session_row.mapping)
            default_proposal = mapping.get("default_account_proposal")
            if isinstance(default_proposal, dict):
                resolved = next(
                    (
                        resolutions[key]
                        for key in _resolution_keys(default_proposal, include_name=True)
                        if key in resolutions
                    ),
                    None,
                )
                if resolved is not None:
                    mapping["default_account_id"] = resolved["id"]
                    default_proposal = dict(default_proposal)
                    default_proposal["entity_id"] = resolved["id"]
                    mapping["default_account_proposal"] = default_proposal
                    session_row.mapping = mapping
            session_row.entity_setup = _confirmed_entity_setup(
                session_row.entity_setup,
                accounts_confirmed_at=datetime.now(timezone.utc).isoformat(),
            )
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def confirm_categories(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        source: str,
        strategy_id: str | None,
        tree: list[dict[str, Any]],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            if not (session_row.entity_setup or {}).get("accounts_confirmed_at"):
                raise CsvImportStateError(
                    "Confirm accounts before confirming categories"
                )
            resolutions: dict[str, dict[str, Any]] = {}
            await _walk_confirmed_category_tree(
                db,
                ledger_id=session_row.ledger_id,
                nodes=tree,
                parent_id=None,
                parent_path=(),
                resolutions=resolutions,
            )
            session_row.category_matches = _apply_match_resolutions(
                tuple(session_row.category_matches), resolutions
            )
            await self._rewrite_session_rows(
                db,
                session_row=session_row,
                account_resolutions={},
                category_resolutions=resolutions,
            )
            session_row.entity_setup = _confirmed_entity_setup(
                session_row.entity_setup,
                categories_confirmed_at=datetime.now(timezone.utc).isoformat(),
                category_source=source,
                strategy_id=strategy_id,
            )
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def review_recurring_candidate(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        candidate_id: str,
        classification: str,
        details: dict[str, Any],
        confirmed_fields: list[str] | None = None,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
            try:
                next_mapping = with_recurring_review(
                    session_row.mapping or {},
                    candidate_id=candidate_id,
                    classification=classification,
                    details=details,
                    confirmed_fields=confirmed_fields,
                )
            except ValueError as exc:
                raise CsvImportStateError(str(exc)) from exc
            row_models = (
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            _ensure_rows_are_unposted(_row_to_domain(row) for row in row_models)
            next_status, next_counts, next_mapping, actions = _review_session_state(
                mapping=next_mapping,
                counts=session_row.counts,
                rows=[_row_to_domain(row) for row in row_models],
                account_matches=tuple(session_row.account_matches or []),
            )
            session_row.mapping = next_mapping
            session_row.status = next_status.value
            session_row.counts = next_counts
            session_row.allowed_actions = list(actions)
            session_row.progress_stage = next_status.value
            session_row.version += 1
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)

    async def update_mapping(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        mapping: dict,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            if row.version != version:
                raise CsvImportVersionConflictError(row.version)
            if CsvImportStatus(row.status) in _ANALYSIS_IN_PROGRESS_STATUSES:
                raise CsvImportStateError("CSV import is already being analyzed")
            if row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("CSV import cannot be edited after approval")
            posted_row_id = await db.scalar(
                select(CsvImportRowModel.id)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.transaction_id.is_not(None),
                )
                .limit(1)
            )
            if posted_row_id is not None:
                raise CsvImportStateError(
                    "CSV imports with posted rows cannot change their mapping"
                )
            row.mapping = mapping
            row.entity_setup = _mapping_confirmed_entity_setup(row.entity_setup)
            row.version += 1
            row.status = CsvImportStatus.NEEDS_INPUT.value
            row.progress_stage = CsvImportStatus.NEEDS_INPUT.value
            row.allowed_actions = ["view", "reanalyze", "delete_raw_data"]
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def queue_analysis(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> CsvImportSession:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            if row.version != version:
                raise CsvImportVersionConflictError(row.version)
            if CsvImportStatus(row.status) in _ANALYSIS_IN_PROGRESS_STATUSES:
                raise CsvImportStateError("CSV import is already being analyzed")
            if row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                raise CsvImportStateError("Committed CSV imports cannot be reanalyzed")
            posted_row_id = await db.scalar(
                select(CsvImportRowModel.id)
                .where(
                    CsvImportRowModel.session_id == session_id,
                    CsvImportRowModel.transaction_id.is_not(None),
                )
                .limit(1)
            )
            if posted_row_id is not None:
                raise CsvImportStateError(
                    "CSV imports with posted rows cannot be reanalyzed"
                )
            mapping = dict(row.mapping or {})
            mapping.pop("failed_operation", None)
            row.status = CsvImportStatus.QUEUED.value
            row.version += 1
            row.task_id = None
            row.mapping = mapping
            row.progress_stage = "queued"
            row.progress_completed = 0
            row.progress_total = 4
            row.last_error = None
            row.allowed_actions = ["view", "delete_raw_data"]
            await db.flush()
            await db.refresh(row)
            return self._to_domain(row)

    async def begin_commit(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> CsvImportCommitClaim:
        async with session_scope() as db:
            row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                raise CsvImportNotFoundError(session_id)
            if row.status in {
                CsvImportStatus.COMMITTING.value,
                CsvImportStatus.COMMITTED.value,
            }:
                if row.commit_idempotency_key == idempotency_key:
                    return CsvImportCommitClaim(
                        self._to_domain(row), should_dispatch=False
                    )
                raise CsvImportStateError("CSV import is already being committed")
            if row.version != version:
                raise CsvImportVersionConflictError(row.version)
            row_models = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(CsvImportRowModel.session_id == session_id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            _set_session_to_review_count(row, row_models)
            if row.status != CsvImportStatus.READY.value:
                raise CsvImportStateError("CSV import must be ready before approval")
            pending = int(
                row.counts.get(
                    "pending",
                    max(
                        0,
                        int(row.counts.get("included", 0))
                        - int(row.counts.get("committed", 0)),
                    ),
                )
            )
            if pending <= 0:
                raise CsvImportStateError("CSV import has no included rows")
            row.status = CsvImportStatus.COMMITTING.value
            row.version += 1
            row.task_id = None
            row.progress_stage = "committing"
            row.progress_completed = 0
            row.progress_total = pending
            row.allowed_actions = ["view"]
            row.commit_idempotency_key = idempotency_key
            await db.flush()
            await db.refresh(row)
            return CsvImportCommitClaim(self._to_domain(row), should_dispatch=True)

    async def commit_import(
        self,
        *,
        session_id: UUID,
        owner_user_id: str,
        version: int,
        idempotency_key: str,
        transaction_writer: Any,
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            if session_row.version != version:
                return self._to_domain(session_row)
            if session_row.commit_idempotency_key != idempotency_key:
                raise CsvImportStateError("CSV import approval key does not match")
            if session_row.status == CsvImportStatus.COMMITTED.value:
                return self._to_domain(session_row)
            if session_row.status != CsvImportStatus.COMMITTING.value:
                raise CsvImportStateError("CSV import is not being committed")
            rows = (
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.session_id == session_id,
                        )
                        .order_by(CsvImportRowModel.row_number)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            account_ids = {
                account_id
                for row in rows
                for field in ("account", "counter_account")
                if (
                    account_id := _entity_uuid(
                        (row.normalized_data.get(field) or {}).get("id")
                        if isinstance(row.normalized_data.get(field), dict)
                        else None
                    )
                )
            }
            existing_accounts = tuple(
                ExistingAccount(
                    account_id=str(account.id),
                    name=account.name,
                    currency=account.currency,
                    institution=None,
                    account_type=account.type,
                    card_last4=account.card_last4,
                )
                for account in (
                    (
                        await db.execute(
                            select(AccountModel)
                            .where(
                                AccountModel.ledger_id == session_row.ledger_id,
                                AccountModel.id.in_(account_ids),
                            )
                            .with_for_update()
                        )
                    )
                    .scalars()
                    .all()
                    if account_ids
                    else ()
                )
            )
            account_matches = tuple(session_row.account_matches)
            mapping = dict(session_row.mapping or {})
            prepared_rows = [
                _apply_confirmed_account_currency(
                    _row_to_domain(row),
                    account_matches=account_matches,
                    mapping=mapping,
                )
                for row in rows
            ]
            for row, prepared in zip(rows, prepared_rows, strict=True):
                row.normalized_data = dict(prepared.normalized_data)
            guarded_rows, blocked = _guard_cross_currency_transfers(
                prepared_rows,
                account_matches=account_matches,
                accounts=existing_accounts,
            )
            guarded_rows, precheck_blocked = apply_ledger_precheck(guarded_rows)
            blocked += precheck_blocked
            for row, guarded in zip(rows, guarded_rows, strict=True):
                row.decision = guarded.decision
                row.issues = list(guarded.issues)
                row.review_complete = row_readiness_complete(
                    guarded,
                    account_matches=account_matches,
                )
                row.review_transaction_type = _row_transaction_type(guarded)
            if blocked:
                counts = _with_to_review_count(
                    dict(session_row.counts),
                    guarded_rows,
                    account_matches=tuple(session_row.account_matches),
                    mapping=dict(session_row.mapping or {}),
                )
                counts["included"] = sum(
                    row.decision == "include" for row in guarded_rows
                )
                counts["issues"] = sum(
                    _row_has_non_duplicate_issue(row) for row in guarded_rows
                )
                session_row.counts = counts
                session_row.mapping = _mapping_with_row_review_question(
                    session_row.mapping
                )
                session_row.status = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_stage = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_completed = 4
                session_row.progress_total = 4
                session_row.task_id = None
                session_row.last_error = None
                session_row.allowed_actions = list(
                    _analysis_actions(
                        status=CsvImportStatus.NEEDS_INPUT,
                        included=int(counts["pending"]),
                    )
                )
                session_row.commit_idempotency_key = None
                await db.flush()
                await db.refresh(session_row)
                return self._to_domain(session_row)
            await _materialize_entity_proposals(
                db=db,
                session_row=session_row,
                rows=rows,
            )
            already_committed = sum(
                1
                for row in rows
                if row.decision == "include" and row.transaction_id is not None
            )
            pending_count = sum(
                1
                for row in rows
                if row.decision == "include" and row.transaction_id is None
            )
            progress_total = max(1, pending_count)
            session_row.progress_stage = "committing"
            session_row.progress_completed = 0
            session_row.progress_total = progress_total
            for row in rows:
                if row.decision == "include":
                    continue
                duplicate_status = (
                    str(row.duplicate.get("status"))
                    if isinstance(row.duplicate, dict)
                    else None
                )
                await db.execute(
                    _csv_import_audit_upsert_statement(
                        session_id=session_id,
                        row_number=row.row_number,
                        fingerprint=row.fingerprint or "",
                        outcome=(
                            "duplicate_skipped"
                            if duplicate_status in {"exact", "possible"}
                            else "excluded"
                        ),
                        mapping_version=session_row.version,
                        target_refs={
                            "account_id": (
                                row.normalized_data.get("account") or {}
                            ).get("id"),
                            "category_id": (
                                row.normalized_data.get("category") or {}
                            ).get("id"),
                            "duplicate_status": duplicate_status,
                        },
                        transaction_id=None,
                    )
                )
            # Publish baseline so pollers can show 0/N (or resume offset)
            # immediately; a later per-row rollback must not lose these audits.
            await db.commit()
            committed = already_committed
            attempt_completed = 0
            failed = 0
            for row in rows:
                if row.decision != "include" or row.transaction_id is not None:
                    continue
                try:
                    # SAVEPOINT isolation: a rejected row must discard only its
                    # staged journal writes. A full session.rollback() expires
                    # every ORM instance and the next sync attribute touch
                    # raises MissingGreenlet (sqlalchemy xd2s), which used to
                    # escalate a single ledger rejection into Import paused.
                    async with db.begin_nested():
                        result = await transaction_writer.create_transaction(
                            _transaction_payload(session_id, _row_to_domain(row)),
                            session=db,
                            ledger_id=session_row.ledger_id,
                        )
                        if not result.get("success") or not isinstance(
                            result.get("transaction"), dict
                        ):
                            raise ValueError(
                                str(result.get("message") or "Ledger rejected this row")
                            )
                        transaction_id = UUID(str(result["transaction"]["id"]))
                        row.transaction_id = transaction_id
                        await db.execute(
                            _csv_import_audit_upsert_statement(
                                session_id=session_id,
                                row_number=row.row_number,
                                fingerprint=row.fingerprint or "",
                                outcome="committed",
                                mapping_version=session_row.version,
                                target_refs={
                                    "account_id": (
                                        row.normalized_data.get("account") or {}
                                    ).get("id"),
                                    "category_id": (
                                        row.normalized_data.get("category") or {}
                                    ).get("id"),
                                    "source_external_id": row.normalized_data.get(
                                        "external_id"
                                    ),
                                },
                                transaction_id=transaction_id,
                            )
                        )
                        committed += 1
                        attempt_completed += 1
                        session_row.progress_completed = attempt_completed
                        session_row.progress_total = progress_total
                except Exception as exc:
                    # Nested savepoint already rolled back; instances stay live.
                    logger.warning(
                        "csv_import_row_commit_failed",
                        session_id=str(session_id),
                        row_number=row.row_number,
                        error=str(exc),
                    )
                    # Keep the row included: the ledger_rejected issue alone
                    # returns it to "to review" and blocks the next approve.
                    row.issues = [
                        *_without_ledger_rejected(list(row.issues or [])),
                        ledger_rejected_issue(str(exc)),
                    ]
                    failed += 1
                    session_row.progress_completed = attempt_completed
                    session_row.progress_total = progress_total
                    await db.commit()
                    continue
                # Commit each posted row so GET /imports can observe real progress.
                await db.commit()
            counts = _with_to_review_count(
                dict(session_row.counts),
                [_row_to_domain(row) for row in rows],
                account_matches=tuple(session_row.account_matches),
                mapping=dict(session_row.mapping or {}),
            )
            if failed:
                counts["included"] = sum(row.decision == "include" for row in rows)
                counts["issues"] = sum(
                    _row_has_non_duplicate_issue(_row_to_domain(row)) for row in rows
                )
                session_row.counts = counts
                _set_session_to_review_count(session_row, rows)
                session_row.mapping = _mapping_with_row_review_question(
                    session_row.mapping
                )
                session_row.status = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_stage = CsvImportStatus.NEEDS_INPUT.value
                session_row.progress_completed = 4
                session_row.progress_total = 4
                session_row.task_id = None
                session_row.last_error = None
                session_row.allowed_actions = list(
                    _analysis_actions(
                        status=CsvImportStatus.NEEDS_INPUT,
                        included=int(session_row.counts["pending"]),
                    )
                )
                session_row.commit_idempotency_key = None
                await db.flush()
                await db.refresh(session_row)
                return self._to_domain(session_row)
            session_row.counts = counts
            session_row.status = CsvImportStatus.COMMITTED.value
            session_row.committed_at = func.now()
            session_row.progress_stage = "committed"
            session_row.progress_completed = pending_count
            session_row.progress_total = progress_total
            session_row.allowed_actions = ["view", "delete_raw_data"]
            await _learn_approved_mapping(db=db, session_row=session_row)
            await db.flush()
            await db.refresh(session_row)
            return self._to_domain(session_row)


async def _resolve_confirmed_account(
    db: Any,
    *,
    ledger_id: UUID,
    assignment: Mapping[str, Any],
) -> AccountModel:
    """Link an existing account or create the confirmed one immediately."""

    entity_id = _entity_uuid(assignment.get("entity_id"))
    if entity_id is not None:
        account = await db.scalar(
            select(AccountModel).where(
                AccountModel.ledger_id == ledger_id,
                AccountModel.id == entity_id,
            )
        )
        if account is None:
            raise CsvImportStateError("Linked account no longer exists")
        return account
    name = str(assignment.get("name") or assignment.get("source_value") or "").strip()
    currency = _required_assignment_currency(assignment)
    account_type = str(assignment.get("account_type") or "asset")
    existing = await db.scalar(
        select(AccountModel).where(
            AccountModel.ledger_id == ledger_id,
            AccountModel.is_system.is_(False),
            func.lower(func.btrim(AccountModel.name)) == name.casefold(),
            func.upper(AccountModel.currency) == currency,
        )
    )
    if existing is not None:
        return existing
    account = AccountModel(
        ledger_id=ledger_id,
        name=name,
        type=account_type,
        currency=currency,
        opening_balance=0,
        include_in_net_worth=True,
        card_network=str(assignment.get("card_network") or "generic"),
        card_last4=(
            str(assignment["card_last4"]) if assignment.get("card_last4") else None
        ),
    )
    db.add(account)
    await db.flush()
    if account_type == "credit_card":
        db.add(
            CreditCardProfileModel(
                account_id=account.id,
                statement_day=assignment.get("statement_day"),
                payment_due_day=assignment.get("payment_due_day"),
            )
        )
        await db.flush()
    return account


async def _walk_confirmed_category_tree(
    db: Any,
    *,
    ledger_id: UUID,
    nodes: list[dict[str, Any]],
    parent_id: UUID | None,
    parent_path: tuple[str, ...],
    resolutions: dict[str, dict[str, Any]],
) -> None:
    """Find-or-create the confirmed category tree and collect resolutions."""

    for node in nodes:
        name = str(node.get("name") or "").strip()
        if not name:
            raise CsvImportStateError("Confirmed category name is empty")
        category_type = str(node.get("category_type") or "expense")
        entity_id = _entity_uuid(node.get("entity_id"))
        if entity_id is not None:
            category = await db.scalar(
                select(CategoryModel).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.id == entity_id,
                )
            )
            if category is None:
                raise CsvImportStateError("Linked category no longer exists")
        else:
            parent_filter = (
                CategoryModel.parent_id.is_(None)
                if parent_id is None
                else CategoryModel.parent_id == parent_id
            )
            category = await db.scalar(
                select(CategoryModel).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.type == category_type,
                    parent_filter,
                    func.lower(func.btrim(CategoryModel.name)) == name.casefold(),
                )
            )
            if category is None:
                category = CategoryModel(
                    ledger_id=ledger_id,
                    parent_id=parent_id,
                    name=name,
                    type=category_type,
                    is_budgetable=category_type == "expense",
                )
                db.add(category)
                await db.flush()
        path = (*parent_path, category.name)
        resolution = {
            "id": str(category.id),
            "name": category.name,
            "path": list(path),
            "type": str(category.type),
        }
        for source_value in node.get("source_values") or []:
            text = str(source_value).strip().casefold()
            if text:
                resolutions[f"sv:{text}"] = resolution
        await _walk_confirmed_category_tree(
            db,
            ledger_id=ledger_id,
            nodes=list(node.get("children") or []),
            parent_id=category.id,
            parent_path=path,
            resolutions=resolutions,
        )


async def _materialize_entity_proposals(
    *,
    db: Any,
    session_row: CsvImportSessionModel,
    rows: list[CsvImportRowModel],
) -> None:
    """Create approved account/category proposals in the commit transaction."""

    included_rows = [row for row in rows if row.decision == "include"]
    account_keys = {
        str(account["proposal_key"])
        for row in included_rows
        for account in (
            row.normalized_data.get("account"),
            row.normalized_data.get("counter_account"),
        )
        if isinstance(account, dict) and account.get("proposal_key")
    }
    category_keys = {
        str(category["proposal_key"])
        for row in included_rows
        if isinstance((category := row.normalized_data.get("category")), dict)
        and category.get("proposal_key")
    }

    account_ids: dict[str, UUID] = {}
    account_currencies: dict[str, str] = {}
    account_matches: list[dict] = []
    reconciliation_accounts: list[dict[str, str]] = []
    for raw_match in session_row.account_matches:
        match = dict(raw_match)
        proposal_key = str(match.get("proposal_key") or "")
        if match.get("resolution") == "create" and proposal_key in account_keys:
            name = str(
                match.get("entity_name") or match.get("source_value") or ""
            ).strip()
            if not name:
                raise ValueError("Proposed CSV account name is empty")
            currency = _required_assignment_currency(match)
            existing = await db.scalar(
                select(AccountModel).where(
                    AccountModel.ledger_id == session_row.ledger_id,
                    AccountModel.is_system.is_(False),
                    func.lower(func.btrim(AccountModel.name)) == name.casefold(),
                    func.upper(AccountModel.currency) == currency,
                )
            )
            if existing is None:
                existing = AccountModel(
                    ledger_id=session_row.ledger_id,
                    name=name,
                    type=str(match.get("account_type") or "asset"),
                    currency=currency,
                    opening_balance=0,
                    include_in_net_worth=True,
                    card_last4=(
                        str(match["card_last4"]) if match.get("card_last4") else None
                    ),
                )
                db.add(existing)
                await db.flush()
                reconciliation_accounts.append(
                    {"account_id": str(existing.id), "name": existing.name}
                )
            account_ids[proposal_key] = existing.id
            account_currencies[proposal_key] = existing.currency.upper()
            match["entity_id"] = str(existing.id)
            match["currency"] = existing.currency.upper()
        account_matches.append(match)

    category_ids: dict[str, UUID] = {}
    category_matches: list[dict] = []
    for raw_match in session_row.category_matches:
        match = dict(raw_match)
        proposal_key = str(match.get("proposal_key") or "")
        if match.get("resolution") == "create" and proposal_key in category_keys:
            path = [
                str(value).strip()
                for value in match.get("path", [])
                if str(value).strip()
            ]
            if not path:
                raise ValueError("Proposed CSV category path is empty")
            category_type = str(match.get("category_type") or "expense")
            parent_id: UUID | None = None
            leaf: CategoryModel | None = None
            for name in path:
                parent_filter = (
                    CategoryModel.parent_id.is_(None)
                    if parent_id is None
                    else CategoryModel.parent_id == parent_id
                )
                leaf = await db.scalar(
                    select(CategoryModel).where(
                        CategoryModel.ledger_id == session_row.ledger_id,
                        CategoryModel.type == category_type,
                        parent_filter,
                        func.lower(func.btrim(CategoryModel.name)) == name.casefold(),
                    )
                )
                if leaf is None:
                    leaf = CategoryModel(
                        ledger_id=session_row.ledger_id,
                        parent_id=parent_id,
                        name=name,
                        type=category_type,
                        is_budgetable=category_type == "expense",
                    )
                    db.add(leaf)
                    await db.flush()
                parent_id = leaf.id
            assert leaf is not None
            category_ids[proposal_key] = leaf.id
            match["entity_id"] = str(leaf.id)
        category_matches.append(match)

    account_resolutions = {
        f"pk:{proposal_key}": {
            "id": str(account_id),
            "currency": account_currencies[proposal_key],
        }
        for proposal_key, account_id in account_ids.items()
    }
    category_resolutions = {
        f"pk:{proposal_key}": {"id": str(category_id)}
        for proposal_key, category_id in category_ids.items()
    }
    for row in included_rows:
        normalized_data = _rewrite_row_entity_references(
            row.normalized_data,
            account_resolutions=account_resolutions,
            category_resolutions=category_resolutions,
        ) or dict(row.normalized_data)
        account = normalized_data.get("account") or {}
        if not account.get("id"):
            raise ValueError(f"CSV row {row.row_number} has no approved account")

        if normalized_data.get("transaction_type") == "transfer":
            counter_account = normalized_data.get("counter_account") or {}
            if not counter_account.get("id"):
                raise ValueError(
                    f"CSV transfer row {row.row_number} has no approved "
                    "destination account"
                )
            if str(account.get("id")) == str(counter_account.get("id")):
                raise ValueError(
                    f"CSV transfer row {row.row_number} uses the same account twice"
                )
        row.normalized_data = normalized_data

    mapping = dict(session_row.mapping)
    default_proposal = mapping.get("default_account_proposal")
    if isinstance(default_proposal, dict):
        account_id = account_ids.get(str(default_proposal.get("proposal_key") or ""))
        if account_id is not None:
            mapping["default_account_id"] = str(account_id)
            default_proposal = dict(default_proposal)
            default_proposal["entity_id"] = str(account_id)
            mapping["default_account_proposal"] = default_proposal
    session_row.mapping = mapping
    if reconciliation_accounts:
        mapping["reconciliation_accounts"] = reconciliation_accounts
        session_row.mapping = mapping
    session_row.account_matches = account_matches
    session_row.category_matches = category_matches
    await db.flush()


async def _learn_approved_mapping(
    *,
    db: Any,
    session_row: CsvImportSessionModel,
) -> None:
    if not session_row.schema_fingerprint:
        return
    profile = await db.scalar(
        select(CsvImportProfileModel).where(
            CsvImportProfileModel.owner_user_id == session_row.owner_user_id,
            CsvImportProfileModel.ledger_id == session_row.ledger_id,
            CsvImportProfileModel.schema_fingerprint == session_row.schema_fingerprint,
        )
    )
    account_aliases = {
        str(match.get("source_value")): str(match.get("entity_id"))
        for match in session_row.account_matches
        if match.get("source_value") and match.get("entity_id")
    }
    category_aliases = {
        str(match.get("source_value")): {
            "category_id": str(match.get("entity_id")),
            "path": list(match.get("path") or []),
        }
        for match in session_row.category_matches
        if match.get("source_value") and match.get("entity_id")
    }
    source_metadata = {
        "last_filename": session_row.filename,
        "last_import_session_id": str(session_row.id),
    }
    learned_mapping = _learnable_mapping(session_row.mapping)
    if profile is None:
        profile = CsvImportProfileModel(
            owner_user_id=session_row.owner_user_id,
            ledger_id=session_row.ledger_id,
            schema_fingerprint=session_row.schema_fingerprint,
            mapping=learned_mapping,
            account_aliases=account_aliases,
            category_aliases=category_aliases,
            merchant_aliases={},
            source_metadata=source_metadata,
        )
        db.add(profile)
    else:
        profile.mapping = learned_mapping
        profile.account_aliases = account_aliases
        profile.category_aliases = category_aliases
        profile.source_metadata = source_metadata


def _serialize_profile(profile: CsvProfile) -> dict:
    return {
        "filename": profile.filename,
        "encoding": profile.encoding,
        "delimiter": profile.delimiter,
        "header_row_index": profile.header_row_index,
        "headers": list(profile.headers),
        "row_count": profile.row_count,
        "sampled_rows": [list(row.values) for row in profile.sampled_rows],
        "columns": [
            {
                "index": column.index,
                "header": column.header,
                "inferred_kind": column.inferred_kind.value,
                "non_empty_count": column.non_empty_count,
                "empty_count": column.empty_count,
                "distinct_count": column.distinct_count,
                "sample_values": list(column.sample_values),
                "minimum": column.minimum,
                "maximum": column.maximum,
            }
            for column in profile.columns
        ],
    }


def _learnable_mapping(mapping: dict) -> dict:
    """Retain only reusable mapping rules, never session review artifacts."""

    learned: dict = {}
    for key in (
        "date",
        "description",
        "amount",
        "currency",
        "account",
        "category",
        "external_id",
        "balance",
        "currency_aliases",
    ):
        value = mapping.get(key)
        if isinstance(value, dict):
            learned[key] = dict(value)
    for key in (
        "date_format",
        "decimal_separator",
        "default_currency",
        "default_account_id",
        "default_category_id",
    ):
        value = mapping.get(key)
        if value is not None:
            learned[key] = value
    return learned


def _redact_source_profile(source_profile: dict | None) -> dict:
    """Remove raw cell values while retaining structural parsing metadata."""

    redacted = dict(source_profile or {})
    redacted.pop("sampled_rows", None)
    columns = []
    for value in redacted.get("columns", []):
        if not isinstance(value, dict):
            continue
        column = dict(value)
        for key in ("sample_values", "minimum", "maximum"):
            column.pop(key, None)
        columns.append(column)
    redacted["columns"] = columns
    return redacted


def _row_to_domain(row: CsvImportRowModel) -> CsvImportRow:
    return CsvImportRow(
        id=row.id,
        row_number=row.row_number,
        raw_data=dict(row.raw_data or {}),
        normalized_data=dict(row.normalized_data or {}),
        confidence=float(row.confidence) if row.confidence is not None else None,
        # Legacy sessions persisted a third "pending" decision (a review
        # state, since removed): normalize to include — open issues alone
        # keep such rows in "to review".
        decision="include" if row.decision == "pending" else row.decision,
        issues=tuple(row.issues or []),
        duplicate=dict(row.duplicate) if row.duplicate is not None else None,
        relationship=(dict(row.relationship) if row.relationship is not None else None),
        fingerprint=row.fingerprint,
        transaction_id=row.transaction_id,
    )


def _present_row(
    row: CsvImportRow,
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
    mapping: Mapping[str, Any] | None = None,
) -> CsvImportRow:
    """Hydrate a row for API/Review: collapse stale overlapping gate issues.

    ``edited=False`` — reads must keep commit-rejection (``ledger_rejected``)
    issues; only a real mutation invalidates that snapshot.
    """

    account_matches = tuple(account_matches)
    row = _apply_confirmed_account_currency(
        row,
        account_matches=account_matches,
        mapping=mapping,
    )
    return reconcile_row_issues(row, account_matches=account_matches, edited=False)


def _confidence_matches(value: float | None, band: str) -> bool:
    if band == "high":
        return value is not None and value >= _HIGH_CONFIDENCE_THRESHOLD
    if band == "medium":
        return (
            value is not None
            and _MEDIUM_CONFIDENCE_THRESHOLD <= value < _HIGH_CONFIDENCE_THRESHOLD
        )
    return value is None or value < _MEDIUM_CONFIDENCE_THRESHOLD


def _with_to_review_count(
    counts: Mapping[str, Any] | dict[str, Any],
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
    mapping: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    next_counts = {str(key): value for key, value in dict(counts).items()}
    next_counts["included"] = sum(row.decision == "include" for row in rows)
    next_counts["excluded"] = sum(row.decision == "exclude" for row in rows)
    next_counts["pending"] = sum(
        row.decision == "include" and row.transaction_id is None for row in rows
    )
    next_counts["committed"] = sum(row.transaction_id is not None for row in rows)
    next_counts["duplicates"] = sum(row.duplicate is not None for row in rows)
    next_counts["issues"] = sum(_row_has_non_duplicate_issue(row) for row in rows)
    unposted_rows = [row for row in rows if row.transaction_id is None]
    review_rows = {
        row.id: row
        for row in unposted_rows
        if row_needs_status_review(row, account_matches=account_matches)
    }
    if mapping is not None:
        recurring_reviews = _group_recurring_rows(
            (row for row in unposted_rows if row.decision != "exclude"),
            mapping=mapping,
            review_status="pending",
        )
        review_rows.update({row.id: row for row in recurring_reviews})
    next_counts["to_review"] = len(review_rows)
    return next_counts


def _review_session_state(
    *,
    mapping: Mapping[str, Any] | dict[str, Any],
    counts: Mapping[str, Any] | dict[str, Any],
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> tuple[CsvImportStatus, dict[str, Any], dict[str, Any], tuple[str, ...]]:
    """Recompute status / counts / mapping questions / allowed_actions.

    Call after every row edit — not only decision patches — so clearing the
    last Status blocker (or Include decision) can flip the session to ready
    and expose ``approve``.
    """
    next_counts = _with_to_review_count(
        counts,
        rows,
        account_matches=account_matches,
        mapping=mapping,
    )
    next_mapping = dict(mapping)
    if (
        int(next_counts.get("committed", 0)) > 0
        and int(next_counts.get("pending", 0)) == 0
    ):
        return (
            CsvImportStatus.COMMITTED,
            next_counts,
            next_mapping,
            ("view", "delete_raw_data"),
        )
    ready = _rows_are_commit_ready(list(rows), account_matches=account_matches)
    if ready:
        next_mapping["questions"] = [
            question
            for question in next_mapping.get("questions", [])
            if not isinstance(question, dict) or question.get("field") != "rows"
        ]
    ready = (
        ready
        and not next_mapping.get("questions")
        and pending_recurring_review_count(next_mapping) == 0
    )
    next_status = CsvImportStatus.READY if ready else CsvImportStatus.NEEDS_INPUT
    actions = _analysis_actions(
        status=next_status,
        included=int(next_counts.get("pending", 0)),
    )
    if int(next_counts.get("committed", 0)) > 0:
        actions = tuple(
            action for action in actions if action not in {"edit_mapping", "reanalyze"}
        )
    return next_status, next_counts, next_mapping, actions


def _apply_review_session_state(
    current: CsvImportSession,
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
) -> CsvImportSession:
    next_status, next_counts, next_mapping, actions = _review_session_state(
        mapping=current.mapping,
        counts=current.counts,
        rows=rows,
        account_matches=current.account_matches,
    )
    next_progress = replace(current.progress, stage=next_status.value)
    if next_status is CsvImportStatus.COMMITTED:
        attempt_total = current.progress.total if current.progress.total > 0 else 1
        next_progress = replace(
            next_progress,
            completed=attempt_total,
            total=attempt_total,
        )
    return replace(
        current,
        status=next_status,
        version=current.version + 1,
        counts=next_counts,
        mapping=next_mapping,
        progress=next_progress,
        allowed_actions=actions,
        updated_at=datetime.now(tz=current.updated_at.tzinfo),
    )


def _heal_editable_review_snapshot(
    current: CsvImportSession,
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
) -> CsvImportSession:
    """Derive review state without turning a read-time repair into an edit."""

    if current.status not in {CsvImportStatus.NEEDS_INPUT, CsvImportStatus.READY}:
        return current
    healed = _apply_review_session_state(current, rows)
    return replace(
        healed,
        version=current.version,
        updated_at=current.updated_at,
    )


def _recover_failed_commit_state(
    current: CsvImportSession,
    rows: list[CsvImportRow] | tuple[CsvImportRow, ...],
) -> CsvImportSession:
    """Recover from staged rows, which are authoritative after any posting."""

    recovered = _apply_review_session_state(current, rows)
    committed = int(recovered.counts.get("committed", 0))
    pending = int(recovered.counts.get("pending", 0))
    if committed > 0 and pending == 0:
        attempt_total = (
            current.progress.total if current.progress.total > 0 else committed
        )
        return replace(
            recovered,
            status=CsvImportStatus.COMMITTED,
            progress=replace(
                recovered.progress,
                stage=CsvImportStatus.COMMITTED.value,
                completed=attempt_total,
                total=attempt_total,
            ),
            allowed_actions=("view", "delete_raw_data"),
        )
    return replace(
        recovered,
        progress=replace(
            recovered.progress,
            stage=recovered.status.value,
            completed=4,
            total=4,
        ),
    )


def _set_session_to_review_count(
    session_row: CsvImportSessionModel,
    row_models: list[CsvImportRowModel] | tuple[CsvImportRowModel, ...],
) -> None:
    """Refresh counts **and** ready/approve state after Postgres row edits."""
    domain_rows = [_row_to_domain(row) for row in row_models]
    account_matches = tuple(session_row.account_matches or [])
    for row_model, domain_row in zip(row_models, domain_rows, strict=True):
        row_model.review_complete = row_readiness_complete(
            domain_row,
            account_matches=account_matches,
        )
        row_model.review_transaction_type = _row_transaction_type(domain_row)
    next_status, next_counts, next_mapping, actions = _review_session_state(
        mapping=session_row.mapping or {},
        counts=session_row.counts or {},
        rows=domain_rows,
        account_matches=account_matches,
    )
    session_row.counts = next_counts
    session_row.mapping = next_mapping
    session_row.status = next_status.value
    session_row.progress_stage = next_status.value
    session_row.allowed_actions = list(actions)
    if next_status is CsvImportStatus.COMMITTED and session_row.committed_at is None:
        session_row.committed_at = func.now()


def _row_has_non_duplicate_issue(row: CsvImportRow) -> bool:
    return any(
        not isinstance(issue, dict) or issue.get("code") != "possible_duplicate"
        for issue in row.issues
    )


def _without_ledger_rejected(
    issues: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    return tuple(
        issue
        for issue in issues
        if not isinstance(issue, dict) or issue.get("code") != "ledger_rejected"
    )


def _mapping_with_row_review_question(mapping: dict) -> dict:
    updated = dict(mapping)
    questions = [
        question
        for question in mapping.get("questions", [])
        if not isinstance(question, dict) or question.get("field") != "rows"
    ]
    questions.append(
        {
            "field": "rows",
            "question": "Resolve the issues on rows that need review before import.",
        }
    )
    updated["questions"] = questions
    return updated


def _entity_uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None


def _guard_cross_currency_transfers(
    rows: list[CsvImportRow],
    *,
    account_matches: tuple[dict, ...],
    accounts: tuple[ExistingAccount, ...] = (),
) -> tuple[list[CsvImportRow], int]:
    """Attach the missing-settlement issue; never touch the decision."""

    guarded: list[CsvImportRow] = []
    blocked = 0
    for row in rows:
        if row.decision != "include" or row.transaction_id is not None:
            guarded.append(row)
            continue
        issue = cross_currency_transfer_issue(
            row.normalized_data,
            accounts=accounts,
            account_matches=account_matches,
        )
        if issue is None:
            guarded.append(row)
            continue
        issue_code = issue["code"]
        issues = (
            *(
                item
                for item in row.issues
                if not isinstance(item, dict) or item.get("code") != issue_code
            ),
            issue,
        )
        guarded.append(replace(row, issues=issues))
        blocked += 1
    return guarded, blocked


def _rows_are_commit_ready(
    rows: list[CsvImportRow],
    *,
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]] = (),
) -> bool:
    """Single import gate: nothing left to review.

    Row readiness (Status checklist) is the strict and only requirement.
    Include/exclude never blocks the pipeline — an included row with open
    issues simply counts as "to review" and holds approve until fixed or
    excluded.
    """

    return (
        count_rows_to_review(
            [row for row in rows if row.transaction_id is None],
            account_matches=account_matches,
        )
        == 0
    )


def _analysis_actions(
    *,
    status: CsvImportStatus,
    included: int,
) -> tuple[str, ...]:
    actions = [
        "view",
        "edit_mapping",
        "edit_decisions",
        "reanalyze",
        "delete_raw_data",
    ]
    if status is CsvImportStatus.READY and included > 0:
        actions.insert(3, "approve")
    return tuple(actions)


def _transaction_payload(session_id: UUID, row: CsvImportRow) -> dict[str, Any]:
    data = row.normalized_data
    account = data.get("account") or {}
    counter_account = data.get("counter_account") or {}
    category = data.get("category") or {}
    source_external_id = str(data.get("external_id") or "").strip()
    payload = {
        "transaction_type": data.get("transaction_type") or "expense",
        "transaction_date": data.get("date"),
        "amount": data.get("amount"),
        "currency": data.get("currency"),
        "description": data.get("description") or "",
        "source_account_id": account.get("id"),
        "destination_account_id": counter_account.get("id"),
        "category_id": category.get("id"),
        "external_ref": source_external_id
        or f"csv_import:{session_id}:{row.row_number}",
        "source_type": "csv_import",
        "source_id": f"{session_id}:{row.row_number}",
    }
    for field in (
        "original_amount",
        "original_currency",
        "settled_amount",
        "settled_currency",
    ):
        if data.get(field) is not None:
            payload[field] = data[field]
    return payload
