"""Persistence interfaces for CSV import sessions."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert

from vestry.imports.contracts import (
    MAX_CSV_REVIEW_RESOLUTION_ROWS,
    CsvImportCommitClaim,
    CsvImportRow,
    CsvImportRowPage,
    CsvImportSession,
    CsvImportStatus,
    CsvReviewResolutionBatchReceipt,
    CsvReviewResolutionBatchUnit,
    CsvReviewResolutionBatchUnitStatus,
    CsvReviewResolutionDispatchClaim,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
    CsvReviewResolutionRun,
    CsvReviewResolutionRunStatus,
    CsvReviewResolutionUpdate,
    csv_review_resolution_selection_hash,
)
from vestry.imports.errors import (
    CsvImportNotFoundError,
    CsvImportStateError,
    CsvImportVersionConflictError,
    CsvReviewResolutionLeaseConflict,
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
    CsvReviewResolutionBatchReceiptModel,
    CsvReviewResolutionItemModel,
    CsvReviewResolutionRowModel,
    CsvReviewResolutionRunModel,
)
from vestry.imports.reconcile import reconcile_row_issues
from vestry.imports.recurring import (
    pending_recurring_review_count,
    recurring_candidate_row_groups_from_mapping,
)
from vestry.imports.review_action_engine import (
    apply_confirmed_account_currency as _apply_confirmed_account_currency,
)
from vestry.imports.review_action_engine import (
    apply_resolution_items,
    apply_review_action,
    apply_row_review_action,
    assign_row_entity,
    build_review_basis,
    review_basis_is_current,
    review_basis_row_ids,
)
from vestry.imports.review_action_engine import (
    required_assignment_currency as _required_assignment_currency,
)
from vestry.imports.review_action_engine import (
    validate_row_assignment as _validate_row_assignment,
)
from vestry.imports.review_actions import (
    AccountReference,
    CategoryReference,
    ClassifyRowAction,
    ConfirmEntitiesAction,
    DecideDuplicateAction,
    EntityAssignment,
    PendingAccountReference,
    PendingCategoryReference,
    RecurringClassification,
    RecurringReviewField,
    ReviewBasis,
    ReviewRequiredInput,
    ReviewScope,
    SetCurrencyAction,
    SetDispositionAction,
    SetSettlementAction,
    UpdateMappingAction,
    build_review_recurring_action,
    dump_csv_review_action,
    parse_csv_review_action,
)
from vestry.imports.row_readiness import (
    compute_row_readiness,
    count_rows_to_review,
    row_needs_status_review,
    row_readiness_complete,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CreditCardProfileModel,
    CurrentTransactionModel,
    LedgerModel,
)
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
_COMPLETED_RESOLUTION_ROW_STATUSES = frozenset({"ready", "needs_user", "failed"})
_STALE_PROCESSING_ERROR = (
    "Background processing was interrupted. Retry this import to continue."
)
_STALE_RESOLUTION_ERROR = "AI review resolution was interrupted. Select the rows again."
_STALE_ACCEPT_ERROR = (
    "One or more review proposals are no longer current; resolve them again"
)
_REVIEW_RESOLUTION_LEASE_DURATION = timedelta(minutes=2)
_PROCESSING_RESOLUTION_ROW_STATUSES = frozenset({"queued", "working", "unprocessed"})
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


def _final_resolution_statuses_match_persisted(
    reported: Mapping[str, str],
    persisted: Mapping[str, str],
    *,
    user_decided_row_ids: set[UUID],
) -> bool:
    """Allow live Meta decisions to win over the provider's terminal snapshot."""

    if set(reported) != set(persisted):
        return False
    user_decided = {str(row_id) for row_id in user_decided_row_ids}
    return all(
        persisted_status == reported[key]
        or (key in user_decided and persisted_status in {"accepted", "needs_user"})
        for key, persisted_status in persisted.items()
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


def _resolution_bucket(status: str | None) -> str | None:
    if status is None or status == "unprocessed":
        return "unprocessed"
    if status == "ready":
        return "resolved"
    if status == "accepted":
        return "applied"
    if status in {"needs_user", "stale"}:
        return "needs_user"
    if status == "failed":
        return "failed"
    return None


def _transition_resolution_status_counts(
    counts: Mapping[str, int],
    *,
    previous: str | None,
    current: str,
) -> dict[str, int]:
    updated = {key: int(counts.get(key, 0)) for key in _RESOLUTION_FILTERS}
    previous_bucket = _resolution_bucket(previous)
    current_bucket = _resolution_bucket(current)
    if previous_bucket is not None:
        updated[previous_bucket] = max(0, updated[previous_bucket] - 1)
    if current_bucket is not None:
        updated[current_bucket] += 1
    return updated


def _review_resolution_lease_expired(
    run: CsvReviewResolutionRun | CsvReviewResolutionRunModel,
    *,
    now: datetime,
) -> bool:
    status = (
        run.status.value
        if isinstance(run.status, CsvReviewResolutionRunStatus)
        else str(run.status)
    )
    return status in {
        CsvReviewResolutionRunStatus.QUEUED.value,
        CsvReviewResolutionRunStatus.WORKING.value,
    } and (run.lease_expires_at is None or run.lease_expires_at <= now)


def _review_resolution_run_allows_item_accept(
    status: CsvReviewResolutionRunStatus | str,
) -> bool:
    """Allow durable resolved items to survive a partially failed run."""

    value = status.value if isinstance(status, CsvReviewResolutionRunStatus) else status
    return value in {
        CsvReviewResolutionRunStatus.WORKING.value,
        CsvReviewResolutionRunStatus.READY.value,
        CsvReviewResolutionRunStatus.FAILED.value,
    }


def _terminalize_in_memory_review_resolution_run(
    run: CsvReviewResolutionRun,
    *,
    now: datetime,
    error: str,
    stage: Literal["failed", "transport_failed"],
) -> CsvReviewResolutionRun:
    """Fail only rows which have not already reached a durable terminal state."""

    row_statuses = dict(run.row_statuses)
    counts = dict(run.resolution_status_counts)
    for row_id in run.selected_row_ids:
        key = str(row_id)
        previous = row_statuses.get(key)
        if previous not in _PROCESSING_RESOLUTION_ROW_STATUSES and previous is not None:
            continue
        counts = _transition_resolution_status_counts(
            counts,
            previous=previous,
            current="failed",
        )
        row_statuses[key] = "failed"
    return replace(
        run,
        status=CsvReviewResolutionRunStatus.FAILED,
        stage=stage,
        row_statuses=row_statuses,
        resolution_status_counts=counts,
        lease_owner=None,
        lease_expires_at=None,
        heartbeat_at=now,
        error=error,
        updated_at=now,
    )


def _same_review_resolution_outcome(
    left: CsvReviewResolutionItem,
    right: CsvReviewResolutionItem,
) -> bool:
    """Compare the immutable payload owned by one idempotency key.

    Delivery retries may rebuild an item with different timestamps or a fresh
    UUID.  The key is still safe to reuse only when every proposal fact is
    identical; lifecycle metadata is deliberately excluded from this check.
    """

    return (
        left.run_id == right.run_id
        and left.session_id == right.session_id
        and left.row_id == right.row_id
        and left.capability_id == right.capability_id
        and left.scope == right.scope
        and left.action == right.action
        and left.required_input == right.required_input
        and left.source == right.source
        and left.confidence == right.confidence
        and left.evidence == right.evidence
        and left.basis == right.basis
        and left.contract_version == right.contract_version
        and left.atomic_group_id == right.atomic_group_id
        and left.status == right.status
    )


def _resolution_accept_became_stale(
    before: Sequence[CsvReviewResolutionItem],
    after: Sequence[CsvReviewResolutionItem],
) -> bool:
    after_by_id = {item.id: item for item in after}
    return any(
        item.status is CsvReviewResolutionItemStatus.RESOLVED
        and after_by_id[item.id].status is CsvReviewResolutionItemStatus.STALE
        for item in before
    )


def _stale_resolved_items(
    items: Sequence[CsvReviewResolutionItem],
) -> tuple[CsvReviewResolutionItem, ...]:
    now = datetime.now(UTC)
    return tuple(
        replace(
            item,
            status=CsvReviewResolutionItemStatus.STALE,
            updated_at=now,
        )
        if item.status is CsvReviewResolutionItemStatus.RESOLVED
        else item
        for item in items
    )


def _stale_resolution_row_ids(
    items: Sequence[CsvReviewResolutionItem],
    *,
    selected_row_ids: Sequence[UUID],
) -> set[UUID]:
    affected: set[UUID] = set()
    for item in items:
        if item.status is not CsvReviewResolutionItemStatus.STALE:
            continue
        if item.scope.kind == "session":
            affected.update(selected_row_ids)
        else:
            affected.update(item.scope.row_ids)
    return affected


def _review_action_catalog_references(
    items: Sequence[CsvReviewResolutionItem],
) -> tuple[tuple[AccountReference, ...], tuple[CategoryReference, ...]]:
    accounts: list[AccountReference] = []
    categories: list[CategoryReference] = []
    for item in items:
        action = item.action
        if isinstance(action, ClassifyRowAction):
            accounts.extend(
                reference
                for reference in (
                    action.source_account,
                    action.destination_account,
                )
                if reference is not None
            )
            if action.category is not None:
                categories.append(action.category)
        elif isinstance(action, ConfirmEntitiesAction):
            for assignment in action.assignments:
                if isinstance(assignment.entity, AccountReference):
                    accounts.append(assignment.entity)
                elif isinstance(assignment.entity, CategoryReference):
                    categories.append(assignment.entity)
    return tuple(accounts), tuple(categories)


def _review_action_catalog_records_match(
    *,
    account_references: Sequence[AccountReference],
    category_references: Sequence[CategoryReference],
    account_records: Mapping[UUID, tuple[str, str, datetime | None]],
    category_records: Mapping[UUID, tuple[UUID | None, str, str]],
) -> bool:
    for reference in account_references:
        try:
            account_id = UUID(reference.id)
        except ValueError:
            return False
        record = account_records.get(account_id)
        if record is None:
            return False
        name, currency, archived_at = record
        if (
            archived_at is not None
            or name != reference.name
            or currency.upper() != reference.currency
        ):
            return False

    for reference in category_references:
        try:
            category_id = UUID(reference.id)
        except ValueError:
            return False
        leaf = category_records.get(category_id)
        if leaf is None or leaf[1] != reference.name:
            return False
        if leaf[2] != reference.transaction_type:
            return False
        names: list[str] = []
        cursor: UUID | None = category_id
        visited: set[UUID] = set()
        while cursor is not None:
            if cursor in visited:
                return False
            visited.add(cursor)
            record = category_records.get(cursor)
            if record is None:
                return False
            parent_id, name, _category_type = record
            names.append(name)
            cursor = parent_id
        if tuple(reversed(names)) != reference.path:
            return False
    return True


async def _database_review_action_catalog_is_current(
    db: Any,
    *,
    ledger_id: UUID,
    items: Sequence[CsvReviewResolutionItem],
) -> bool:
    account_references, category_references = _review_action_catalog_references(items)
    try:
        account_ids = {UUID(reference.id) for reference in account_references}
        category_ids = {UUID(reference.id) for reference in category_references}
    except ValueError:
        return False

    account_records: dict[UUID, tuple[str, str, datetime | None]] = {}
    if account_ids:
        rows = (
            await db.execute(
                select(
                    AccountModel.id,
                    AccountModel.name,
                    AccountModel.currency,
                    AccountModel.archived_at,
                ).where(
                    AccountModel.ledger_id == ledger_id,
                    AccountModel.id.in_(account_ids),
                )
            )
        ).all()
        account_records = {
            account_id: (name, currency, archived_at)
            for account_id, name, currency, archived_at in rows
        }

    category_records: dict[UUID, tuple[UUID | None, str, str]] = {}
    if category_ids:
        category_table = CategoryModel.__table__
        hierarchy = (
            select(
                category_table.c.id,
                category_table.c.parent_id,
                category_table.c.name,
                category_table.c.type,
            )
            .where(
                category_table.c.ledger_id == ledger_id,
                category_table.c.id.in_(category_ids),
            )
            .cte("csv_review_category_hierarchy", recursive=True)
        )
        parent = category_table.alias("csv_review_category_parent")
        hierarchy = hierarchy.union_all(
            select(
                parent.c.id,
                parent.c.parent_id,
                parent.c.name,
                parent.c.type,
            )
            .join(hierarchy, parent.c.id == hierarchy.c.parent_id)
            .where(parent.c.ledger_id == ledger_id)
        )
        rows = (
            await db.execute(
                select(
                    hierarchy.c.id,
                    hierarchy.c.parent_id,
                    hierarchy.c.name,
                    hierarchy.c.type,
                )
            )
        ).all()
        category_records = {
            category_id: (parent_id, name, category_type)
            for category_id, parent_id, name, category_type in rows
        }
    return _review_action_catalog_records_match(
        account_references=account_references,
        category_references=category_references,
        account_records=account_records,
        category_records=category_records,
    )


def _duplicate_candidate_snapshots(
    items: Sequence[CsvReviewResolutionItem],
) -> dict[UUID, Mapping[str, Any]] | None:
    snapshots: dict[UUID, Mapping[str, Any]] = {}
    for item in items:
        action = item.action
        if not isinstance(action, DecideDuplicateAction):
            continue
        target = item.basis.snapshot.get("target")
        candidate = (
            target.get("duplicate_candidate") if isinstance(target, Mapping) else None
        )
        if not isinstance(candidate, Mapping):
            return None
        try:
            transaction_id = UUID(action.match_transaction_id)
        except (TypeError, ValueError):
            return None
        required = {
            "transaction_id",
            "date",
            "amount",
            "currency",
            "description",
            "account_id",
            "category_id",
            "transaction_type",
        }
        if not required.issubset(candidate):
            return None
        if (
            str(candidate["transaction_id"]) != action.match_transaction_id
            or item.scope.target_id != action.match_transaction_id
        ):
            return None
        previous = snapshots.setdefault(transaction_id, candidate)
        if dict(previous) != dict(candidate):
            return None
    return snapshots


def _duplicate_candidate_records_match(
    *,
    snapshots: Mapping[UUID, Mapping[str, Any]],
    records: Mapping[
        UUID,
        tuple[UUID, Any, Decimal, str, str, UUID | None, str],
    ],
) -> bool:
    for transaction_id, snapshot in snapshots.items():
        record = records.get(transaction_id)
        if record is None:
            return False
        account_id, booked_on, amount, currency, description, category_id, kind = record
        try:
            snapshot_amount = Decimal(str(snapshot["amount"]))
        except (ArithmeticError, TypeError, ValueError):
            return False
        if (
            str(snapshot["date"]) != str(booked_on)
            or snapshot_amount != amount
            or str(snapshot["currency"]).upper() != currency.upper()
            or str(snapshot["description"]) != description
            or str(snapshot["account_id"]) != str(account_id)
            or (
                str(snapshot["category_id"])
                if snapshot["category_id"] is not None
                else None
            )
            != (str(category_id) if category_id is not None else None)
            or str(snapshot["transaction_type"]) != kind
        ):
            return False
    return True


async def _database_duplicate_candidates_are_current(
    db: Any,
    *,
    ledger_id: UUID,
    items: Sequence[CsvReviewResolutionItem],
) -> bool:
    # Staged CSV references are source rows, not ledger transaction UUIDs.
    # Compare the immutable source evidence the resolver actually used.
    ledger_items = []
    staged: dict[tuple[UUID, int], Mapping[str, Any]] = {}
    for item in items:
        action = item.action
        if not isinstance(
            action, DecideDuplicateAction
        ) or not action.match_transaction_id.startswith("csv-row:"):
            ledger_items.append(item)
            continue
        number = action.match_transaction_id.removeprefix("csv-row:")
        target = item.basis.snapshot.get("target") or {}
        candidate = target.get("duplicate_candidate") or {}
        source = candidate.get("untrusted_source_row")
        if (
            not number.isdigit()
            or int(number) <= 0
            or candidate.get("transaction_id") != action.match_transaction_id
            or item.scope.target_id != action.match_transaction_id
            or not isinstance(source, Mapping)
            or not source
        ):
            return False
        key = (item.session_id, int(number))
        if key in staged and staged[key] != source:
            return False
        staged[key] = source
    for session_id in {session for session, _ in staged}:
        expected = {
            number: source
            for (session, number), source in staged.items()
            if session == session_id
        }
        records = dict(
            (
                await db.execute(
                    select(
                        CsvImportRowModel.row_number, CsvImportRowModel.raw_data
                    ).where(
                        CsvImportRowModel.session_id == session_id,
                        CsvImportRowModel.row_number.in_(tuple(expected)),
                    )
                )
            ).all()
        )
        if records != expected:
            return False
    snapshots = _duplicate_candidate_snapshots(ledger_items)
    if snapshots is None:
        return False
    if not snapshots:
        return True
    rows = (
        await db.execute(
            select(
                CurrentTransactionModel.id,
                CurrentTransactionModel.account_id,
                CurrentTransactionModel.date,
                CurrentTransactionModel.amount,
                CurrentTransactionModel.currency,
                CurrentTransactionModel.description,
                CurrentTransactionModel.category_id,
                CurrentTransactionModel.type,
            ).where(
                CurrentTransactionModel.ledger_id == ledger_id,
                CurrentTransactionModel.id.in_(tuple(snapshots)),
            )
        )
    ).all()
    records = {
        transaction_id: (
            account_id,
            booked_on,
            amount,
            str(currency),
            str(description or ""),
            category_id,
            str(transaction_type),
        )
        for (
            transaction_id,
            account_id,
            booked_on,
            amount,
            currency,
            description,
            category_id,
            transaction_type,
        ) in rows
    }
    return _duplicate_candidate_records_match(
        snapshots=snapshots,
        records=records,
    )


async def _database_resolution_status_counts(
    db: Any,
    *,
    session_id: UUID,
) -> dict[str, int]:
    bucket = _resolution_bucket_sql(CsvImportRowModel.ai_resolution_status).label(
        "bucket"
    )
    records = (
        await db.execute(
            select(bucket, func.count(CsvImportRowModel.id))
            .where(CsvImportRowModel.session_id == session_id)
            .group_by(bucket)
        )
    ).all()
    counts = dict.fromkeys(_RESOLUTION_FILTERS, 0)
    for name, count in records:
        if name in counts:
            counts[str(name)] = int(count)
    return counts


async def _heal_database_current_resolution_statuses(
    db: Any,
    *,
    session_row: CsvImportSessionModel,
    row_ids: set[UUID] | None = None,
) -> None:
    """Repair legacy user-input statuses from canonical current readiness."""

    filters = [CsvImportRowModel.session_id == session_row.id]
    if row_ids is not None:
        if not row_ids:
            return
        filters.append(CsvImportRowModel.id.in_(row_ids))
    pending_representatives = tuple(
        group[0]
        for group in recurring_candidate_row_groups_from_mapping(
            session_row.mapping or {},
            review_status="pending",
        )
        if group
    )
    complete = CsvImportRowModel.review_complete.is_(True)
    if pending_representatives:
        complete = complete & CsvImportRowModel.row_number.not_in(
            pending_representatives
        )
    await db.execute(
        update(CsvImportRowModel)
        .where(
            *filters,
            CsvImportRowModel.ai_resolution_status == "needs_user",
            complete,
        )
        .values(ai_resolution_status="accepted", updated_at=func.now())
    )
    await db.execute(
        update(CsvImportRowModel)
        .where(
            *filters,
            CsvImportRowModel.ai_resolution_status == "accepted",
            ~complete,
        )
        .values(ai_resolution_status="needs_user", updated_at=func.now())
    )
    await db.flush()


async def _terminalize_database_review_resolution_run(
    db: Any,
    *,
    run_row: CsvReviewResolutionRunModel,
    now: datetime,
    error: str,
    stage: Literal["failed", "transport_failed"],
) -> None:
    """Terminalize a locked run without reversing already durable row outcomes."""

    resolution_rows = list(
        (
            await db.execute(
                select(CsvReviewResolutionRowModel)
                .where(CsvReviewResolutionRowModel.run_id == run_row.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    failed_row_ids: list[UUID] = []
    for resolution_row in resolution_rows:
        if resolution_row.status not in _PROCESSING_RESOLUTION_ROW_STATUSES:
            continue
        resolution_row.status = "failed"
        resolution_row.updated_at = now
        failed_row_ids.append(resolution_row.row_id)
    if failed_row_ids:
        await db.execute(
            update(CsvImportRowModel)
            .where(
                CsvImportRowModel.ai_resolution_run_id == run_row.id,
                CsvImportRowModel.id.in_(failed_row_ids),
                CsvImportRowModel.ai_resolution_status.in_(
                    tuple(_PROCESSING_RESOLUTION_ROW_STATUSES)
                ),
            )
            .values(ai_resolution_status="failed", updated_at=now)
        )
    run_row.status = CsvReviewResolutionRunStatus.FAILED.value
    run_row.stage = stage
    run_row.lease_owner = None
    run_row.lease_expires_at = None
    run_row.heartbeat_at = now
    run_row.error = error
    run_row.updated_at = now
    await db.flush()
    run_row.resolution_status_counts = await _database_resolution_status_counts(
        db,
        session_id=run_row.session_id,
    )
    await db.flush()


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


def _ensure_rows_are_unposted(rows: Iterable[CsvImportRow]) -> None:
    if any(row.transaction_id is not None for row in rows):
        raise CsvImportStateError("Already imported CSV rows cannot be edited")


def _needs_currency_confirmation(issues: tuple[dict[str, Any], ...]) -> bool:
    return any(
        issue.get("code") == "currency_confirmation_required" for issue in issues
    )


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
    next_relationship = (
        dict(reconciled.relationship) if reconciled.relationship is not None else None
    )
    if next_relationship != row.relationship:
        row.relationship = next_relationship
    row.review_complete = row_readiness_complete(
        reconciled,
        account_matches=tuple(account_matches),
    )
    row.review_transaction_type = _row_transaction_type(reconciled)


def _apply_domain_row_to_model(
    model: CsvImportRowModel,
    row: CsvImportRow,
    *,
    account_matches: Sequence[Mapping[str, Any]],
) -> None:
    """Persist every mutable row projection from the canonical action engine."""

    model.normalized_data = dict(row.normalized_data)
    model.decision = row.decision
    model.issues = list(row.issues)
    model.duplicate = dict(row.duplicate) if row.duplicate is not None else None
    model.relationship = (
        dict(row.relationship) if row.relationship is not None else None
    )
    model.confidence = row.confidence
    model.review_complete = row_readiness_complete(
        row,
        account_matches=list(account_matches),
    )
    model.review_transaction_type = _row_transaction_type(row)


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


def _pending_entity_identity(
    *,
    ledger_id: UUID,
    reference_kind: str,
    proposal_key: str,
) -> UUID:
    """Return the deterministic in-memory identity for one pending entity.

    Production obtains the canonical identity from Ledger.  The in-memory store
    has no Ledger catalog, so UUID5 gives retries the same identity without
    weakening the proposal contract or inventing a second entity workflow.
    """

    return uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"vestry:csv-review:{ledger_id}:{reference_kind}:{proposal_key}",
    )


def _confirmed_entity_resolution(
    reference: AccountReference | CategoryReference,
) -> dict[str, Any]:
    if isinstance(reference, AccountReference):
        return {
            "id": reference.id,
            "name": reference.name,
            "currency": reference.currency,
        }
    return {
        "id": reference.id,
        "name": reference.name,
        "path": list(reference.path),
        "type": reference.transaction_type,
    }


def _confirmed_entity_state(
    *,
    original_items: Sequence[CsvReviewResolutionItem],
    materialized_items: Sequence[CsvReviewResolutionItem],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
    entity_setup: Mapping[str, Any],
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...], dict[str, Any]]:
    """Project confirmed entity aliases and setup state from materialized actions."""

    materialized_by_id = {item.id: item for item in materialized_items}
    account_resolutions: dict[str, dict[str, Any]] = {}
    category_resolutions: dict[str, dict[str, Any]] = {}
    confirmed_accounts = False
    confirmed_categories = False
    for original_item in original_items:
        original_action = original_item.action
        materialized_action = materialized_by_id[original_item.id].action
        if not isinstance(original_action, ConfirmEntitiesAction) or not isinstance(
            materialized_action, ConfirmEntitiesAction
        ):
            continue
        for original, materialized in zip(
            original_action.assignments,
            materialized_action.assignments,
            strict=True,
        ):
            reference = materialized.entity
            if not isinstance(reference, (AccountReference, CategoryReference)):
                raise CsvImportStateError(
                    "Pending entity references were not materialized"
                )
            lookup = {
                "source_value": original.source_value,
                "proposal_key": getattr(original.entity, "proposal_key", ""),
            }
            resolutions = (
                category_resolutions
                if isinstance(reference, CategoryReference)
                else account_resolutions
            )
            resolution = _confirmed_entity_resolution(reference)
            for key in _resolution_keys(lookup):
                resolutions[key] = resolution
            if isinstance(reference, CategoryReference):
                confirmed_categories = True
            else:
                confirmed_accounts = True

    next_setup = dict(entity_setup)
    confirmed_at = datetime.now(UTC).isoformat()
    if confirmed_accounts:
        next_setup = _confirmed_entity_setup(
            next_setup,
            accounts_confirmed_at=confirmed_at,
        )
    if confirmed_categories:
        next_setup = _confirmed_entity_setup(
            next_setup,
            categories_confirmed_at=confirmed_at,
            category_source="review_resolution",
            strategy_id=None,
        )
    return (
        tuple(_apply_match_resolutions(tuple(account_matches), account_resolutions)),
        tuple(_apply_match_resolutions(tuple(category_matches), category_resolutions)),
        next_setup,
    )


def _restore_immutable_resolution_actions(
    original_items: Sequence[CsvReviewResolutionItem],
    applied_items: Sequence[CsvReviewResolutionItem],
) -> tuple[CsvReviewResolutionItem, ...]:
    """Keep proposal snapshots immutable while copying application lifecycle."""

    applied_by_id = {item.id: item for item in applied_items}
    return tuple(
        replace(
            original,
            status=applied_by_id[original.id].status,
            updated_at=applied_by_id[original.id].updated_at,
        )
        for original in original_items
    )


def _materialize_review_entity_actions_in_memory(
    *,
    ledger_id: UUID,
    items: Sequence[CsvReviewResolutionItem],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
    entity_setup: Mapping[str, Any],
) -> tuple[
    tuple[CsvReviewResolutionItem, ...],
    tuple[dict[str, Any], ...],
    tuple[dict[str, Any], ...],
    dict[str, Any],
]:
    resolved_pending: dict[tuple[str, str], AccountReference | CategoryReference] = {}
    pending_snapshots: dict[tuple[str, str], dict[str, Any]] = {}

    def resolve(
        reference: AccountReference
        | PendingAccountReference
        | CategoryReference
        | PendingCategoryReference,
    ) -> AccountReference | CategoryReference:
        if isinstance(reference, (AccountReference, CategoryReference)):
            return reference
        identity = (reference.reference_kind, reference.proposal_key)
        snapshot = reference.model_dump(mode="json")
        previous = pending_snapshots.setdefault(identity, snapshot)
        if previous != snapshot:
            raise CsvImportStateError(
                "One pending entity proposal key has conflicting definitions"
            )
        cached = resolved_pending.get(identity)
        if cached is not None:
            return cached
        entity_id = str(
            _pending_entity_identity(
                ledger_id=ledger_id,
                reference_kind=reference.reference_kind,
                proposal_key=reference.proposal_key,
            )
        )
        if isinstance(reference, PendingAccountReference):
            materialized: AccountReference | CategoryReference = AccountReference(
                reference_kind="existing_account",
                id=entity_id,
                name=reference.name,
                currency=reference.currency,
            )
        else:
            materialized = CategoryReference(
                reference_kind="existing_category",
                id=entity_id,
                name=reference.name,
                path=reference.path,
                transaction_type=reference.transaction_type,
            )
        resolved_pending[identity] = materialized
        return materialized

    materialized_items: list[CsvReviewResolutionItem] = []
    for item in items:
        action = item.action
        if not isinstance(action, ConfirmEntitiesAction):
            materialized_items.append(item)
            continue
        assignments = tuple(
            assignment.model_copy(update={"entity": resolve(assignment.entity)})
            for assignment in action.assignments
        )
        materialized_items.append(
            replace(item, action=action.model_copy(update={"assignments": assignments}))
        )
    materialized = tuple(materialized_items)
    next_accounts, next_categories, next_setup = _confirmed_entity_state(
        original_items=items,
        materialized_items=materialized,
        account_matches=account_matches,
        category_matches=category_matches,
        entity_setup=entity_setup,
    )
    return materialized, next_accounts, next_categories, next_setup


def _validate_confirmed_account_assignment(assignment: Mapping[str, Any]) -> None:
    if assignment.get("entity_id"):
        return
    if not str(assignment.get("name") or assignment.get("source_value") or "").strip():
        raise CsvImportStateError("Confirmed accounts need a name or an entity id")


def _rows_from_review_basis(basis: ReviewBasis) -> tuple[CsvImportRow, ...] | None:
    raw_rows = basis.snapshot.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        return None
    rows: list[CsvImportRow] = []
    try:
        for raw_row in raw_rows:
            if not isinstance(raw_row, Mapping):
                return None
            transaction_id = raw_row.get("transaction_id")
            rows.append(
                CsvImportRow(
                    id=UUID(str(raw_row["id"])),
                    row_number=int(raw_row["row_number"]),
                    raw_data=dict(raw_row.get("raw_data") or {}),
                    normalized_data=dict(raw_row.get("normalized_data") or {}),
                    confidence=None,
                    decision=str(raw_row.get("decision") or "include"),
                    issues=tuple(
                        dict(issue) for issue in (raw_row.get("issues") or [])
                    ),
                    duplicate=(
                        dict(raw_row["duplicate"])
                        if isinstance(raw_row.get("duplicate"), Mapping)
                        else None
                    ),
                    relationship=(
                        dict(raw_row["relationship"])
                        if isinstance(raw_row.get("relationship"), Mapping)
                        else None
                    ),
                    fingerprint=(
                        str(raw_row["source_fingerprint"])
                        if raw_row.get("source_fingerprint") is not None
                        else None
                    ),
                    transaction_id=(
                        UUID(str(transaction_id)) if transaction_id else None
                    ),
                )
            )
    except (KeyError, TypeError, ValueError):
        return None
    return tuple(rows)


def _mapping_without_derived_row_questions(
    mapping: Mapping[str, Any],
) -> dict[str, Any]:
    normalized = dict(mapping)
    questions = normalized.get("questions")
    if not isinstance(questions, list):
        return normalized
    remaining = [
        question
        for question in questions
        if not isinstance(question, Mapping) or question.get("field") != "rows"
    ]
    if remaining:
        normalized["questions"] = remaining
    else:
        normalized.pop("questions", None)
    return normalized


def _review_basis_is_current_after_accepted_items(
    item: CsvReviewResolutionItem,
    *,
    previously_accepted_items: Sequence[CsvReviewResolutionItem],
    session_version: int,
    mapping: Mapping[str, Any],
    rows: Sequence[CsvImportRow],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
) -> bool:
    """Validate an immutable basis after earlier accepts from the same run.

    Accepted sibling actions are replayed over the original snapshot. This keeps
    independent Meta proposals usable without weakening detection of manual or
    external draft drift.
    """

    if not previously_accepted_items:
        return review_basis_is_current(
            item.basis,
            session_version=session_version,
            mapping=mapping,
            rows=rows,
            account_matches=account_matches,
            category_matches=category_matches,
        )
    snapshot = item.basis.snapshot
    base_mapping = snapshot.get("mapping")
    catalog = snapshot.get("catalog")
    if not isinstance(base_mapping, Mapping) or not isinstance(catalog, Mapping):
        return False
    item_base_rows = _rows_from_review_basis(item.basis)
    if item_base_rows is None:
        return False
    base_row_ids = {row.id for row in item_base_rows}
    projection_rows_by_id = {row.id: row for row in item_base_rows}
    for accepted in previously_accepted_items:
        accepted_base_rows = _rows_from_review_basis(accepted.basis)
        if accepted_base_rows is None:
            return False
        for accepted_base_row in accepted_base_rows:
            existing = projection_rows_by_id.get(accepted_base_row.id)
            if existing is not None and existing != accepted_base_row:
                return False
            projection_rows_by_id[accepted_base_row.id] = accepted_base_row
    account_catalog = catalog.get("accounts")
    category_catalog = catalog.get("categories")
    if not isinstance(account_catalog, list) or not isinstance(category_catalog, list):
        return False

    operation_groups: dict[str, list[CsvReviewResolutionItem]] = {}
    for accepted in previously_accepted_items:
        operation_key = accepted.atomic_group_id or str(accepted.id)
        operation_groups.setdefault(operation_key, []).append(accepted)
    ordered_groups = sorted(
        operation_groups.values(),
        key=lambda values: (
            min(value.updated_at for value in values),
            values[0].atomic_group_id or str(values[0].id),
        ),
    )
    projection_rows = tuple(
        sorted(
            projection_rows_by_id.values(),
            key=lambda value: (value.row_number, str(value.id)),
        )
    )
    projection_mapping = dict(base_mapping)
    projection_setup: dict[str, Any] = {}
    try:
        for group in ordered_groups:
            group_row_ids = {
                row_id for value in group for row_id in value.scope.row_ids
            }
            if not group_row_ids.issubset(projection_rows_by_id):
                return False
            projection = apply_resolution_items(
                rows=projection_rows,
                mapping=projection_mapping,
                entity_setup=projection_setup,
                items=tuple(group),
                account_matches=account_catalog,
            )
            projection_rows = projection.rows
            projection_mapping = projection.mapping
            projection_setup = projection.entity_setup
    except (CsvImportStateError, TypeError, ValueError):
        return False

    ledger_entities = snapshot.get("ledger_entities")
    target = snapshot.get("target")
    expected = build_review_basis(
        session_version=session_version,
        mapping=_mapping_without_derived_row_questions(projection_mapping),
        rows=tuple(row for row in projection_rows if row.id in base_row_ids),
        account_matches=account_catalog,
        category_matches=category_catalog,
        ledger_entities=(
            ledger_entities if isinstance(ledger_entities, Mapping) else None
        ),
        target=target if isinstance(target, Mapping) else None,
    )
    current = build_review_basis(
        session_version=session_version,
        mapping=_mapping_without_derived_row_questions(mapping),
        rows=rows,
        account_matches=account_matches,
        category_matches=category_matches,
        ledger_entities=(
            ledger_entities if isinstance(ledger_entities, Mapping) else None
        ),
        target=target if isinstance(target, Mapping) else None,
    )
    return expected.fingerprint == current.fingerprint


def _apply_review_resolution_items(
    rows: Sequence[CsvImportRow],
    items: tuple[CsvReviewResolutionItem, ...],
    *,
    basis_rows: Sequence[CsvImportRow] | None = None,
    session_version: int,
    mapping: Mapping[str, Any],
    entity_setup: Mapping[str, Any],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
    application_account_matches: Sequence[Mapping[str, Any]] | None = None,
    previously_accepted_items: Sequence[CsvReviewResolutionItem] = (),
) -> tuple[
    tuple[CsvImportRow, ...],
    dict[str, Any],
    dict[str, Any],
    tuple[CsvReviewResolutionItem, ...],
    set[UUID],
    bool,
]:
    """Validate every immutable basis, then atomically apply through the engine."""

    originals = {row.id: row for row in rows}
    basis_originals = {
        row.id: row for row in (basis_rows if basis_rows is not None else rows)
    }
    now = datetime.now(UTC)
    next_items = {item.id: item for item in items}
    eligible: list[CsvReviewResolutionItem] = []
    for item in items:
        if item.status is not CsvReviewResolutionItemStatus.RESOLVED:
            continue
        captured_row_ids = review_basis_row_ids(item.basis)
        current_basis_rows = tuple(
            basis_originals[row_id]
            for row_id in captured_row_ids
            if row_id in basis_originals
        )
        valid_scope = set(item.scope.row_ids).issubset(originals)
        valid_basis = bool(captured_row_ids) and len(current_basis_rows) == len(
            captured_row_ids
        )
        current = (
            valid_scope
            and valid_basis
            and _review_basis_is_current_after_accepted_items(
                item,
                previously_accepted_items=previously_accepted_items,
                session_version=session_version,
                mapping=mapping,
                rows=current_basis_rows,
                account_matches=account_matches,
                category_matches=category_matches,
            )
        )
        if item.action is None or not current:
            next_items[item.id] = replace(
                item,
                status=CsvReviewResolutionItemStatus.STALE,
                updated_at=now,
            )
            continue
        eligible.append(item)
    resolved_items = tuple(
        item for item in items if item.status is CsvReviewResolutionItemStatus.RESOLVED
    )
    if not eligible or len(eligible) != len(resolved_items):
        for item in resolved_items:
            next_items[item.id] = replace(
                item,
                status=CsvReviewResolutionItemStatus.STALE,
                updated_at=now,
            )
        return (
            tuple(rows),
            dict(mapping),
            dict(entity_setup),
            tuple(next_items[item.id] for item in items),
            set(),
            False,
        )
    try:
        projection = apply_resolution_items(
            rows=rows,
            mapping=mapping,
            entity_setup=entity_setup,
            items=eligible,
            account_matches=(
                application_account_matches
                if application_account_matches is not None
                else account_matches
            ),
        )
    except (CsvImportStateError, ValueError):
        for item in eligible:
            next_items[item.id] = replace(
                item,
                status=CsvReviewResolutionItemStatus.STALE,
                updated_at=now,
            )
        return (
            tuple(rows),
            dict(mapping),
            dict(entity_setup),
            tuple(next_items[item.id] for item in items),
            set(),
            False,
        )
    for item in eligible:
        next_items[item.id] = replace(
            item,
            status=CsvReviewResolutionItemStatus.ACCEPTED,
            updated_at=now,
        )
    return (
        projection.rows,
        projection.mapping,
        projection.entity_setup,
        tuple(next_items[item.id] for item in items),
        set(projection.changed_row_ids),
        projection.reanalyze,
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


def _current_resolution_status(
    status: str | None,
    row: CsvImportRow,
    *,
    mapping: Mapping[str, Any],
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> str | None:
    """Settle user-input outcomes from the same readiness used by Review."""

    if status not in {"needs_user", "accepted"}:
        return status
    return (
        "accepted"
        if _row_review_is_complete(
            row,
            mapping=mapping,
            account_matches=account_matches,
        )
        else "needs_user"
    )


def _applied_row_resolution_status(
    row: CsvImportRow,
    row_items: Iterable[CsvReviewResolutionItem],
    *,
    mapping: Mapping[str, Any],
    account_matches: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> str:
    statuses = {item.status for item in row_items}
    if CsvReviewResolutionItemStatus.RESOLVED in statuses:
        return "ready"
    if CsvReviewResolutionItemStatus.STALE in statuses:
        return "stale"
    if statuses & {
        CsvReviewResolutionItemStatus.NEEDS_USER,
        CsvReviewResolutionItemStatus.REJECTED,
    }:
        return "needs_user"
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
    return "needs_user"


def _review_resolution_item_applies_to_row(
    item: CsvReviewResolutionItem,
    row_id: UUID,
) -> bool:
    return item.scope.kind == "session" or row_id in item.scope.row_ids


def _review_resolution_overlay_row_ids(
    item: CsvReviewResolutionItem,
    *,
    requested_row_ids: set[UUID],
    latest_run_ids: Mapping[UUID, UUID],
) -> tuple[UUID, ...]:
    """Project an item only onto the rows that supplied its Review evidence.

    Session scope controls mutation/atomicity; it is not permission to duplicate
    one card across every row selected in the run.  The immutable basis owns the
    display identities for a session action, while row scopes remain explicit.
    """

    scoped = (
        review_basis_row_ids(item.basis)
        if item.scope.kind == "session"
        else item.scope.row_ids
    )
    return tuple(
        row_id
        for row_id in scoped
        if row_id in requested_row_ids and latest_run_ids.get(row_id) == item.run_id
    )


def _review_resolution_affected_row_ids(
    items: Sequence[CsvReviewResolutionItem],
    *,
    selected_row_ids: Sequence[UUID],
) -> tuple[UUID, ...]:
    affected = {
        row_id
        for item in items
        for row_id in (
            tuple(selected_row_ids)
            if item.scope.kind == "session"
            else item.scope.row_ids
        )
    }
    return tuple(row_id for row_id in selected_row_ids if row_id in affected)


def _review_resolution_update(
    *,
    run: CsvReviewResolutionRun,
    items: Sequence[CsvReviewResolutionItem],
    affected_row_ids: Sequence[UUID],
) -> CsvReviewResolutionUpdate:
    ordered_items = tuple(
        sorted(items, key=lambda value: (value.created_at, str(value.id)))
    )
    affected = tuple(affected_row_ids)
    persisted_at = max(
        (item.updated_at for item in ordered_items),
        default=run.updated_at,
    )
    return CsvReviewResolutionUpdate(
        run_id=run.id,
        session_id=run.session_id,
        affected_row_ids=affected,
        items=ordered_items,
        row_statuses={
            str(row_id): run.row_statuses[str(row_id)] for row_id in affected
        },
        resolution_status_counts=dict(run.resolution_status_counts),
        provider=run.provider,
        model=run.model,
        persisted_at=persisted_at,
    )


def _validate_review_resolution_batch_request(
    item_ids: tuple[UUID, ...],
    idempotency_key: str,
) -> None:
    if not item_ids or len(item_ids) > MAX_CSV_REVIEW_RESOLUTION_ROWS:
        raise CsvImportStateError("Select between 1 and 500 review proposals")
    if len(item_ids) != len(set(item_ids)):
        raise CsvImportStateError("Review proposal ids must be unique")
    if not 8 <= len(idempotency_key) <= 255:
        raise CsvImportStateError(
            "Review batch idempotency key must contain between 8 and 255 characters"
        )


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
        provider_mode: str,
        prompt_version: str,
    ) -> CsvReviewResolutionDispatchClaim: ...

    async def mark_review_resolution_working(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        lease_owner: str,
    ) -> CsvReviewResolutionRun: ...

    async def heartbeat_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        lease_owner: str,
    ) -> datetime: ...

    async def record_review_resolution_result(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        affected_row_ids: tuple[UUID, ...],
        items: tuple[CsvReviewResolutionItem, ...],
        row_statuses: dict[str, str],
    ) -> CsvReviewResolutionUpdate: ...

    async def complete_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        row_statuses: dict[str, str],
        token_usage: dict[str, int],
        trajectory: tuple[dict[str, Any], ...] = (),
    ) -> CsvReviewResolutionRun: ...

    async def fail_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        error: str,
        failure_stage: Literal["failed", "transport_failed"] = "failed",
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

    async def accept_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, CsvReviewResolutionUpdate, bool]: ...

    async def accept_review_resolution_items(
        self,
        *,
        session_id: UUID,
        item_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> tuple[CsvImportSession, CsvReviewResolutionBatchReceipt]: ...

    async def reject_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionUpdate: ...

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
        settled_amount: Decimal,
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
        classification: RecurringClassification,
        details: dict[str, Any],
        confirmed_fields: list[RecurringReviewField],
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
        self._review_resolution_batch_receipts: dict[
            tuple[UUID, str, str],
            tuple[tuple[UUID, ...], CsvReviewResolutionBatchReceipt],
        ] = {}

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
                result = await transaction_writer.create(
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
                            ledger_rejected_issue(exc),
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
        if decision is not None:
            rows = [row for row in rows if row.decision == decision]
        latest_statuses: dict[UUID, str] = {}
        rows_by_id = {row.id: row for row in all_rows}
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
                    current_row = rows_by_id.get(row_id)
                    latest_statuses[row_id] = (
                        _current_resolution_status(
                            status,
                            current_row,
                            mapping=session.mapping,
                            account_matches=session.account_matches,
                        )
                        if current_row is not None
                        else status
                    )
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
        provider_mode: str,
        prompt_version: str,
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
            provider_mode=provider_mode,
            prompt_version=prompt_version,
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
            rows_are_reusable = all(
                candidate.row_statuses.get(str(row_id)) not in {None, "unprocessed"}
                for row_id in ordered_ids
            )
            ready_has_usable_outcome = (
                candidate.status is CsvReviewResolutionRunStatus.READY
                and any(
                    item.run_id == candidate.id
                    and item.status
                    in {
                        CsvReviewResolutionItemStatus.RESOLVED,
                        CsvReviewResolutionItemStatus.NEEDS_USER,
                    }
                    for item in self._review_resolution_items.values()
                )
            )
            active_lease_is_reusable = candidate.status in {
                CsvReviewResolutionRunStatus.QUEUED,
                CsvReviewResolutionRunStatus.WORKING,
            } and (
                candidate.lease_expires_at is not None
                and candidate.lease_expires_at > datetime.now(UTC)
            )
            reusable = rows_are_reusable and (
                ready_has_usable_outcome or active_lease_is_reusable
            )
            if reusable:
                return CsvReviewResolutionDispatchClaim(
                    self._resolution_run_with_items(candidate),
                    should_dispatch=False,
                )
            now = datetime.now(UTC)
            self._review_resolution_runs[candidate.id] = (
                _terminalize_in_memory_review_resolution_run(
                    candidate,
                    now=now,
                    error="The prior resolution can no longer be resumed.",
                    stage="failed",
                )
            )
        now = datetime.now(UTC)
        run_id = uuid.uuid4()
        all_row_ids = tuple(row.id for row in self._rows.get(session_id, ()))
        latest_statuses: dict[UUID, str] = {}
        for prior_run in sorted(
            self._review_resolution_runs.values(),
            key=lambda value: value.created_at,
            reverse=True,
        ):
            if prior_run.session_id != session_id:
                continue
            for prior_row_id in prior_run.selected_row_ids:
                latest_statuses.setdefault(
                    prior_row_id,
                    prior_run.row_statuses.get(str(prior_row_id), "unprocessed"),
                )
        for selected_row_id in ordered_ids:
            latest_statuses[selected_row_id] = "queued"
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
            provider_mode=provider_mode,
            stage="queued",
            row_statuses={str(row_id): "queued" for row_id in ordered_ids},
            token_usage={},
            task_id=str(run_id),
            error=None,
            created_at=now,
            updated_at=now,
            prompt_version=prompt_version,
            lease_owner=None,
            lease_expires_at=now + _REVIEW_RESOLUTION_LEASE_DURATION,
            heartbeat_at=now,
            resolution_status_counts=_resolution_status_counts(
                all_row_ids,
                latest_statuses,
            ),
        )
        for item_id, item in tuple(self._review_resolution_items.items()):
            if (
                item.session_id == session_id
                and (
                    bool(set(item.scope.row_ids) & set(ordered_ids))
                    or item.scope.kind == "session"
                )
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
        lease_owner: str,
    ) -> CsvReviewResolutionRun:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        now = datetime.now(UTC)
        if _review_resolution_lease_expired(run, now=now):
            self._review_resolution_runs[run_id] = (
                _terminalize_in_memory_review_resolution_run(
                    run,
                    now=now,
                    error=_STALE_RESOLUTION_ERROR,
                    stage="failed",
                )
            )
            raise CsvReviewResolutionLeaseConflict(
                "Review resolution lease expired before delivery started"
            )
        if run.status is CsvReviewResolutionRunStatus.QUEUED:
            run = replace(
                run,
                status=CsvReviewResolutionRunStatus.WORKING,
                stage="model",
                row_statuses={
                    str(row_id): "working" for row_id in run.selected_row_ids
                },
                lease_owner=lease_owner,
                heartbeat_at=now,
                lease_expires_at=now + _REVIEW_RESOLUTION_LEASE_DURATION,
                updated_at=now,
            )
            self._review_resolution_runs[run_id] = run
        elif (
            run.status is not CsvReviewResolutionRunStatus.WORKING
            or run.lease_owner != lease_owner
        ):
            raise CsvReviewResolutionLeaseConflict(
                "Review resolution is already owned by another delivery"
            )
        return self._resolution_run_with_items(run)

    async def heartbeat_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        lease_owner: str,
    ) -> datetime:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        now = datetime.now(UTC)
        if _review_resolution_lease_expired(run, now=now):
            self._review_resolution_runs[run_id] = (
                _terminalize_in_memory_review_resolution_run(
                    run,
                    now=now,
                    error=_STALE_RESOLUTION_ERROR,
                    stage="failed",
                )
            )
            raise CsvReviewResolutionLeaseConflict(
                "Review resolution lease expired before heartbeat"
            )
        if run.lease_owner != lease_owner:
            raise CsvImportStateError("Review resolution lease owner mismatch")
        if run.status is not CsvReviewResolutionRunStatus.WORKING:
            raise CsvImportStateError("Only working review resolutions can heartbeat")
        lease_expires_at = now + _REVIEW_RESOLUTION_LEASE_DURATION
        self._review_resolution_runs[run_id] = replace(
            run,
            heartbeat_at=now,
            lease_expires_at=lease_expires_at,
            updated_at=now,
        )
        return lease_expires_at

    async def record_review_resolution_result(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        affected_row_ids: tuple[UUID, ...],
        items: tuple[CsvReviewResolutionItem, ...],
        row_statuses: dict[str, str],
    ) -> CsvReviewResolutionUpdate:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        if run.status is CsvReviewResolutionRunStatus.FAILED:
            raise CsvImportStateError("Failed review resolution runs cannot progress")
        affected = tuple(dict.fromkeys(affected_row_ids))
        if not affected or len(affected) != len(affected_row_ids):
            raise CsvImportStateError("Resolution results need distinct affected rows")
        if not set(affected).issubset(run.selected_row_ids):
            raise CsvImportStateError("Review resolution rows are outside this run")
        if set(row_statuses) != {str(row_id) for row_id in affected}:
            raise CsvImportStateError(
                "Resolution result statuses do not match its rows"
            )
        if any(
            status not in _COMPLETED_RESOLUTION_ROW_STATUSES
            for status in row_statuses.values()
        ):
            raise CsvImportStateError("Invalid completed review resolution row status")
        for item in items:
            scoped_row_ids = set(item.scope.row_ids)
            if (
                item.run_id != run_id
                or item.session_id != run.session_id
                or (item.row_id is not None and item.row_id not in affected)
                or not scoped_row_ids.issubset(affected)
                or (item.scope.kind != "session" and not scoped_row_ids)
                or (
                    item.scope.kind == "session"
                    and (item.row_id is not None or scoped_row_ids)
                )
            ):
                raise CsvImportStateError(
                    "Review resolution item is outside this result"
                )
            existing = next(
                (
                    candidate
                    for candidate in self._review_resolution_items.values()
                    if candidate.run_id == run_id
                    and candidate.idempotency_key == item.idempotency_key
                ),
                None,
            )
            if existing is None:
                self._review_resolution_items[item.id] = item
            elif not _same_review_resolution_outcome(existing, item):
                raise CsvImportStateError(
                    "Review resolution idempotency key changed its outcome"
                )
        next_statuses = dict(run.row_statuses)
        counts = dict(run.resolution_status_counts)
        for row_id in affected:
            key = str(row_id)
            counts = _transition_resolution_status_counts(
                counts,
                previous=next_statuses.get(key),
                current=row_statuses[key],
            )
            next_statuses[key] = row_statuses[key]
        persisted_at = datetime.now(UTC)
        run = replace(
            run,
            row_statuses=next_statuses,
            resolution_status_counts=counts,
            heartbeat_at=persisted_at,
            lease_expires_at=persisted_at + _REVIEW_RESOLUTION_LEASE_DURATION,
            updated_at=persisted_at,
        )
        self._review_resolution_runs[run_id] = run
        persisted_items = tuple(
            item
            for item in self._review_resolution_items.values()
            if item.run_id == run_id
            and item.idempotency_key in {value.idempotency_key for value in items}
        )
        return CsvReviewResolutionUpdate(
            run_id=run.id,
            session_id=run.session_id,
            affected_row_ids=affected,
            items=tuple(sorted(persisted_items, key=lambda value: str(value.id))),
            row_statuses={
                str(row_id): next_statuses[str(row_id)] for row_id in affected
            },
            resolution_status_counts=counts,
            provider=run.provider,
            model=run.model,
            persisted_at=persisted_at,
        )

    async def complete_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        row_statuses: dict[str, str],
        token_usage: dict[str, int],
        trajectory: tuple[dict[str, Any], ...] = (),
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
        user_decided_row_ids = {
            row_id
            for item in self._review_resolution_items.values()
            if item.run_id == run_id
            and item.status
            in {
                CsvReviewResolutionItemStatus.ACCEPTED,
                CsvReviewResolutionItemStatus.REJECTED,
            }
            for row_id in (
                item.scope.row_ids if item.scope.row_ids else run.selected_row_ids
            )
        }
        if not _final_resolution_statuses_match_persisted(
            row_statuses,
            run.row_statuses,
            user_decided_row_ids=user_decided_row_ids,
        ):
            raise CsvImportStateError(
                "Final resolution statuses differ from persisted row results"
            )
        now = datetime.now(UTC)
        run = replace(
            run,
            status=CsvReviewResolutionRunStatus.READY,
            stage="ready",
            token_usage=dict(token_usage),
            trajectory=tuple(dict(event) for event in trajectory),
            lease_owner=None,
            lease_expires_at=None,
            heartbeat_at=now,
            error=None,
            updated_at=now,
        )
        self._review_resolution_runs[run_id] = run
        return self._resolution_run_with_items(run)

    async def fail_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        error: str,
        failure_stage: Literal["failed", "transport_failed"] = "failed",
    ) -> CsvReviewResolutionRun:
        run = self._review_resolution_runs.get(run_id)
        if run is None or run.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(run_id)
        if run.status is not CsvReviewResolutionRunStatus.READY:
            now = datetime.now(UTC)
            run = _terminalize_in_memory_review_resolution_run(
                run,
                now=now,
                error=error,
                stage=failure_stage,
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
        now = datetime.now(UTC)
        if _review_resolution_lease_expired(run, now=now):
            run = _terminalize_in_memory_review_resolution_run(
                run,
                now=now,
                error=_STALE_RESOLUTION_ERROR,
                stage="failed",
            )
            self._review_resolution_runs[run_id] = run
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
        now = datetime.now(UTC)
        for candidate_id, candidate in tuple(self._review_resolution_runs.items()):
            if (
                candidate.session_id == session_id
                and candidate.owner_user_id == owner_user_id
                and _review_resolution_lease_expired(candidate, now=now)
            ):
                self._review_resolution_runs[candidate_id] = (
                    _terminalize_in_memory_review_resolution_run(
                        candidate,
                        now=now,
                        error=_STALE_RESOLUTION_ERROR,
                        stage="failed",
                    )
                )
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
                }
                and any(
                    status in {"queued", "working"}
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
        now = datetime.now(UTC)
        for candidate_id, candidate in tuple(self._review_resolution_runs.items()):
            if (
                candidate.session_id == session_id
                and candidate.owner_user_id == owner_user_id
                and _review_resolution_lease_expired(candidate, now=now)
            ):
                self._review_resolution_runs[candidate_id] = (
                    _terminalize_in_memory_review_resolution_run(
                        candidate,
                        now=now,
                        error=_STALE_RESOLUTION_ERROR,
                        stage="failed",
                    )
                )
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
                    current_row = next(
                        (
                            row
                            for row in self._rows.get(session_id, [])
                            if row.id == row_id
                        ),
                        None,
                    )
                    statuses[row_id] = (
                        _current_resolution_status(
                            status,
                            current_row,
                            mapping=session.mapping,
                            account_matches=session.account_matches,
                        )
                        if current_row is not None
                        else status
                    )
                    latest_run_ids[row_id] = run.id
        by_row: dict[UUID, list[CsvReviewResolutionItem]] = {}
        for item in self._review_resolution_items.values():
            if item.session_id != session_id or item.status not in {
                CsvReviewResolutionItemStatus.RESOLVED,
                CsvReviewResolutionItemStatus.NEEDS_USER,
            }:
                continue
            scoped_row_ids = _review_resolution_overlay_row_ids(
                item,
                requested_row_ids=row_ids,
                latest_run_ids=latest_run_ids,
            )
            for row_id in scoped_row_ids:
                current_status = statuses.get(row_id)
                status_is_current = (
                    item.status is CsvReviewResolutionItemStatus.RESOLVED
                    and current_status == "ready"
                ) or (
                    item.status is CsvReviewResolutionItemStatus.NEEDS_USER
                    and current_status == "needs_user"
                )
                if (
                    row_id in row_ids
                    and latest_run_ids.get(row_id) == item.run_id
                    and status_is_current
                ):
                    by_row.setdefault(row_id, []).append(item)
        return statuses, {
            row_id: tuple(sorted(values, key=lambda value: value.created_at))
            for row_id, values in by_row.items()
        }

    async def accept_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, CsvReviewResolutionUpdate, bool]:
        current, units, newly_accepted = self._accept_review_resolution_items_core(
            session_id=session_id,
            item_ids=(item_id,),
            owner_user_id=owner_user_id,
            version=version,
            allow_session_scope=True,
        )
        unit = units[0]
        if unit.status is CsvReviewResolutionBatchUnitStatus.STALE:
            raise CsvImportStateError(_STALE_ACCEPT_ERROR)
        if unit.result is None:
            raise CsvImportStateError(
                unit.detail or "Only resolved review proposals can be accepted"
            )
        return current, unit.result, newly_accepted

    async def accept_review_resolution_items(
        self,
        *,
        session_id: UUID,
        item_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> tuple[CsvImportSession, CsvReviewResolutionBatchReceipt]:
        _validate_review_resolution_batch_request(item_ids, idempotency_key)
        receipt_key = (session_id, owner_user_id, idempotency_key)
        replay = self._review_resolution_batch_receipts.get(receipt_key)
        if replay is not None:
            replayed_item_ids, receipt = replay
            if replayed_item_ids != item_ids:
                raise CsvImportStateError(
                    "Idempotency key was already used for another review selection"
                )
            current = self._sessions.get(session_id)
            if current is None or current.owner_user_id != owner_user_id:
                raise CsvImportNotFoundError(session_id)
            return current, receipt

        before = self._sessions.get(session_id)
        if before is None or before.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        current, units, _newly_accepted = self._accept_review_resolution_items_core(
            session_id=session_id,
            item_ids=item_ids,
            owner_user_id=owner_user_id,
            version=version,
            allow_session_scope=False,
        )
        receipt = CsvReviewResolutionBatchReceipt(
            id=uuid.uuid4(),
            session_id=session_id,
            idempotency_key=idempotency_key,
            requested_item_ids=item_ids,
            before_version=before.version,
            after_version=current.version,
            units=tuple(units),
            created_at=datetime.now(UTC),
        )
        self._review_resolution_batch_receipts[receipt_key] = (
            item_ids,
            receipt,
        )
        return current, receipt

    def _accept_review_resolution_items_core(
        self,
        *,
        session_id: UUID,
        item_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
        allow_session_scope: bool,
    ) -> tuple[
        CsvImportSession,
        tuple[CsvReviewResolutionBatchUnit, ...],
        bool,
    ]:
        current = self._sessions.get(session_id)
        if current is None or current.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        targets: list[CsvReviewResolutionItem] = []
        for item_id in item_ids:
            target = self._review_resolution_items.get(item_id)
            run = self._review_resolution_runs.get(target.run_id) if target else None
            if (
                target is None
                or target.session_id != session_id
                or run is None
                or run.session_id != session_id
                or run.owner_user_id != owner_user_id
            ):
                raise CsvImportNotFoundError(item_id)
            targets.append(target)
        if any(
            target.status is CsvReviewResolutionItemStatus.RESOLVED
            for target in targets
        ):
            current = self._editable_session(
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )

        working_rows = list(self._rows.get(session_id, []))
        working_items = dict(self._review_resolution_items)
        working_runs = dict(self._review_resolution_runs)
        working_session = current
        draft_changed = False
        newly_accepted = False
        units: list[CsvReviewResolutionBatchUnit] = []
        visited: set[tuple[UUID, str]] = set()
        for original_target in targets:
            target = working_items[original_target.id]
            unit_key = target.atomic_group_id or str(target.id)
            identity = (target.run_id, unit_key)
            if identity in visited:
                continue
            visited.add(identity)
            run = working_runs[target.run_id]
            grouped = tuple(
                sorted(
                    (
                        item
                        for item in working_items.values()
                        if item.run_id == target.run_id
                        and (
                            item.id == target.id
                            or (
                                target.atomic_group_id is not None
                                and item.atomic_group_id == target.atomic_group_id
                            )
                        )
                    ),
                    key=lambda item: (item.created_at, str(item.id)),
                )
            )
            if target.status is CsvReviewResolutionItemStatus.ACCEPTED:
                accepted_items = tuple(
                    item
                    for item in grouped
                    if item.status is CsvReviewResolutionItemStatus.ACCEPTED
                )
                affected_row_ids = _review_resolution_affected_row_ids(
                    accepted_items,
                    selected_row_ids=run.selected_row_ids,
                )
                units.append(
                    CsvReviewResolutionBatchUnit(
                        key=unit_key,
                        item_ids=tuple(item.id for item in accepted_items),
                        status=CsvReviewResolutionBatchUnitStatus.ALREADY_ACCEPTED,
                        result=_review_resolution_update(
                            run=run,
                            items=accepted_items,
                            affected_row_ids=affected_row_ids,
                        ),
                    )
                )
                continue
            if target.status is not CsvReviewResolutionItemStatus.RESOLVED:
                units.append(
                    CsvReviewResolutionBatchUnit(
                        key=unit_key,
                        item_ids=tuple(item.id for item in grouped),
                        status=CsvReviewResolutionBatchUnitStatus.NOT_ACTIONABLE,
                        result=None,
                        detail="Only resolved review proposals can be accepted",
                    )
                )
                continue
            if not _review_resolution_run_allows_item_accept(run.status):
                units.append(
                    CsvReviewResolutionBatchUnit(
                        key=unit_key,
                        item_ids=tuple(item.id for item in grouped),
                        status=CsvReviewResolutionBatchUnitStatus.NOT_ACTIONABLE,
                        result=None,
                        detail="Review resolution run is not actionable",
                    )
                )
                continue
            if target.scope.kind == "session" and not allow_session_scope:
                units.append(
                    CsvReviewResolutionBatchUnit(
                        key=unit_key,
                        item_ids=tuple(item.id for item in grouped),
                        status=CsvReviewResolutionBatchUnitStatus.REQUIRES_INDIVIDUAL_ACTION,
                        result=None,
                        detail=(
                            "Session-scoped mapping proposals require individual "
                            "acceptance and reanalysis"
                        ),
                    )
                )
                continue

            selected_items = tuple(
                item
                for item in grouped
                if item.status is CsvReviewResolutionItemStatus.RESOLVED
            )
            previously_accepted_items = tuple(
                item
                for item in working_items.values()
                if item.run_id == run.id
                and item.status is CsvReviewResolutionItemStatus.ACCEPTED
            )
            affected_row_ids = _review_resolution_affected_row_ids(
                selected_items,
                selected_row_ids=run.selected_row_ids,
            )
            rows_by_id = {row.id: row for row in working_rows}
            if not affected_row_ids or not set(affected_row_ids).issubset(rows_by_id):
                raise CsvImportNotFoundError("CSV import row not found")
            presented_rows = {
                row.id: _present_row(
                    row,
                    account_matches=working_session.account_matches,
                    mapping=working_session.mapping,
                )
                for row in working_rows
            }
            target_rows = [presented_rows[row_id] for row_id in affected_row_ids]
            (
                materialized_items,
                next_account_matches,
                next_category_matches,
                materialized_entity_setup,
            ) = _materialize_review_entity_actions_in_memory(
                ledger_id=working_session.ledger_id,
                items=selected_items,
                account_matches=working_session.account_matches,
                category_matches=working_session.category_matches,
                entity_setup=working_session.entity_setup,
            )
            (
                next_target_rows,
                next_mapping,
                next_entity_setup,
                applied_items,
                changed_ids,
                reanalyze,
            ) = _apply_review_resolution_items(
                target_rows,
                materialized_items,
                basis_rows=list(presented_rows.values()),
                session_version=current.version,
                mapping=working_session.mapping,
                entity_setup=materialized_entity_setup,
                account_matches=working_session.account_matches,
                category_matches=working_session.category_matches,
                application_account_matches=next_account_matches,
                previously_accepted_items=previously_accepted_items,
            )
            next_items = _restore_immutable_resolution_actions(
                selected_items,
                applied_items,
            )
            for next_item in next_items:
                working_items[next_item.id] = next_item
            if _resolution_accept_became_stale(selected_items, next_items):
                now = datetime.now(UTC)
                row_statuses = dict(run.row_statuses)
                counts = dict(run.resolution_status_counts)
                for row_id in affected_row_ids:
                    key = str(row_id)
                    counts = _transition_resolution_status_counts(
                        counts,
                        previous=row_statuses.get(key),
                        current="stale",
                    )
                    row_statuses[key] = "stale"
                working_runs[run.id] = replace(
                    run,
                    row_statuses=row_statuses,
                    resolution_status_counts=counts,
                    updated_at=now,
                )
                units.append(
                    CsvReviewResolutionBatchUnit(
                        key=unit_key,
                        item_ids=tuple(item.id for item in next_items),
                        status=CsvReviewResolutionBatchUnitStatus.STALE,
                        result=None,
                        detail=_STALE_ACCEPT_ERROR,
                    )
                )
                continue

            next_target_by_id = {row.id: row for row in next_target_rows}
            working_rows = [next_target_by_id.get(row.id, row) for row in working_rows]
            row_statuses = dict(run.row_statuses)
            counts = dict(run.resolution_status_counts)
            for row_id in affected_row_ids:
                row_items = (
                    item
                    for item in working_items.values()
                    if item.run_id == run.id
                    and _review_resolution_item_applies_to_row(item, row_id)
                )
                next_status = _applied_row_resolution_status(
                    next_target_by_id[row_id],
                    row_items,
                    mapping=next_mapping,
                    account_matches=next_account_matches,
                )
                key = str(row_id)
                counts = _transition_resolution_status_counts(
                    counts,
                    previous=row_statuses.get(key),
                    current=next_status,
                )
                row_statuses[key] = next_status
            run = replace(
                run,
                row_statuses=row_statuses,
                resolution_status_counts=counts,
                updated_at=max(item.updated_at for item in next_items),
            )
            working_runs[run.id] = run
            unit_changed = bool(
                changed_ids
                or next_mapping != working_session.mapping
                or next_entity_setup != working_session.entity_setup
                or next_account_matches != working_session.account_matches
                or next_category_matches != working_session.category_matches
                or reanalyze
            )
            draft_changed = draft_changed or unit_changed
            working_session = replace(
                working_session,
                mapping=next_mapping,
                entity_setup=next_entity_setup,
                account_matches=next_account_matches,
                category_matches=next_category_matches,
            )
            newly_accepted = True
            units.append(
                CsvReviewResolutionBatchUnit(
                    key=unit_key,
                    item_ids=tuple(item.id for item in next_items),
                    status=CsvReviewResolutionBatchUnitStatus.ACCEPTED,
                    result=_review_resolution_update(
                        run=run,
                        items=next_items,
                        affected_row_ids=affected_row_ids,
                    ),
                )
            )

        self._review_resolution_items = working_items
        self._review_resolution_runs = working_runs
        if draft_changed:
            self._rows[session_id] = working_rows
            working_session = _apply_review_session_state(
                working_session,
                working_rows,
            )
            self._sessions[session_id] = working_session
        return working_session, tuple(units), newly_accepted

    async def reject_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionUpdate:
        item = self._review_resolution_items.get(item_id)
        run = self._review_resolution_runs.get(item.run_id) if item else None
        if (
            item is None
            or run is None
            or item.session_id != session_id
            or run.owner_user_id != owner_user_id
        ):
            raise CsvImportNotFoundError(item_id)
        if item.status not in {
            CsvReviewResolutionItemStatus.RESOLVED,
            CsvReviewResolutionItemStatus.REJECTED,
        }:
            raise CsvImportStateError(
                "Only unresolved review proposals can be rejected"
            )
        if item.status is CsvReviewResolutionItemStatus.RESOLVED:
            now = datetime.now(UTC)
            rejected_items = tuple(
                candidate
                for candidate in self._review_resolution_items.values()
                if candidate.run_id == item.run_id
                and candidate.status is CsvReviewResolutionItemStatus.RESOLVED
                and (
                    candidate.id == item.id
                    or (
                        item.atomic_group_id is not None
                        and candidate.atomic_group_id == item.atomic_group_id
                    )
                )
            )
            affected_row_ids: set[UUID] = set()
            for rejected_item in rejected_items:
                updated_item = replace(
                    rejected_item,
                    status=CsvReviewResolutionItemStatus.REJECTED,
                    updated_at=now,
                )
                self._review_resolution_items[updated_item.id] = updated_item
                if updated_item.id == item_id:
                    item = updated_item
                affected_row_ids.update(
                    updated_item.scope.row_ids
                    if updated_item.scope.row_ids
                    else run.selected_row_ids
                )
            row_statuses = dict(run.row_statuses)
            counts = dict(run.resolution_status_counts)
            for row_id in affected_row_ids:
                has_remaining = any(
                    candidate.run_id == item.run_id
                    and candidate.status is CsvReviewResolutionItemStatus.RESOLVED
                    and (
                        row_id in candidate.scope.row_ids
                        or candidate.scope.kind == "session"
                    )
                    for candidate in self._review_resolution_items.values()
                )
                if has_remaining:
                    continue
                key = str(row_id)
                counts = _transition_resolution_status_counts(
                    counts,
                    previous=row_statuses.get(key),
                    current="needs_user",
                )
                row_statuses[key] = "needs_user"
            self._review_resolution_runs[run.id] = replace(
                run,
                row_statuses=row_statuses,
                resolution_status_counts=counts,
                updated_at=now,
            )
        run = self._review_resolution_runs[run.id]
        item = self._review_resolution_items[item_id]
        rejected_items = tuple(
            sorted(
                (
                    candidate
                    for candidate in self._review_resolution_items.values()
                    if candidate.run_id == run.id
                    and candidate.status is CsvReviewResolutionItemStatus.REJECTED
                    and (
                        candidate.id == item.id
                        or (
                            item.atomic_group_id is not None
                            and candidate.atomic_group_id == item.atomic_group_id
                        )
                    )
                ),
                key=lambda value: (value.created_at, str(value.id)),
            )
        )
        affected_set = {
            row_id
            for rejected_item in rejected_items
            for row_id in (
                rejected_item.scope.row_ids
                if rejected_item.scope.row_ids
                else run.selected_row_ids
            )
        }
        affected_row_ids = tuple(
            row_id for row_id in run.selected_row_ids if row_id in affected_set
        )
        return CsvReviewResolutionUpdate(
            run_id=run.id,
            session_id=run.session_id,
            affected_row_ids=affected_row_ids,
            items=rejected_items,
            row_statuses={
                str(row_id): run.row_statuses[str(row_id)]
                for row_id in affected_row_ids
            },
            resolution_status_counts=dict(run.resolution_status_counts),
            provider=run.provider,
            model=run.model,
            persisted_at=max(item.updated_at for item in rejected_items),
        )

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
                or run.lease_expires_at is None
                or run.lease_expires_at > datetime.now(UTC)
            ):
                continue
            now = datetime.now(tz=run.updated_at.tzinfo)
            self._review_resolution_runs[run_id] = (
                _terminalize_in_memory_review_resolution_run(
                    run,
                    now=now,
                    error=_STALE_RESOLUTION_ERROR,
                    stage="failed",
                )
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
            apply_row_review_action(
                row,
                SetDispositionAction(
                    kind="set_disposition", decision=decisions[row.id]
                ),
                account_matches=current.account_matches,
                mapping=current.mapping,
                origin="user",
            )
            if row.id in decisions
            else row
            for row in rows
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
        action = SetCurrencyAction(kind="set_currency", currency=currency)
        next_rows = [
            apply_row_review_action(
                row,
                action,
                account_matches=current.account_matches,
                mapping=current.mapping,
                origin="user",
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
        settled_amount: Decimal,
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
        action = SetSettlementAction(
            kind="set_settlement",
            settled_amount=Decimal(str(settled_amount)),
            settled_currency=settled_currency,
            confirmed=True,
        )
        next_rows = [
            apply_row_review_action(
                row,
                action,
                account_matches=current.account_matches,
                mapping=current.mapping,
                origin="user",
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
        action = ClassifyRowAction(
            kind="classify_row", transaction_type=transaction_type
        )
        next_rows = [
            apply_row_review_action(
                row,
                action,
                account_matches=current.account_matches,
                mapping=current.mapping,
                origin="user",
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
            match_ids = (
                (match_transaction_id,)
                if match_transaction_id is not None
                else tuple(
                    str(match.get("transaction_id") or "")
                    for match in (row.duplicate or {}).get("matches", [])
                    if isinstance(match, Mapping)
                    and str(match.get("transaction_id") or "")
                )
            )
            if not match_ids:
                if match_transaction_id is None:
                    next_rows.append(row)
                    continue
                raise CsvImportStateError("Duplicate candidate changed before review")
            updated_row = row
            for match_id in match_ids:
                updated_row = apply_row_review_action(
                    updated_row,
                    DecideDuplicateAction(
                        kind="decide_duplicate",
                        match_transaction_id=match_id,
                        decision=decision,
                    ),
                    account_matches=current.account_matches,
                    mapping=current.mapping,
                    origin="user",
                )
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
            next_rows.append(
                assign_row_entity(
                    row,
                    field=field,
                    entity=entity,
                    account_matches=current.account_matches,
                    mapping=current.mapping,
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
                    accounts_confirmed_at=datetime.now(UTC).isoformat(),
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
                children = list(node.get("children") or [])
                if not children:
                    for source_value in node.get("source_values") or []:
                        text = str(source_value).strip().casefold()
                        if text:
                            resolutions[f"sv:{text}"] = resolution
                walk(children, path)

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
                    categories_confirmed_at=datetime.now(UTC).isoformat(),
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
        classification: RecurringClassification,
        details: dict[str, Any],
        confirmed_fields: list[RecurringReviewField],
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
            projection = apply_review_action(
                rows=rows,
                mapping=current.mapping,
                entity_setup=current.entity_setup,
                action=build_review_recurring_action(
                    candidate_id=candidate_id,
                    classification=classification,
                    details=details,
                    confirmed_fields=confirmed_fields,
                ),
                account_matches=current.account_matches,
            )
        except ValueError as exc:
            raise CsvImportStateError(str(exc)) from exc
        updated = _apply_review_session_state(
            replace(
                current,
                mapping=projection.mapping,
                entity_setup=projection.entity_setup,
            ),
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
        projection = apply_review_action(
            rows=self._rows.get(session_id, ()),
            mapping=current.mapping,
            entity_setup=current.entity_setup,
            action=UpdateMappingAction(
                kind="update_mapping", mapping=dict(mapping), reanalyze=True
            ),
            account_matches=current.account_matches,
        )
        updated = replace(
            current,
            status=CsvImportStatus.NEEDS_INPUT,
            version=current.version + 1,
            mapping=projection.mapping,
            entity_setup=projection.entity_setup,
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
            capability_id=row.capability_id,
            scope=ReviewScope.model_validate(row.scope, strict=False),
            action=(
                parse_csv_review_action(row.action) if row.action is not None else None
            ),
            required_input=(
                ReviewRequiredInput.model_validate(
                    row.required_input,
                    strict=False,
                )
                if row.required_input is not None
                else None
            ),
            source=row.source,
            confidence=float(row.confidence) if row.confidence is not None else None,
            evidence=row.evidence,
            basis=ReviewBasis(
                fingerprint=row.basis_fingerprint,
                snapshot=dict(row.basis_snapshot or {}),
            ),
            contract_version=row.contract_version,
            idempotency_key=row.idempotency_key,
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
            capability_id=item.capability_id,
            scope=item.scope.model_dump(mode="json"),
            action=(
                dump_csv_review_action(item.action) if item.action is not None else None
            ),
            required_input=(
                item.required_input.model_dump(mode="json")
                if item.required_input is not None
                else None
            ),
            source=item.source,
            confidence=item.confidence,
            evidence=item.evidence,
            basis_fingerprint=item.basis.fingerprint,
            basis_snapshot=dict(item.basis.snapshot),
            contract_version=item.contract_version,
            idempotency_key=item.idempotency_key,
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
            provider_mode=row.provider_mode,
            stage=row.stage,
            lease_owner=row.lease_owner,
            lease_expires_at=row.lease_expires_at,
            heartbeat_at=row.heartbeat_at,
            resolution_status_counts={
                str(key): int(value)
                for key, value in (row.resolution_status_counts or {}).items()
            },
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
            await _heal_database_current_resolution_statuses(
                db,
                session_row=session_row,
            )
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
            if decision is not None:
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
        provider_mode: str,
        prompt_version: str,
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
            provider_mode=provider_mode,
            prompt_version=prompt_version,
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
                ready_has_usable_outcome = False
                if candidate.status == CsvReviewResolutionRunStatus.READY.value:
                    ready_has_usable_outcome = (
                        await db.scalar(
                            select(CsvReviewResolutionItemModel.id)
                            .where(
                                CsvReviewResolutionItemModel.run_id == candidate.id,
                                CsvReviewResolutionItemModel.status.in_(
                                    (
                                        CsvReviewResolutionItemStatus.RESOLVED.value,
                                        CsvReviewResolutionItemStatus.NEEDS_USER.value,
                                    )
                                ),
                            )
                            .limit(1)
                        )
                        is not None
                    )
                active_lease_is_reusable = (
                    candidate.status
                    in {
                        CsvReviewResolutionRunStatus.QUEUED.value,
                        CsvReviewResolutionRunStatus.WORKING.value,
                    }
                    and candidate.lease_expires_at is not None
                    and candidate.lease_expires_at > datetime.now(UTC)
                )
                reusable = (
                    candidate_statuses
                    and all(status != "unprocessed" for status in candidate_statuses)
                    and (ready_has_usable_outcome or active_lease_is_reusable)
                )
                if reusable:
                    return CsvReviewResolutionDispatchClaim(
                        await self._loaded_resolution_run(db, candidate),
                        should_dispatch=False,
                    )
                now = datetime.now(UTC)
                await _terminalize_database_review_resolution_run(
                    db,
                    run_row=candidate,
                    now=now,
                    error="The prior resolution can no longer be resumed.",
                    stage="failed",
                )

            unresolved_item_rows = list(
                (
                    await db.execute(
                        select(CsvReviewResolutionItemModel)
                        .where(
                            CsvReviewResolutionItemModel.session_id == session_id,
                            CsvReviewResolutionItemModel.status
                            == CsvReviewResolutionItemStatus.RESOLVED.value,
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            for unresolved_item_row in unresolved_item_rows:
                scope = ReviewScope.model_validate(
                    unresolved_item_row.scope,
                    strict=False,
                )
                if scope.kind == "session" or set(scope.row_ids) & set(ordered_ids):
                    unresolved_item_row.status = (
                        CsvReviewResolutionItemStatus.STALE.value
                    )
            run_id = uuid.uuid4()
            now = datetime.now(UTC)
            run_row = CsvReviewResolutionRunModel(
                id=run_id,
                session_id=session_id,
                owner_user_id=owner_user_id,
                base_session_version=version,
                selection_hash=selection_hash,
                status=CsvReviewResolutionRunStatus.QUEUED.value,
                provider=provider,
                model=model,
                provider_mode=provider_mode,
                stage="queued",
                prompt_version=prompt_version,
                token_usage={},
                task_id=str(run_id),
                lease_owner=None,
                lease_expires_at=now + _REVIEW_RESOLUTION_LEASE_DURATION,
                heartbeat_at=now,
                resolution_status_counts={},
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
            run_row.resolution_status_counts = await _database_resolution_status_counts(
                db,
                session_id=session_id,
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
        lease_owner: str,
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
            now = datetime.now(UTC)
            if _review_resolution_lease_expired(row, now=now):
                await _terminalize_database_review_resolution_run(
                    db,
                    run_row=row,
                    now=now,
                    error=_STALE_RESOLUTION_ERROR,
                    stage="failed",
                )
                await db.commit()
                raise CsvReviewResolutionLeaseConflict(
                    "Review resolution lease expired before delivery started"
                )
            if row.status == CsvReviewResolutionRunStatus.QUEUED.value:
                row.status = CsvReviewResolutionRunStatus.WORKING.value
                row.stage = "model"
                row.lease_owner = lease_owner
                row.heartbeat_at = now
                row.lease_expires_at = now + _REVIEW_RESOLUTION_LEASE_DURATION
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
            elif (
                row.status != CsvReviewResolutionRunStatus.WORKING.value
                or row.lease_owner != lease_owner
            ):
                raise CsvReviewResolutionLeaseConflict(
                    "Review resolution is already owned by another delivery"
                )
            return await self._loaded_resolution_run(db, row)

    async def heartbeat_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        lease_owner: str,
    ) -> datetime:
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
            now = datetime.now(UTC)
            if _review_resolution_lease_expired(row, now=now):
                await _terminalize_database_review_resolution_run(
                    db,
                    run_row=row,
                    now=now,
                    error=_STALE_RESOLUTION_ERROR,
                    stage="failed",
                )
                await db.commit()
                raise CsvReviewResolutionLeaseConflict(
                    "Review resolution lease expired before heartbeat"
                )
            if row.lease_owner != lease_owner:
                raise CsvImportStateError("Review resolution lease owner mismatch")
            if row.status != CsvReviewResolutionRunStatus.WORKING.value:
                raise CsvImportStateError(
                    "Only working review resolutions can heartbeat"
                )
            lease_expires_at = now + _REVIEW_RESOLUTION_LEASE_DURATION
            row.heartbeat_at = now
            row.lease_expires_at = lease_expires_at
            row.updated_at = now
            await db.flush()
            return lease_expires_at

    async def record_review_resolution_result(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        affected_row_ids: tuple[UUID, ...],
        items: tuple[CsvReviewResolutionItem, ...],
        row_statuses: dict[str, str],
    ) -> CsvReviewResolutionUpdate:
        affected = tuple(dict.fromkeys(affected_row_ids))
        if not affected or len(affected) != len(affected_row_ids):
            raise CsvImportStateError("Resolution results need distinct affected rows")
        if set(row_statuses) != {str(row_id) for row_id in affected}:
            raise CsvImportStateError(
                "Resolution result statuses do not match its rows"
            )
        if any(
            status not in _COMPLETED_RESOLUTION_ROW_STATUSES
            for status in row_statuses.values()
        ):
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
            resolution_rows = list(
                (
                    await db.execute(
                        select(CsvReviewResolutionRowModel)
                        .where(
                            CsvReviewResolutionRowModel.run_id == run_id,
                            CsvReviewResolutionRowModel.row_id.in_(affected),
                        )
                        .order_by(CsvReviewResolutionRowModel.row_id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if {row.row_id for row in resolution_rows} != set(affected):
                raise CsvImportStateError("Review resolution rows are outside this run")
            for item in items:
                scoped_row_ids = set(item.scope.row_ids)
                if (
                    item.run_id != run_id
                    or item.session_id != run_row.session_id
                    or (item.row_id is not None and item.row_id not in affected)
                    or not scoped_row_ids.issubset(affected)
                    or (item.scope.kind != "session" and not scoped_row_ids)
                    or (
                        item.scope.kind == "session"
                        and (item.row_id is not None or scoped_row_ids)
                    )
                ):
                    raise CsvImportStateError(
                        "Review resolution item is outside this result"
                    )
            idempotency_keys = tuple(item.idempotency_key for item in items)
            existing_item_rows = (
                list(
                    (
                        await db.execute(
                            select(CsvReviewResolutionItemModel)
                            .where(
                                CsvReviewResolutionItemModel.run_id == run_id,
                                CsvReviewResolutionItemModel.idempotency_key.in_(
                                    idempotency_keys
                                ),
                            )
                            .with_for_update()
                        )
                    )
                    .scalars()
                    .all()
                )
                if idempotency_keys
                else []
            )
            existing_by_key = {row.idempotency_key: row for row in existing_item_rows}
            incoming_by_key = {item.idempotency_key: item for item in items}
            if len(incoming_by_key) != len(items):
                raise CsvImportStateError(
                    "Resolution result contains duplicate idempotency keys"
                )
            for key, existing_row in existing_by_key.items():
                existing = self._resolution_item_to_domain(existing_row)
                if not _same_review_resolution_outcome(existing, incoming_by_key[key]):
                    raise CsvImportStateError(
                        "Review resolution idempotency key changed its outcome"
                    )
            db.add_all(
                [
                    self._resolution_item_to_model(
                        item,
                        owner_user_id=owner_user_id,
                    )
                    for item in items
                    if item.idempotency_key not in existing_by_key
                ]
            )
            counts = dict(run_row.resolution_status_counts or {})
            for resolution_row in resolution_rows:
                next_status = row_statuses[str(resolution_row.row_id)]
                counts = _transition_resolution_status_counts(
                    counts,
                    previous=resolution_row.status,
                    current=next_status,
                )
                resolution_row.status = next_status
            import_rows = list(
                (
                    await db.execute(
                        select(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.ai_resolution_run_id == run_id,
                            CsvImportRowModel.id.in_(affected),
                        )
                        .order_by(CsvImportRowModel.id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if {row.id for row in import_rows} != set(affected):
                raise CsvImportStateError(
                    "Resolution row overlay no longer owns this run"
                )
            for import_row in import_rows:
                import_row.ai_resolution_status = row_statuses[str(import_row.id)]
            persisted_at = datetime.now(UTC)
            run_row.heartbeat_at = persisted_at
            run_row.lease_expires_at = persisted_at + _REVIEW_RESOLUTION_LEASE_DURATION
            run_row.updated_at = persisted_at
            await db.flush()
            run_row.resolution_status_counts = counts
            await db.flush()
            persisted_rows = (
                list(
                    (
                        await db.execute(
                            select(CsvReviewResolutionItemModel)
                            .where(
                                CsvReviewResolutionItemModel.run_id == run_id,
                                CsvReviewResolutionItemModel.idempotency_key.in_(
                                    idempotency_keys
                                ),
                            )
                            .order_by(CsvReviewResolutionItemModel.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                if idempotency_keys
                else []
            )
            return CsvReviewResolutionUpdate(
                run_id=run_row.id,
                session_id=run_row.session_id,
                affected_row_ids=affected,
                items=tuple(
                    self._resolution_item_to_domain(item) for item in persisted_rows
                ),
                row_statuses={
                    str(row_id): row_statuses[str(row_id)] for row_id in affected
                },
                resolution_status_counts=counts,
                provider=run_row.provider,
                model=run_row.model,
                persisted_at=persisted_at,
            )

    async def complete_review_resolution_run(
        self,
        *,
        run_id: UUID,
        owner_user_id: str,
        row_statuses: dict[str, str],
        token_usage: dict[str, int],
        trajectory: tuple[dict[str, Any], ...] = (),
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
            persisted_statuses = {
                str(value.row_id): value.status for value in run_row_models
            }
            decision_item_rows = (
                (
                    await db.execute(
                        select(CsvReviewResolutionItemModel).where(
                            CsvReviewResolutionItemModel.run_id == run_id,
                            CsvReviewResolutionItemModel.status.in_(
                                (
                                    CsvReviewResolutionItemStatus.ACCEPTED.value,
                                    CsvReviewResolutionItemStatus.REJECTED.value,
                                )
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            user_decided_row_ids = {
                row_id
                for item_row in decision_item_rows
                for row_id in (
                    self._resolution_item_to_domain(item_row).scope.row_ids
                    or tuple(selected_ids)
                )
            }
            if not _final_resolution_statuses_match_persisted(
                row_statuses,
                persisted_statuses,
                user_decided_row_ids=user_decided_row_ids,
            ):
                raise CsvImportStateError(
                    "Final resolution statuses differ from persisted row results"
                )
            now = datetime.now(UTC)
            row.status = CsvReviewResolutionRunStatus.READY.value
            row.stage = "ready"
            row.token_usage = dict(token_usage)
            row.trajectory = [dict(event) for event in trajectory]
            row.lease_owner = None
            row.lease_expires_at = None
            row.heartbeat_at = now
            row.error = None
            row.resolution_status_counts = await _database_resolution_status_counts(
                db,
                session_id=row.session_id,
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
        failure_stage: Literal["failed", "transport_failed"] = "failed",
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
                now = datetime.now(UTC)
                await _terminalize_database_review_resolution_run(
                    db,
                    run_row=row,
                    now=now,
                    error=error,
                    stage=failure_stage,
                )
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
                select(CsvReviewResolutionRunModel)
                .where(
                    CsvReviewResolutionRunModel.id == run_id,
                    CsvReviewResolutionRunModel.session_id == session_id,
                    CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if row is None:
                return None
            now = datetime.now(UTC)
            if _review_resolution_lease_expired(row, now=now):
                await _terminalize_database_review_resolution_run(
                    db,
                    run_row=row,
                    now=now,
                    error=_STALE_RESOLUTION_ERROR,
                    stage="failed",
                )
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
                    CsvReviewResolutionRowModel.status.in_(["queued", "working"]),
                )
                .exists()
            )
            rows = list(
                (
                    await db.execute(
                        select(CsvReviewResolutionRunModel)
                        .where(
                            CsvReviewResolutionRunModel.session_id == session_id,
                            CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                            CsvReviewResolutionRunModel.base_session_version
                            == session_version,
                            CsvReviewResolutionRunModel.status.in_(
                                [
                                    CsvReviewResolutionRunStatus.QUEUED.value,
                                    CsvReviewResolutionRunStatus.WORKING.value,
                                ]
                            ),
                            active_row_exists,
                        )
                        .order_by(CsvReviewResolutionRunModel.created_at.desc())
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            now = datetime.now(UTC)
            for row in rows:
                if _review_resolution_lease_expired(row, now=now):
                    await _terminalize_database_review_resolution_run(
                        db,
                        run_row=row,
                        now=now,
                        error=_STALE_RESOLUTION_ERROR,
                        stage="failed",
                    )
                    continue
                return await self._loaded_resolution_run(db, row)
            return None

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
            session_row = await db.scalar(
                select(CsvImportSessionModel).where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
            )
            if session_row is None:
                raise CsvImportNotFoundError(session_id)
            await _heal_database_current_resolution_statuses(
                db,
                session_row=session_row,
                row_ids=row_ids,
            )
            active_runs = list(
                (
                    await db.execute(
                        select(CsvReviewResolutionRunModel)
                        .where(
                            CsvReviewResolutionRunModel.session_id == session_id,
                            CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                            CsvReviewResolutionRunModel.status.in_(
                                (
                                    CsvReviewResolutionRunStatus.QUEUED.value,
                                    CsvReviewResolutionRunStatus.WORKING.value,
                                )
                            ),
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            now = datetime.now(UTC)
            for active_run in active_runs:
                if _review_resolution_lease_expired(active_run, now=now):
                    await _terminalize_database_review_resolution_run(
                        db,
                        run_row=active_run,
                        now=now,
                        error=_STALE_RESOLUTION_ERROR,
                        stage="failed",
                    )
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
                            CsvReviewResolutionItemModel.run_id.in_(
                                tuple(set(latest_run_ids.values()))
                            ),
                            CsvReviewResolutionItemModel.status.in_(
                                (
                                    CsvReviewResolutionItemStatus.RESOLVED.value,
                                    CsvReviewResolutionItemStatus.NEEDS_USER.value,
                                )
                            ),
                        )
                        .order_by(CsvReviewResolutionItemModel.created_at)
                    )
                )
                .scalars()
                .all()
            )
            by_row: dict[UUID, list[CsvReviewResolutionItem]] = {}
            for item_row in item_rows:
                item = self._resolution_item_to_domain(item_row)
                scoped_row_ids = _review_resolution_overlay_row_ids(
                    item,
                    requested_row_ids=row_ids,
                    latest_run_ids=latest_run_ids,
                )
                for row_id in scoped_row_ids:
                    current_status = statuses.get(row_id)
                    status_is_current = (
                        item.status is CsvReviewResolutionItemStatus.RESOLVED
                        and current_status == "ready"
                    ) or (
                        item.status is CsvReviewResolutionItemStatus.NEEDS_USER
                        and current_status == "needs_user"
                    )
                    if (
                        row_id in row_ids
                        and latest_run_ids.get(row_id) == item.run_id
                        and status_is_current
                    ):
                        by_row.setdefault(row_id, []).append(item)
            return statuses, {
                row_id: tuple(values) for row_id, values in by_row.items()
            }

    async def _batch_receipt_to_domain(
        self,
        db: Any,
        row: CsvReviewResolutionBatchReceiptModel,
    ) -> CsvReviewResolutionBatchReceipt:
        units: list[CsvReviewResolutionBatchUnit] = []
        for raw_unit in row.units:
            raw_result = raw_unit.get("result")
            result: CsvReviewResolutionUpdate | None = None
            if raw_result is not None:
                result_item_ids = tuple(UUID(value) for value in raw_result["item_ids"])
                item_rows = list(
                    (
                        await db.execute(
                            select(CsvReviewResolutionItemModel)
                            .where(
                                CsvReviewResolutionItemModel.session_id
                                == row.session_id,
                                CsvReviewResolutionItemModel.owner_user_id
                                == row.owner_user_id,
                                CsvReviewResolutionItemModel.id.in_(result_item_ids),
                            )
                            .order_by(
                                CsvReviewResolutionItemModel.created_at,
                                CsvReviewResolutionItemModel.id,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if len(item_rows) != len(result_item_ids):
                    raise CsvImportStateError(
                        "Persisted review batch receipt is incomplete"
                    )
                result = CsvReviewResolutionUpdate(
                    run_id=UUID(str(raw_result["run_id"])),
                    session_id=UUID(str(raw_result["session_id"])),
                    affected_row_ids=tuple(
                        UUID(value) for value in raw_result["affected_row_ids"]
                    ),
                    items=tuple(
                        self._resolution_item_to_domain(item_row)
                        for item_row in item_rows
                    ),
                    row_statuses={
                        str(key): str(value)
                        for key, value in raw_result["row_statuses"].items()
                    },
                    resolution_status_counts={
                        str(key): int(value)
                        for key, value in raw_result["resolution_status_counts"].items()
                    },
                    provider=str(raw_result["provider"]),
                    model=str(raw_result["model"]),
                    persisted_at=datetime.fromisoformat(
                        str(raw_result["persisted_at"])
                    ),
                )
            units.append(
                CsvReviewResolutionBatchUnit(
                    key=str(raw_unit["key"]),
                    item_ids=tuple(UUID(value) for value in raw_unit["item_ids"]),
                    status=CsvReviewResolutionBatchUnitStatus(str(raw_unit["status"])),
                    result=result,
                    detail=(
                        str(raw_unit["detail"])
                        if raw_unit.get("detail") is not None
                        else None
                    ),
                )
            )
        return CsvReviewResolutionBatchReceipt(
            id=row.id,
            session_id=row.session_id,
            idempotency_key=row.idempotency_key,
            requested_item_ids=tuple(UUID(value) for value in row.requested_item_ids),
            before_version=row.before_version,
            after_version=row.after_version,
            units=tuple(units),
            created_at=row.created_at,
        )

    @staticmethod
    def _batch_receipt_units_to_json(
        units: Sequence[CsvReviewResolutionBatchUnit],
    ) -> list[dict[str, Any]]:
        return [
            {
                "key": unit.key,
                "item_ids": [str(item_id) for item_id in unit.item_ids],
                "status": unit.status.value,
                "detail": unit.detail,
                "result": (
                    {
                        "run_id": str(unit.result.run_id),
                        "session_id": str(unit.result.session_id),
                        "affected_row_ids": [
                            str(row_id) for row_id in unit.result.affected_row_ids
                        ],
                        "item_ids": [str(item.id) for item in unit.result.items],
                        "row_statuses": dict(unit.result.row_statuses),
                        "resolution_status_counts": dict(
                            unit.result.resolution_status_counts
                        ),
                        "provider": unit.result.provider,
                        "model": unit.result.model,
                        "persisted_at": unit.result.persisted_at.isoformat(),
                    }
                    if unit.result is not None
                    else None
                ),
            }
            for unit in units
        ]

    async def _accept_review_resolution_items_database_core(
        self,
        *,
        db: Any,
        session_id: UUID,
        item_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
        allow_session_scope: bool,
        locked_session: CsvImportSessionModel | None = None,
    ) -> tuple[
        CsvImportSessionModel,
        tuple[CsvReviewResolutionBatchUnit, ...],
        bool,
    ]:
        session_row = locked_session
        if session_row is None:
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
        if session_row.id != session_id or session_row.owner_user_id != owner_user_id:
            raise CsvImportNotFoundError(session_id)
        target_rows = list(
            (
                await db.execute(
                    select(CsvReviewResolutionItemModel)
                    .where(
                        CsvReviewResolutionItemModel.id.in_(item_ids),
                        CsvReviewResolutionItemModel.session_id == session_id,
                        CsvReviewResolutionItemModel.owner_user_id == owner_user_id,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        targets_by_id = {row.id: row for row in target_rows}
        if len(targets_by_id) != len(item_ids):
            missing = next(
                item_id for item_id in item_ids if item_id not in targets_by_id
            )
            raise CsvImportNotFoundError(missing)
        ordered_targets = tuple(targets_by_id[item_id] for item_id in item_ids)
        run_ids = {row.run_id for row in ordered_targets}
        run_rows = list(
            (
                await db.execute(
                    select(CsvReviewResolutionRunModel)
                    .where(
                        CsvReviewResolutionRunModel.id.in_(run_ids),
                        CsvReviewResolutionRunModel.session_id == session_id,
                        CsvReviewResolutionRunModel.owner_user_id == owner_user_id,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        runs_by_id = {row.id: row for row in run_rows}
        if len(runs_by_id) != len(run_ids):
            missing = next(run_id for run_id in run_ids if run_id not in runs_by_id)
            raise CsvImportNotFoundError(missing)
        if any(
            row.status == CsvReviewResolutionItemStatus.RESOLVED.value
            for row in ordered_targets
        ):
            self._validate_editable_session_row(session_row, version=version)

        unit_conditions = []
        for target_row in ordered_targets:
            if target_row.atomic_group_id is None:
                unit_conditions.append(CsvReviewResolutionItemModel.id == target_row.id)
            else:
                unit_conditions.append(
                    (CsvReviewResolutionItemModel.run_id == target_row.run_id)
                    & (
                        CsvReviewResolutionItemModel.atomic_group_id
                        == target_row.atomic_group_id
                    )
                )
        grouped_rows = list(
            (
                await db.execute(
                    select(CsvReviewResolutionItemModel)
                    .where(or_(*unit_conditions))
                    .order_by(
                        CsvReviewResolutionItemModel.created_at,
                        CsvReviewResolutionItemModel.id,
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        rows_by_unit: dict[tuple[UUID, str], list[CsvReviewResolutionItemModel]] = {}
        for row in grouped_rows:
            key = row.atomic_group_id or str(row.id)
            rows_by_unit.setdefault((row.run_id, key), []).append(row)

        base_version = session_row.version
        units: list[CsvReviewResolutionBatchUnit] = []
        visited: set[tuple[UUID, str]] = set()
        draft_changed = False
        newly_accepted = False
        for target_row in ordered_targets:
            key = target_row.atomic_group_id or str(target_row.id)
            identity = (target_row.run_id, key)
            if identity in visited:
                continue
            visited.add(identity)
            (
                unit,
                unit_changed,
                unit_accepted,
            ) = await self._accept_review_resolution_database_unit(
                db=db,
                session_row=session_row,
                target_row=target_row,
                run_row=runs_by_id[target_row.run_id],
                grouped_rows=tuple(rows_by_unit[identity]),
                base_version=base_version,
                allow_session_scope=allow_session_scope,
            )
            units.append(unit)
            draft_changed = draft_changed or unit_changed
            newly_accepted = newly_accepted or unit_accepted
        if draft_changed:
            session_row.version = base_version + 1
        await db.flush()
        await db.refresh(session_row)
        return session_row, tuple(units), newly_accepted

    async def _accept_review_resolution_database_unit(
        self,
        *,
        db: Any,
        session_row: CsvImportSessionModel,
        target_row: CsvReviewResolutionItemModel,
        run_row: CsvReviewResolutionRunModel,
        grouped_rows: tuple[CsvReviewResolutionItemModel, ...],
        base_version: int,
        allow_session_scope: bool,
    ) -> tuple[CsvReviewResolutionBatchUnit, bool, bool]:
        unit_key = target_row.atomic_group_id or str(target_row.id)
        grouped_items = tuple(
            self._resolution_item_to_domain(row) for row in grouped_rows
        )
        target = next(item for item in grouped_items if item.id == target_row.id)
        if target.status is CsvReviewResolutionItemStatus.ACCEPTED:
            accepted_items = tuple(
                item
                for item in grouped_items
                if item.status is CsvReviewResolutionItemStatus.ACCEPTED
            )
            (
                run,
                affected_row_ids,
                _resolution_rows,
            ) = await self._database_review_accept_run_context(
                db=db,
                run_row=run_row,
                items=accepted_items,
                lock=False,
            )
            return (
                CsvReviewResolutionBatchUnit(
                    key=unit_key,
                    item_ids=tuple(item.id for item in accepted_items),
                    status=CsvReviewResolutionBatchUnitStatus.ALREADY_ACCEPTED,
                    result=_review_resolution_update(
                        run=run,
                        items=accepted_items,
                        affected_row_ids=affected_row_ids,
                    ),
                ),
                False,
                False,
            )
        if target.status is not CsvReviewResolutionItemStatus.RESOLVED:
            return (
                CsvReviewResolutionBatchUnit(
                    key=unit_key,
                    item_ids=tuple(item.id for item in grouped_items),
                    status=CsvReviewResolutionBatchUnitStatus.NOT_ACTIONABLE,
                    result=None,
                    detail="Only resolved review proposals can be accepted",
                ),
                False,
                False,
            )
        if not _review_resolution_run_allows_item_accept(run_row.status):
            return (
                CsvReviewResolutionBatchUnit(
                    key=unit_key,
                    item_ids=tuple(item.id for item in grouped_items),
                    status=CsvReviewResolutionBatchUnitStatus.NOT_ACTIONABLE,
                    result=None,
                    detail="Review resolution run is not actionable",
                ),
                False,
                False,
            )
        if target.scope.kind == "session" and not allow_session_scope:
            return (
                CsvReviewResolutionBatchUnit(
                    key=unit_key,
                    item_ids=tuple(item.id for item in grouped_items),
                    status=CsvReviewResolutionBatchUnitStatus.REQUIRES_INDIVIDUAL_ACTION,
                    result=None,
                    detail=(
                        "Session-scoped mapping proposals require individual "
                        "acceptance and reanalysis"
                    ),
                ),
                False,
                False,
            )

        selected_item_rows = tuple(
            row
            for row in grouped_rows
            if row.status == CsvReviewResolutionItemStatus.RESOLVED.value
        )
        selected_items = tuple(
            self._resolution_item_to_domain(row) for row in selected_item_rows
        )
        (
            run,
            affected_row_ids,
            resolution_rows,
        ) = await self._database_review_accept_run_context(
            db=db,
            run_row=run_row,
            items=selected_items,
            lock=True,
        )
        if not affected_row_ids:
            raise CsvImportStateError("Review proposal has no affected rows")
        target_models = list(
            (
                await db.execute(
                    select(CsvImportRowModel)
                    .where(
                        CsvImportRowModel.session_id == session_row.id,
                        CsvImportRowModel.id.in_(affected_row_ids),
                    )
                    .order_by(CsvImportRowModel.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        if len(target_models) != len(affected_row_ids):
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
        basis_row_ids = {
            row_id
            for item in selected_items
            for row_id in review_basis_row_ids(item.basis)
        }
        dependency_ids = basis_row_ids - set(affected_row_ids)
        dependency_models = (
            list(
                (
                    await db.execute(
                        select(CsvImportRowModel).where(
                            CsvImportRowModel.session_id == session_row.id,
                            CsvImportRowModel.id.in_(dependency_ids),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if dependency_ids
            else []
        )
        basis_rows = [
            *target_rows,
            *(
                _present_row(
                    _row_to_domain(row),
                    account_matches=account_matches,
                    mapping=session_row.mapping or {},
                )
                for row in dependency_models
            ),
        ]
        accepted_item_rows = list(
            (
                await db.execute(
                    select(CsvReviewResolutionItemModel).where(
                        CsvReviewResolutionItemModel.run_id == run_row.id,
                        CsvReviewResolutionItemModel.status
                        == CsvReviewResolutionItemStatus.ACCEPTED.value,
                    )
                )
            )
            .scalars()
            .all()
        )
        previously_accepted_items = tuple(
            self._resolution_item_to_domain(row) for row in accepted_item_rows
        )
        overlay_is_current = all(
            row.ai_resolution_run_id == run_row.id for row in target_models
        )
        projection = (
            await _project_database_review_accept(
                db=db,
                ledger_id=session_row.ledger_id,
                rows=target_rows,
                basis_rows=basis_rows,
                items=selected_items,
                session_version=base_version,
                mapping=session_row.mapping or {},
                entity_setup=session_row.entity_setup or {},
                account_matches=account_matches,
                category_matches=tuple(session_row.category_matches or []),
                require_complete_rows=False,
                previously_accepted_items=previously_accepted_items,
            )
            if overlay_is_current
            else _DatabaseReviewAcceptProjection(
                rows=tuple(target_rows),
                mapping=dict(session_row.mapping or {}),
                entity_setup=dict(session_row.entity_setup or {}),
                items=_stale_resolved_items(selected_items),
                changed_row_ids=frozenset(),
                reanalyze=False,
                account_matches=tuple(account_matches),
                category_matches=tuple(session_row.category_matches or []),
                invalid=True,
            )
        )
        if projection.invalid:
            now = datetime.now(UTC)
            for item_row in selected_item_rows:
                item_row.status = CsvReviewResolutionItemStatus.STALE.value
                item_row.updated_at = now
            for resolution_row in resolution_rows:
                resolution_row.status = "stale"
                resolution_row.updated_at = now
            await db.execute(
                update(CsvImportRowModel)
                .where(
                    CsvImportRowModel.session_id == session_row.id,
                    CsvImportRowModel.id.in_(affected_row_ids),
                    CsvImportRowModel.ai_resolution_run_id == run_row.id,
                )
                .values(ai_resolution_status="stale", updated_at=now)
            )
            await db.flush()
            run_row.resolution_status_counts = await _database_resolution_status_counts(
                db,
                session_id=session_row.id,
            )
            run_row.updated_at = now
            return (
                CsvReviewResolutionBatchUnit(
                    key=unit_key,
                    item_ids=tuple(item.id for item in selected_items),
                    status=CsvReviewResolutionBatchUnitStatus.STALE,
                    result=None,
                    detail=_STALE_ACCEPT_ERROR,
                ),
                False,
                False,
            )

        next_rows = projection.rows
        next_mapping = projection.mapping
        next_entity_setup = projection.entity_setup
        next_items = projection.items
        next_account_matches = projection.account_matches
        next_category_matches = projection.category_matches
        next_by_id = {row.id: row for row in next_rows}
        for target_model in target_models:
            if target_model.id in projection.changed_row_ids:
                _apply_domain_row_to_model(
                    target_model,
                    next_by_id[target_model.id],
                    account_matches=next_account_matches,
                )
        next_item_by_id = {item.id: item for item in next_items}
        for item_row in selected_item_rows:
            next_item = next_item_by_id[item_row.id]
            item_row.status = next_item.status.value
            item_row.updated_at = next_item.updated_at
        await db.flush()
        await self._refresh_database_review_unit_statuses(
            db=db,
            run_row=run_row,
            resolution_rows=resolution_rows,
            target_models=target_models,
            affected_row_ids=affected_row_ids,
            next_rows=next_rows,
            next_mapping=next_mapping,
            next_account_matches=next_account_matches,
        )
        unit_changed = bool(
            projection.changed_row_ids
            or next_mapping != dict(session_row.mapping or {})
            or next_entity_setup != dict(session_row.entity_setup or {})
            or next_account_matches != account_matches
            or next_category_matches != tuple(session_row.category_matches or [])
            or projection.reanalyze
        )
        if unit_changed:
            session_row.mapping = next_mapping
            session_row.entity_setup = next_entity_setup
            session_row.account_matches = list(next_account_matches)
            session_row.category_matches = list(next_category_matches)
            await db.flush()
            await _refresh_database_review_session_state(
                db,
                session_row=session_row,
                before_rows=target_rows,
                after_rows=next_rows,
                mapping=next_mapping,
            )
        run_row.resolution_status_counts = await _database_resolution_status_counts(
            db,
            session_id=session_row.id,
        )
        run_row.updated_at = max(item.updated_at for item in next_items)
        await db.flush()
        run = self._resolution_run_to_domain(
            run_row,
            run_rows=tuple(resolution_rows),
        )
        return (
            CsvReviewResolutionBatchUnit(
                key=unit_key,
                item_ids=tuple(item.id for item in next_items),
                status=CsvReviewResolutionBatchUnitStatus.ACCEPTED,
                result=_review_resolution_update(
                    run=run,
                    items=next_items,
                    affected_row_ids=affected_row_ids,
                ),
            ),
            unit_changed,
            True,
        )

    async def _database_review_accept_run_context(
        self,
        *,
        db: Any,
        run_row: CsvReviewResolutionRunModel,
        items: tuple[CsvReviewResolutionItem, ...],
        lock: bool,
    ) -> tuple[
        CsvReviewResolutionRun,
        tuple[UUID, ...],
        list[CsvReviewResolutionRowModel],
    ]:
        affected_set = {row_id for item in items for row_id in item.scope.row_ids}
        needs_all_run_rows = any(item.scope.kind == "session" for item in items)
        statement = (
            select(CsvReviewResolutionRowModel)
            .where(
                CsvReviewResolutionRowModel.run_id == run_row.id,
                *(
                    ()
                    if needs_all_run_rows
                    else (CsvReviewResolutionRowModel.row_id.in_(affected_set),)
                ),
            )
            .order_by(CsvReviewResolutionRowModel.position)
        )
        if lock:
            statement = statement.with_for_update()
        resolution_rows = list((await db.execute(statement)).scalars().all())
        run = self._resolution_run_to_domain(
            run_row,
            run_rows=tuple(resolution_rows),
        )
        return (
            run,
            _review_resolution_affected_row_ids(
                items,
                selected_row_ids=run.selected_row_ids,
            ),
            resolution_rows,
        )

    async def _refresh_database_review_unit_statuses(
        self,
        *,
        db: Any,
        run_row: CsvReviewResolutionRunModel,
        resolution_rows: Sequence[CsvReviewResolutionRowModel],
        target_models: Sequence[CsvImportRowModel],
        affected_row_ids: tuple[UUID, ...],
        next_rows: Sequence[CsvImportRow],
        next_mapping: Mapping[str, Any],
        next_account_matches: Sequence[Mapping[str, Any]],
    ) -> None:
        relevant_conditions = [
            CsvReviewResolutionItemModel.scope.contains({"kind": "session"})
        ]
        relevant_conditions.extend(
            CsvReviewResolutionItemModel.scope.contains({"row_ids": [str(row_id)]})
            for row_id in affected_row_ids
        )
        relevant_item_rows = list(
            (
                await db.execute(
                    select(CsvReviewResolutionItemModel).where(
                        CsvReviewResolutionItemModel.run_id == run_row.id,
                        or_(*relevant_conditions),
                    )
                )
            )
            .scalars()
            .all()
        )
        relevant_items = tuple(
            self._resolution_item_to_domain(row) for row in relevant_item_rows
        )
        resolution_rows_by_id = {row.row_id: row for row in resolution_rows}
        target_models_by_id = {row.id: row for row in target_models}
        next_by_id = {row.id: row for row in next_rows}
        for row_id in affected_row_ids:
            row_status = _applied_row_resolution_status(
                next_by_id[row_id],
                (
                    item
                    for item in relevant_items
                    if _review_resolution_item_applies_to_row(item, row_id)
                ),
                mapping=next_mapping,
                account_matches=tuple(dict(value) for value in next_account_matches),
            )
            resolution_rows_by_id[row_id].status = row_status
            target_model = target_models_by_id[row_id]
            if target_model.ai_resolution_run_id == run_row.id:
                target_model.ai_resolution_status = row_status

    async def accept_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
        version: int,
    ) -> tuple[CsvImportSession, CsvReviewResolutionUpdate, bool]:
        async with session_scope() as db:
            (
                session_row,
                units,
                newly_accepted,
            ) = await self._accept_review_resolution_items_database_core(
                db=db,
                session_id=session_id,
                item_ids=(item_id,),
                owner_user_id=owner_user_id,
                version=version,
                allow_session_scope=True,
            )
            unit = units[0]
            if unit.status is CsvReviewResolutionBatchUnitStatus.STALE:
                await db.commit()
                raise CsvImportStateError(_STALE_ACCEPT_ERROR)
            if unit.result is None:
                raise CsvImportStateError(
                    unit.detail or "Only resolved review proposals can be accepted"
                )
            return self._to_domain(session_row), unit.result, newly_accepted

    async def accept_review_resolution_items(
        self,
        *,
        session_id: UUID,
        item_ids: tuple[UUID, ...],
        owner_user_id: str,
        version: int,
        idempotency_key: str,
    ) -> tuple[CsvImportSession, CsvReviewResolutionBatchReceipt]:
        _validate_review_resolution_batch_request(item_ids, idempotency_key)
        async with session_scope() as db:
            locked_session = await db.scalar(
                select(CsvImportSessionModel)
                .where(
                    CsvImportSessionModel.id == session_id,
                    CsvImportSessionModel.owner_user_id == owner_user_id,
                )
                .with_for_update()
            )
            if locked_session is None:
                raise CsvImportNotFoundError(session_id)
            receipt_row = await db.scalar(
                select(CsvReviewResolutionBatchReceiptModel).where(
                    CsvReviewResolutionBatchReceiptModel.session_id == session_id,
                    CsvReviewResolutionBatchReceiptModel.owner_user_id == owner_user_id,
                    CsvReviewResolutionBatchReceiptModel.idempotency_key
                    == idempotency_key,
                )
            )
            if receipt_row is not None:
                requested_item_ids = tuple(
                    UUID(value) for value in receipt_row.requested_item_ids
                )
                if requested_item_ids != item_ids:
                    raise CsvImportStateError(
                        "Idempotency key was already used for another review selection"
                    )
                return (
                    self._to_domain(locked_session),
                    await self._batch_receipt_to_domain(db, receipt_row),
                )

            before_version = locked_session.version
            (
                session_row,
                units,
                _newly_accepted,
            ) = await self._accept_review_resolution_items_database_core(
                db=db,
                session_id=session_id,
                item_ids=item_ids,
                owner_user_id=owner_user_id,
                version=version,
                allow_session_scope=False,
                locked_session=locked_session,
            )
            receipt_row = CsvReviewResolutionBatchReceiptModel(
                session_id=session_id,
                owner_user_id=owner_user_id,
                idempotency_key=idempotency_key,
                requested_item_ids=[str(item_id) for item_id in item_ids],
                before_version=before_version,
                after_version=session_row.version,
                units=self._batch_receipt_units_to_json(units),
                created_at=datetime.now(UTC),
            )
            db.add(receipt_row)
            await db.flush()
            return (
                self._to_domain(session_row),
                await self._batch_receipt_to_domain(db, receipt_row),
            )

    async def reject_review_resolution_item(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        owner_user_id: str,
    ) -> CsvReviewResolutionUpdate:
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
            if item_row.status not in {
                CsvReviewResolutionItemStatus.RESOLVED.value,
                CsvReviewResolutionItemStatus.REJECTED.value,
            }:
                raise CsvImportStateError(
                    "Only unresolved review proposals can be rejected"
                )
            if item_row.status == CsvReviewResolutionItemStatus.RESOLVED.value:
                now = datetime.now(UTC)
                rejected_rows = [item_row]
                if item_row.atomic_group_id is not None:
                    rejected_rows = list(
                        (
                            await db.execute(
                                select(CsvReviewResolutionItemModel)
                                .where(
                                    CsvReviewResolutionItemModel.run_id
                                    == item_row.run_id,
                                    CsvReviewResolutionItemModel.atomic_group_id
                                    == item_row.atomic_group_id,
                                    CsvReviewResolutionItemModel.status
                                    == CsvReviewResolutionItemStatus.RESOLVED.value,
                                )
                                .with_for_update()
                            )
                        )
                        .scalars()
                        .all()
                    )
                rejected_items = tuple(
                    self._resolution_item_to_domain(value) for value in rejected_rows
                )
                for rejected_row in rejected_rows:
                    rejected_row.status = CsvReviewResolutionItemStatus.REJECTED.value
                    rejected_row.updated_at = now
                run_row = await db.scalar(
                    select(CsvReviewResolutionRunModel)
                    .where(CsvReviewResolutionRunModel.id == item_row.run_id)
                    .with_for_update()
                )
                if run_row is None:
                    raise CsvImportNotFoundError(item_row.run_id)
                resolution_rows = list(
                    (
                        await db.execute(
                            select(CsvReviewResolutionRowModel)
                            .where(
                                CsvReviewResolutionRowModel.run_id == item_row.run_id
                            )
                            .with_for_update()
                        )
                    )
                    .scalars()
                    .all()
                )
                selected_row_ids = tuple(row.row_id for row in resolution_rows)
                affected_row_ids = {
                    row_id
                    for rejected_item in rejected_items
                    for row_id in (
                        rejected_item.scope.row_ids
                        if rejected_item.scope.row_ids
                        else selected_row_ids
                    )
                }
                await db.flush()
                remaining_rows = list(
                    (
                        await db.execute(
                            select(CsvReviewResolutionItemModel).where(
                                CsvReviewResolutionItemModel.run_id == item_row.run_id,
                                CsvReviewResolutionItemModel.status
                                == CsvReviewResolutionItemStatus.RESOLVED.value,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                remaining = tuple(
                    self._resolution_item_to_domain(value) for value in remaining_rows
                )
                rows_needing_user = {
                    row_id
                    for row_id in affected_row_ids
                    if not any(
                        row_id in candidate.scope.row_ids
                        or candidate.scope.kind == "session"
                        for candidate in remaining
                    )
                }
                if rows_needing_user:
                    await db.execute(
                        update(CsvReviewResolutionRowModel)
                        .where(
                            CsvReviewResolutionRowModel.run_id == item_row.run_id,
                            CsvReviewResolutionRowModel.row_id.in_(rows_needing_user),
                        )
                        .values(status="needs_user", updated_at=now)
                    )
                    await db.execute(
                        update(CsvImportRowModel)
                        .where(
                            CsvImportRowModel.id.in_(rows_needing_user),
                            CsvImportRowModel.ai_resolution_run_id == item_row.run_id,
                        )
                        .values(ai_resolution_status="needs_user", updated_at=now)
                    )
                await db.flush()
                run_row.resolution_status_counts = (
                    await _database_resolution_status_counts(
                        db,
                        session_id=session_id,
                    )
                )
                run_row.updated_at = now
                await db.flush()
                await db.refresh(item_row)
            run_row = await db.scalar(
                select(CsvReviewResolutionRunModel).where(
                    CsvReviewResolutionRunModel.id == item_row.run_id
                )
            )
            if run_row is None:
                raise CsvImportNotFoundError(item_row.run_id)
            resolution_rows = list(
                (
                    await db.execute(
                        select(CsvReviewResolutionRowModel).where(
                            CsvReviewResolutionRowModel.run_id == item_row.run_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            if item_row.atomic_group_id is None:
                rejected_rows = [item_row]
            else:
                rejected_rows = list(
                    (
                        await db.execute(
                            select(CsvReviewResolutionItemModel)
                            .where(
                                CsvReviewResolutionItemModel.run_id == item_row.run_id,
                                CsvReviewResolutionItemModel.atomic_group_id
                                == item_row.atomic_group_id,
                                CsvReviewResolutionItemModel.status
                                == CsvReviewResolutionItemStatus.REJECTED.value,
                            )
                            .order_by(
                                CsvReviewResolutionItemModel.created_at,
                                CsvReviewResolutionItemModel.id,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            rejected_items = tuple(
                self._resolution_item_to_domain(value) for value in rejected_rows
            )
            selected_row_ids = tuple(row.row_id for row in resolution_rows)
            affected_set = {
                row_id
                for rejected_item in rejected_items
                for row_id in (
                    rejected_item.scope.row_ids
                    if rejected_item.scope.row_ids
                    else selected_row_ids
                )
            }
            affected_row_ids = tuple(
                row_id for row_id in selected_row_ids if row_id in affected_set
            )
            status_by_row_id = {row.row_id: row.status for row in resolution_rows}
            return CsvReviewResolutionUpdate(
                run_id=run_row.id,
                session_id=run_row.session_id,
                affected_row_ids=affected_row_ids,
                items=rejected_items,
                row_statuses={
                    str(row_id): status_by_row_id[row_id] for row_id in affected_row_ids
                },
                resolution_status_counts=dict(run_row.resolution_status_counts or {}),
                provider=run_row.provider,
                model=run_row.model,
                persisted_at=max(item.updated_at for item in rejected_items),
            )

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
                row.updated_at = datetime.now(UTC)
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
                            CsvReviewResolutionRunModel.lease_expires_at.is_not(None),
                            CsvReviewResolutionRunModel.lease_expires_at
                            <= datetime.now(UTC),
                        )
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            now = datetime.now(UTC)
            for resolution_row in resolution_rows:
                await _terminalize_database_review_resolution_run(
                    db,
                    run_row=resolution_row,
                    now=now,
                    error=_STALE_RESOLUTION_ERROR,
                    stage="failed",
                )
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
            account_matches = tuple(session_row.account_matches or [])
            for row in rows:
                updated = apply_row_review_action(
                    _row_to_domain(row),
                    SetDispositionAction(
                        kind="set_disposition", decision=decisions[row.id]
                    ),
                    account_matches=account_matches,
                    mapping=session_row.mapping or {},
                    origin="user",
                )
                _apply_domain_row_to_model(
                    row,
                    updated,
                    account_matches=account_matches,
                )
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
            action = SetCurrencyAction(kind="set_currency", currency=currency)
            updated = apply_row_review_action(
                _row_to_domain(row),
                action,
                account_matches=account_matches,
                mapping=session_row.mapping or {},
                origin="user",
            )
            _apply_domain_row_to_model(
                row,
                updated,
                account_matches=account_matches,
            )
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
                    sibling_updated = apply_row_review_action(
                        _row_to_domain(sibling),
                        action,
                        account_matches=account_matches,
                        mapping=session_row.mapping or {},
                        origin="user",
                    )
                    _apply_domain_row_to_model(
                        sibling,
                        sibling_updated,
                        account_matches=account_matches,
                    )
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
        settled_amount: Decimal,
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
            account_matches = tuple(session_row.account_matches or [])
            updated = apply_row_review_action(
                _row_to_domain(row),
                SetSettlementAction(
                    kind="set_settlement",
                    settled_amount=Decimal(str(settled_amount)),
                    settled_currency=settled_currency,
                    confirmed=True,
                ),
                account_matches=account_matches,
                mapping=session_row.mapping or {},
                origin="user",
            )
            _apply_domain_row_to_model(
                row,
                updated,
                account_matches=account_matches,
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
            account_matches = tuple(session_row.account_matches or [])
            updated = apply_row_review_action(
                _row_to_domain(row),
                ClassifyRowAction(
                    kind="classify_row", transaction_type=transaction_type
                ),
                account_matches=account_matches,
                mapping=session_row.mapping or {},
                origin="user",
            )
            _apply_domain_row_to_model(
                row,
                updated,
                account_matches=account_matches,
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
            account_matches = tuple(session_row.account_matches or [])
            for row in rows:
                domain = _row_to_domain(row)
                match_ids = (
                    (match_transaction_id,)
                    if match_transaction_id is not None
                    else tuple(
                        str(match.get("transaction_id") or "")
                        for match in (domain.duplicate or {}).get("matches", [])
                        if isinstance(match, Mapping)
                        and str(match.get("transaction_id") or "")
                    )
                )
                if not match_ids:
                    if match_transaction_id is None:
                        continue
                    raise CsvImportStateError(
                        "Duplicate candidate changed before review"
                    )
                for match_id in match_ids:
                    domain = apply_row_review_action(
                        domain,
                        DecideDuplicateAction(
                            kind="decide_duplicate",
                            match_transaction_id=match_id,
                            decision=decision,
                        ),
                        account_matches=account_matches,
                        mapping=session_row.mapping or {},
                        origin="user",
                    )
                _apply_domain_row_to_model(
                    row,
                    domain,
                    account_matches=account_matches,
                )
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
                assigned = assign_row_entity(
                    _row_to_domain(row),
                    field=field,
                    entity=entity,
                    account_matches=account_matches,
                    mapping=session_row.mapping or {},
                )
                _apply_domain_row_to_model(
                    row,
                    assigned,
                    account_matches=account_matches,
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

    @staticmethod
    def _validate_editable_session_row(
        session_row: CsvImportSessionModel,
        *,
        version: int,
    ) -> None:
        if session_row.version != version:
            raise CsvImportVersionConflictError(session_row.version)
        if CsvImportStatus(session_row.status) in _ANALYSIS_IN_PROGRESS_STATUSES:
            raise CsvImportStateError("CSV import is still being analyzed")
        if session_row.status in {
            CsvImportStatus.COMMITTING.value,
            CsvImportStatus.COMMITTED.value,
        }:
            raise CsvImportStateError("CSV import cannot be edited after approval")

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
        PostgresCsvImportStore._validate_editable_session_row(
            session_row,
            version=version,
        )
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
                accounts_confirmed_at=datetime.now(UTC).isoformat(),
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
                categories_confirmed_at=datetime.now(UTC).isoformat(),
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
        classification: RecurringClassification,
        details: dict[str, Any],
        confirmed_fields: list[RecurringReviewField],
    ) -> CsvImportSession:
        async with session_scope() as db:
            session_row = await self._editable_session_row(
                db,
                session_id=session_id,
                owner_user_id=owner_user_id,
                version=version,
            )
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
            domain_rows = [_row_to_domain(row) for row in row_models]
            try:
                projection = apply_review_action(
                    rows=domain_rows,
                    mapping=session_row.mapping or {},
                    entity_setup=session_row.entity_setup or {},
                    action=build_review_recurring_action(
                        candidate_id=candidate_id,
                        classification=classification,
                        details=details,
                        confirmed_fields=confirmed_fields,
                    ),
                    account_matches=tuple(session_row.account_matches or []),
                )
            except ValueError as exc:
                raise CsvImportStateError(str(exc)) from exc
            session_row.mapping = projection.mapping
            session_row.entity_setup = projection.entity_setup
            _set_session_to_review_count(session_row, row_models)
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
            projection = apply_review_action(
                rows=(),
                mapping=row.mapping or {},
                entity_setup=row.entity_setup or {},
                action=UpdateMappingAction(
                    kind="update_mapping", mapping=dict(mapping), reanalyze=True
                ),
                account_matches=tuple(row.account_matches or []),
            )
            row.mapping = projection.mapping
            row.entity_setup = projection.entity_setup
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
                        result = await transaction_writer.create(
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
                        ledger_rejected_issue(exc),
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
            AccountModel.archived_at.is_(None),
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
        liquidity_class="unclassified" if account_type == "asset" else None,
        debt_class="unclassified" if account_type == "liability" else None,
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

    if parent_id is None:
        await db.scalar(
            select(LedgerModel.id).where(LedgerModel.id == ledger_id).with_for_update()
        )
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
                    CategoryModel.archived_at.is_(None),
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
                    CategoryModel.archived_at.is_(None),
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
        children = list(node.get("children") or [])
        if not children:
            for source_value in node.get("source_values") or []:
                text = str(source_value).strip().casefold()
                if text:
                    resolutions[f"sv:{text}"] = resolution
        await _walk_confirmed_category_tree(
            db,
            ledger_id=ledger_id,
            nodes=children,
            parent_id=category.id,
            parent_path=path,
            resolutions=resolutions,
        )


def _pending_category_tree(
    references: Sequence[PendingCategoryReference],
) -> tuple[list[dict[str, Any]], dict[tuple[str, str], str]]:
    """Build one canonical tree for all pending category paths in an accept."""

    roots: dict[tuple[str, str], dict[str, Any]] = {}
    markers: dict[tuple[str, str], str] = {}
    for reference in references:
        marker = f"csv-review-proposal:{reference.proposal_key}"
        markers[(reference.reference_kind, reference.proposal_key)] = marker
        level = roots
        leaf: dict[str, Any] | None = None
        for name in reference.path:
            key = (name, reference.transaction_type)
            leaf = level.setdefault(
                key,
                {
                    "name": name,
                    "category_type": reference.transaction_type,
                    "source_values": set(),
                    "child_index": {},
                },
            )
            level = leaf["child_index"]
        assert leaf is not None
        leaf["source_values"].add(marker)

    def freeze(
        index: Mapping[tuple[str, str], Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        for key in sorted(index):
            node = index[key]
            nodes.append(
                {
                    "name": node["name"],
                    "category_type": node["category_type"],
                    "source_values": sorted(node["source_values"]),
                    "children": freeze(node["child_index"]),
                }
            )
        return nodes

    return freeze(roots), markers


async def _materialize_review_entity_actions_database(
    *,
    db: Any,
    ledger_id: UUID,
    items: Sequence[CsvReviewResolutionItem],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
    entity_setup: Mapping[str, Any],
) -> tuple[
    tuple[CsvReviewResolutionItem, ...],
    tuple[dict[str, Any], ...],
    tuple[dict[str, Any], ...],
    dict[str, Any],
]:
    """Materialize pending references once inside the acceptance transaction."""

    pending: dict[
        tuple[str, str], PendingAccountReference | PendingCategoryReference
    ] = {}
    pending_snapshots: dict[tuple[str, str], dict[str, Any]] = {}
    for item in items:
        action = item.action
        if not isinstance(action, ConfirmEntitiesAction):
            continue
        for assignment in action.assignments:
            reference = assignment.entity
            if not isinstance(
                reference, (PendingAccountReference, PendingCategoryReference)
            ):
                continue
            identity = (reference.reference_kind, reference.proposal_key)
            snapshot = reference.model_dump(mode="json")
            previous = pending_snapshots.setdefault(identity, snapshot)
            if previous != snapshot:
                raise CsvImportStateError(
                    "One pending entity proposal key has conflicting definitions"
                )
            pending[identity] = reference

    materialized: dict[tuple[str, str], AccountReference | CategoryReference] = {}
    for identity, reference in pending.items():
        if not isinstance(reference, PendingAccountReference):
            continue
        account = await _resolve_confirmed_account(
            db,
            ledger_id=ledger_id,
            assignment=reference.model_dump(mode="python"),
        )
        materialized[identity] = AccountReference(
            reference_kind="existing_account",
            id=str(account.id),
            name=account.name,
            currency=account.currency,
        )

    pending_categories = tuple(
        reference
        for reference in pending.values()
        if isinstance(reference, PendingCategoryReference)
    )
    if pending_categories:
        tree, markers = _pending_category_tree(pending_categories)
        category_resolutions: dict[str, dict[str, Any]] = {}
        await _walk_confirmed_category_tree(
            db,
            ledger_id=ledger_id,
            nodes=tree,
            parent_id=None,
            parent_path=(),
            resolutions=category_resolutions,
        )
        for reference in pending_categories:
            identity = (reference.reference_kind, reference.proposal_key)
            marker = markers[identity]
            resolution = category_resolutions.get(f"sv:{marker.casefold()}")
            if resolution is None:
                raise CsvImportStateError("Pending category could not be materialized")
            materialized[identity] = CategoryReference(
                reference_kind="existing_category",
                id=str(resolution["id"]),
                name=str(resolution["name"]),
                path=tuple(str(value) for value in resolution["path"]),
                transaction_type=str(resolution["type"]),
            )

    materialized_items: list[CsvReviewResolutionItem] = []
    for item in items:
        action = item.action
        if not isinstance(action, ConfirmEntitiesAction):
            materialized_items.append(item)
            continue
        assignments: list[EntityAssignment] = []
        for assignment in action.assignments:
            reference = assignment.entity
            if isinstance(
                reference, (PendingAccountReference, PendingCategoryReference)
            ):
                reference = materialized[
                    (reference.reference_kind, reference.proposal_key)
                ]
            assignments.append(assignment.model_copy(update={"entity": reference}))
        materialized_items.append(
            replace(
                item,
                action=action.model_copy(update={"assignments": tuple(assignments)}),
            )
        )

    materialized_item_tuple = tuple(materialized_items)
    next_accounts, next_categories, next_setup = _confirmed_entity_state(
        original_items=items,
        materialized_items=materialized_item_tuple,
        account_matches=account_matches,
        category_matches=category_matches,
        entity_setup=entity_setup,
    )
    return materialized_item_tuple, next_accounts, next_categories, next_setup


@dataclass(frozen=True, slots=True)
class _DatabaseReviewAcceptProjection:
    rows: tuple[CsvImportRow, ...]
    mapping: dict[str, Any]
    entity_setup: dict[str, Any]
    items: tuple[CsvReviewResolutionItem, ...]
    changed_row_ids: frozenset[UUID]
    reanalyze: bool
    account_matches: tuple[dict[str, Any], ...]
    category_matches: tuple[dict[str, Any], ...]
    invalid: bool


def _review_actions_have_pending_entities(
    items: Sequence[CsvReviewResolutionItem],
) -> bool:
    return any(
        isinstance(item.action, ConfirmEntitiesAction)
        and any(
            isinstance(
                assignment.entity,
                (PendingAccountReference, PendingCategoryReference),
            )
            for assignment in item.action.assignments
        )
        for item in items
    )


async def _project_database_review_accept(
    *,
    db: Any,
    ledger_id: UUID,
    rows: Sequence[CsvImportRow],
    basis_rows: Sequence[CsvImportRow],
    items: Sequence[CsvReviewResolutionItem],
    session_version: int,
    mapping: Mapping[str, Any],
    entity_setup: Mapping[str, Any],
    account_matches: Sequence[Mapping[str, Any]],
    category_matches: Sequence[Mapping[str, Any]],
    require_complete_rows: bool,
    previously_accepted_items: Sequence[CsvReviewResolutionItem] = (),
) -> _DatabaseReviewAcceptProjection:
    """Validate, materialize, and project one acceptance as a single unit."""

    original_items = tuple(items)
    original_accounts = tuple(dict(value) for value in account_matches)
    original_categories = tuple(dict(value) for value in category_matches)
    catalog_is_current = await _database_review_action_catalog_is_current(
        db,
        ledger_id=ledger_id,
        items=original_items,
    )
    if catalog_is_current:
        catalog_is_current = await _database_duplicate_candidates_are_current(
            db,
            ledger_id=ledger_id,
            items=original_items,
        )
    if not catalog_is_current:
        return _DatabaseReviewAcceptProjection(
            rows=tuple(rows),
            mapping=dict(mapping),
            entity_setup=dict(entity_setup),
            items=_stale_resolved_items(original_items),
            changed_row_ids=frozenset(),
            reanalyze=False,
            account_matches=original_accounts,
            category_matches=original_categories,
            invalid=True,
        )

    savepoint = (
        await db.begin_nested()
        if _review_actions_have_pending_entities(original_items)
        else None
    )
    try:
        (
            materialized_items,
            next_accounts,
            next_categories,
            materialized_setup,
        ) = await _materialize_review_entity_actions_database(
            db=db,
            ledger_id=ledger_id,
            items=original_items,
            account_matches=original_accounts,
            category_matches=original_categories,
            entity_setup=entity_setup,
        )
        (
            next_rows,
            next_mapping,
            next_setup,
            applied_items,
            changed_ids,
            reanalyze,
        ) = _apply_review_resolution_items(
            rows,
            materialized_items,
            basis_rows=basis_rows,
            session_version=session_version,
            mapping=mapping,
            entity_setup=materialized_setup,
            account_matches=original_accounts,
            category_matches=original_categories,
            application_account_matches=next_accounts,
            previously_accepted_items=previously_accepted_items,
        )
        next_items = _restore_immutable_resolution_actions(
            original_items,
            applied_items,
        )
        invalid = _resolution_accept_became_stale(original_items, next_items)
        if require_complete_rows and not invalid:
            invalid = any(
                not _row_review_is_complete(
                    row,
                    mapping=next_mapping,
                    account_matches=next_accounts,
                )
                for row in next_rows
            )
        if invalid:
            if savepoint is not None:
                await savepoint.rollback()
            return _DatabaseReviewAcceptProjection(
                rows=tuple(rows),
                mapping=dict(mapping),
                entity_setup=dict(entity_setup),
                items=_stale_resolved_items(original_items),
                changed_row_ids=frozenset(),
                reanalyze=False,
                account_matches=original_accounts,
                category_matches=original_categories,
                invalid=True,
            )
        if savepoint is not None:
            await savepoint.commit()
        return _DatabaseReviewAcceptProjection(
            rows=next_rows,
            mapping=next_mapping,
            entity_setup=next_setup,
            items=next_items,
            changed_row_ids=frozenset(changed_ids),
            reanalyze=reanalyze,
            account_matches=next_accounts,
            category_matches=next_categories,
            invalid=False,
        )
    except (CsvImportStateError, ValueError):
        if savepoint is not None and savepoint.is_active:
            await savepoint.rollback()
        return _DatabaseReviewAcceptProjection(
            rows=tuple(rows),
            mapping=dict(mapping),
            entity_setup=dict(entity_setup),
            items=_stale_resolved_items(original_items),
            changed_row_ids=frozenset(),
            reanalyze=False,
            account_matches=original_accounts,
            category_matches=original_categories,
            invalid=True,
        )


async def _materialize_entity_proposals(
    *,
    db: Any,
    session_row: CsvImportSessionModel,
    rows: list[CsvImportRowModel],
) -> None:
    """Create approved account/category proposals in the commit transaction."""

    await db.scalar(
        select(LedgerModel.id)
        .where(LedgerModel.id == session_row.ledger_id)
        .with_for_update()
    )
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
                account_type = str(match.get("account_type") or "asset")
                existing = AccountModel(
                    ledger_id=session_row.ledger_id,
                    name=name,
                    type=account_type,
                    liquidity_class=(
                        "unclassified" if account_type == "asset" else None
                    ),
                    debt_class=(
                        "unclassified" if account_type == "liability" else None
                    ),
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
                        CategoryModel.archived_at.is_(None),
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
    mapping = session_row.mapping or {}
    for row_model, domain_row in zip(row_models, domain_rows, strict=True):
        row_model.review_complete = row_readiness_complete(
            domain_row,
            account_matches=account_matches,
        )
        row_model.review_transaction_type = _row_transaction_type(domain_row)
        row_model.ai_resolution_status = _current_resolution_status(
            row_model.ai_resolution_status,
            domain_row,
            mapping=mapping,
            account_matches=account_matches,
        )
    next_status, next_counts, next_mapping, actions = _review_session_state(
        mapping=mapping,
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


def _row_session_count_contributions(row: CsvImportRow) -> dict[str, int]:
    return {
        "included": int(row.decision == "include"),
        "excluded": int(row.decision == "exclude"),
        "pending": int(row.decision == "include" and row.transaction_id is None),
        "committed": int(row.transaction_id is not None),
        "duplicates": int(row.duplicate is not None),
        "issues": int(_row_has_non_duplicate_issue(row)),
    }


async def _refresh_database_review_session_state(
    db: Any,
    *,
    session_row: CsvImportSessionModel,
    before_rows: Sequence[CsvImportRow],
    after_rows: Sequence[CsvImportRow],
    mapping: Mapping[str, Any],
) -> None:
    """Refresh one item acceptance without hydrating every import row."""

    counts = {str(key): value for key, value in (session_row.counts or {}).items()}
    before_by_id = {row.id: row for row in before_rows}
    after_by_id = {row.id: row for row in after_rows}
    for row_id in set(before_by_id) | set(after_by_id):
        before = _row_session_count_contributions(before_by_id[row_id])
        after = _row_session_count_contributions(after_by_id[row_id])
        for key in before:
            counts[key] = int(counts.get(key, 0)) + after[key] - before[key]

    ordinary_to_review = int(
        await db.scalar(
            select(func.count(CsvImportRowModel.id)).where(
                CsvImportRowModel.session_id == session_row.id,
                CsvImportRowModel.transaction_id.is_(None),
                CsvImportRowModel.decision != "exclude",
                CsvImportRowModel.review_complete.is_(False),
            )
        )
        or 0
    )
    recurring_row_numbers = {
        group[0]
        for group in recurring_candidate_row_groups_from_mapping(
            mapping,
            review_status="pending",
        )
        if group
    }
    recurring_only = 0
    if recurring_row_numbers:
        recurring_only = int(
            await db.scalar(
                select(func.count(CsvImportRowModel.id)).where(
                    CsvImportRowModel.session_id == session_row.id,
                    CsvImportRowModel.row_number.in_(recurring_row_numbers),
                    CsvImportRowModel.transaction_id.is_(None),
                    CsvImportRowModel.decision != "exclude",
                    CsvImportRowModel.review_complete.is_(True),
                )
            )
            or 0
        )
    counts["to_review"] = ordinary_to_review + recurring_only

    next_mapping = dict(mapping)
    if int(counts.get("committed", 0)) > 0 and int(counts.get("pending", 0)) == 0:
        next_status = CsvImportStatus.COMMITTED
        actions = ("view", "delete_raw_data")
    else:
        if counts["to_review"] == 0:
            next_mapping["questions"] = [
                question
                for question in next_mapping.get("questions", [])
                if not isinstance(question, dict) or question.get("field") != "rows"
            ]
        ready = (
            counts["to_review"] == 0
            and not next_mapping.get("questions")
            and pending_recurring_review_count(next_mapping) == 0
        )
        next_status = CsvImportStatus.READY if ready else CsvImportStatus.NEEDS_INPUT
        actions = _analysis_actions(
            status=next_status,
            included=int(counts.get("pending", 0)),
        )
        if int(counts.get("committed", 0)) > 0:
            actions = tuple(
                action
                for action in actions
                if action not in {"edit_mapping", "reanalyze"}
            )

    session_row.counts = counts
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
        "source_occurrence_id": source_external_id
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
