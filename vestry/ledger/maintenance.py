"""Restricted, tenant-scoped Ledger maintenance operations.

This Module is the sole owner of destructive Ledger deletion topology.  Normal
application code must revise or void transactions; a purge is available only
inside an explicit transaction opened by a dedicated database login accepted
by ``vestry_begin_ledger_purge``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import delete, func, select, text, update

# Import every Ledger-DB model family before inspecting Base.metadata.  The
# maintenance topology must never depend on whichever endpoint happened to be
# imported earlier in the process.
from vestry.imports.models import (
    CsvImportAuditModel,
    CsvImportBlobModel,
    CsvImportRowModel,
    CsvImportSessionModel,
    CsvReviewResolutionItemModel,
    CsvReviewResolutionRowModel,
    CsvReviewResolutionRunModel,
)
from vestry.ledger.models import (
    AccountModel,
    Base,
    CategoryModel,
    CreditCardProfileModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    FxExecutionContextModel,
    FxRateModel,
    GoalModel,
    JournalEntryModel,
    LedgerMutationFrontierModel,
    MissionLedgerEventOutboxModel,
    PostingModel,
    ProposalGroupORM,
    ProposalItemORM,
    ProposalRevisionORM,
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
    TransactionAggregateModel,
    TransactionSourceIdentityModel,
)

_CANONICAL_TRANSACTION_TABLES = (
    TransactionSourceIdentityModel.__table__,
    FxExecutionContextModel.__table__,
    PostingModel.__table__,
    JournalEntryModel.__table__,
    TransactionAggregateModel.__table__,
)
_CANONICAL_TRANSACTION_TABLE_NAMES = {
    table.name for table in _CANONICAL_TRANSACTION_TABLES
}
_RESOURCE_TABLES = (
    FxRateModel.__table__,
    CategoryModel.__table__,
    AccountModel.__table__,
)
_RESOURCE_TABLE_NAMES = {table.name for table in _RESOURCE_TABLES}
_PRESERVED_LEDGER_TABLE_NAMES = {
    LedgerMutationFrontierModel.__table__.name,
    MissionLedgerEventOutboxModel.__table__.name,
}


def _ledger_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError("ledger_id must be a valid UUID") from exc


def _peripheral_ledger_tables() -> tuple[Any, ...]:
    """Return business children in deterministic reverse-FK order."""

    tables = []
    for table in reversed(Base.metadata.sorted_tables):
        if table.info.get("is_view") or "ledger_id" not in table.c:
            continue
        if table.name in _PRESERVED_LEDGER_TABLE_NAMES:
            continue
        if table.name in _CANONICAL_TRANSACTION_TABLE_NAMES | _RESOURCE_TABLE_NAMES:
            continue
        tables.append(table)
    return tuple(tables)


def _csv_session_ids(ledger_id: uuid.UUID) -> Any:
    return select(CsvImportSessionModel.id).where(
        CsvImportSessionModel.ledger_id == ledger_id
    )


def _subscription_ids(ledger_id: uuid.UUID) -> Any:
    return select(SubscriptionModel.id).where(
        SubscriptionModel.ledger_id == ledger_id
    )


def _statement_ids(ledger_id: uuid.UUID) -> Any:
    return select(CreditCardStatementModel.id).where(
        CreditCardStatementModel.ledger_id == ledger_id
    )


def _account_ids(ledger_id: uuid.UUID) -> Any:
    return select(AccountModel.id).where(AccountModel.ledger_id == ledger_id)


def _actor_proposal_group_ids(owner_user_id: str) -> Any:
    """All Proposal groups owned by the singleton Ledger actor."""

    return select(ProposalGroupORM.group_id).where(
        ProposalGroupORM.actor == owner_user_id,
    )


def _required_owner(value: str | None) -> str:
    owner = str(value or "").strip()
    if not owner:
        raise ValueError(
            "owner_user_id is required to purge actor-scoped Proposal groups"
        )
    return owner


async def _count(session: Any, table: Any, predicate: Any) -> int:
    result = await session.execute(
        select(func.count()).select_from(table).where(predicate)
    )
    return int(result.scalar_one())


async def count_ledger_contents(
    session: Any,
    *,
    ledger_id: uuid.UUID | str,
    owner_user_id: str,
) -> dict[str, int]:
    """Count exactly what :func:`purge_ledger_contents` would remove."""

    target = _ledger_uuid(ledger_id)
    owner = _required_owner(owner_user_id)
    counts: dict[str, int] = {}
    for table in (
        *_peripheral_ledger_tables(),
        *_CANONICAL_TRANSACTION_TABLES,
        *_RESOURCE_TABLES,
    ):
        counts[table.name] = await _count(
            session,
            table,
            table.c.ledger_id == target,
        )

    session_ids = _csv_session_ids(target)
    subscription_ids = _subscription_ids(target)
    statement_ids = _statement_ids(target)
    account_ids = _account_ids(target)
    scoped_children: tuple[tuple[Any, Any], ...] = (
        (
            CsvReviewResolutionItemModel.__table__,
            CsvReviewResolutionItemModel.session_id.in_(session_ids),
        ),
        (
            CsvReviewResolutionRowModel.__table__,
            CsvReviewResolutionRowModel.session_id.in_(session_ids),
        ),
        (
            CsvImportAuditModel.__table__,
            CsvImportAuditModel.session_id.in_(session_ids),
        ),
        (
            CsvImportBlobModel.__table__,
            CsvImportBlobModel.session_id.in_(session_ids),
        ),
        (
            CsvImportRowModel.__table__,
            CsvImportRowModel.session_id.in_(session_ids),
        ),
        (
            CsvReviewResolutionRunModel.__table__,
            CsvReviewResolutionRunModel.session_id.in_(session_ids),
        ),
        (
            SubscriptionOccurrenceBindingModel.__table__,
            SubscriptionOccurrenceBindingModel.subscription_id.in_(
                subscription_ids
            ),
        ),
        (
            SubscriptionScheduleRevisionModel.__table__,
            SubscriptionScheduleRevisionModel.subscription_id.in_(
                subscription_ids
            ),
        ),
        (
            SubscriptionPauseModel.__table__,
            SubscriptionPauseModel.subscription_id.in_(subscription_ids),
        ),
        (
            CreditCardStatementPaymentModel.__table__,
            CreditCardStatementPaymentModel.statement_id.in_(statement_ids),
        ),
        (
            CreditCardProfileModel.__table__,
            CreditCardProfileModel.account_id.in_(account_ids),
        ),
    )
    for table, predicate in scoped_children:
        counts[table.name] = await _count(session, table, predicate)

    group_ids = _actor_proposal_group_ids(owner)
    proposal_children = (
        (
            ProposalRevisionORM.__table__,
            ProposalRevisionORM.item_id.in_(
                select(ProposalItemORM.item_id).where(
                    ProposalItemORM.group_id.in_(group_ids)
                )
            ),
        ),
        (
            ProposalItemORM.__table__,
            ProposalItemORM.group_id.in_(group_ids),
        ),
        (
            ProposalGroupORM.__table__,
            ProposalGroupORM.group_id.in_(group_ids),
        ),
    )
    for table, predicate in proposal_children:
        counts[table.name] = await _count(session, table, predicate)
    return counts


async def _delete_tables(
    session: Any,
    rows: Iterable[tuple[Any, Any]],
    counts: dict[str, int],
) -> None:
    for table, predicate in rows:
        result = await session.execute(delete(table).where(predicate))
        counts[table.name] = int(result.rowcount or 0)


async def purge_ledger_contents(
    session: Any,
    *,
    ledger_id: uuid.UUID | str,
    owner_user_id: str,
    prepare_for_rebuild: bool = False,
) -> dict[str, int]:
    """Purge one Ledger through the migration-owned immutable-row gate.

    The caller must already own an explicit transaction.  The database checks
    ``session_user``; application-role ``SET ROLE`` is deliberately insufficient.
    When ``prepare_for_rebuild`` is true, old deferred shape events are forced to
    settle before the caller inserts a replacement graph in the same transaction.
    """

    target = _ledger_uuid(ledger_id)
    owner = _required_owner(owner_user_id)
    await session.execute(
        text("SELECT set_config('app.current_user_id', :owner, true)"),
        {"owner": owner},
    )
    await session.execute(
        text("SELECT vestry_begin_ledger_purge(CAST(:ledger_id AS uuid))"),
        {"ledger_id": str(target)},
    )
    await session.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    # Freeze every actor-scoped proposal writer before resolving the actor's
    # complete group set. The owner has exactly one Ledger by schema contract.
    await session.execute(
        text(
            "LOCK TABLE proposal_groups, proposal_items, proposal_revisions "
            "IN SHARE ROW EXCLUSIVE MODE"
        )
    )

    counts: dict[str, int] = {}
    session_ids = _csv_session_ids(target)
    subscription_ids = _subscription_ids(target)
    statement_ids = _statement_ids(target)
    account_ids = _account_ids(target)

    group_ids = _actor_proposal_group_ids(owner)
    await _delete_tables(
        session,
        (
            (
                ProposalRevisionORM.__table__,
                ProposalRevisionORM.item_id.in_(
                    select(ProposalItemORM.item_id).where(
                        ProposalItemORM.group_id.in_(group_ids)
                    )
                ),
            ),
            (
                ProposalItemORM.__table__,
                ProposalItemORM.group_id.in_(group_ids),
            ),
            (
                ProposalGroupORM.__table__,
                ProposalGroupORM.group_id.in_(group_ids),
            ),
        ),
        counts,
    )
    remaining_proposals = await _count(
        session,
        ProposalGroupORM.__table__,
        ProposalGroupORM.actor == owner,
    )
    if remaining_proposals:
        raise RuntimeError(
            "Proposal purge postcondition failed; refusing Ledger content deletion"
        )

    await _delete_tables(
        session,
        (
            (
                CsvReviewResolutionItemModel.__table__,
                CsvReviewResolutionItemModel.session_id.in_(session_ids),
            ),
            (
                CsvReviewResolutionRowModel.__table__,
                CsvReviewResolutionRowModel.session_id.in_(session_ids),
            ),
            (
                CsvImportAuditModel.__table__,
                CsvImportAuditModel.session_id.in_(session_ids),
            ),
            (
                CsvImportBlobModel.__table__,
                CsvImportBlobModel.session_id.in_(session_ids),
            ),
            (
                SubscriptionOccurrenceBindingModel.__table__,
                SubscriptionOccurrenceBindingModel.subscription_id.in_(
                    subscription_ids
                ),
            ),
            (
                CreditCardStatementPaymentModel.__table__,
                CreditCardStatementPaymentModel.statement_id.in_(statement_ids),
            ),
            (
                CsvImportRowModel.__table__,
                CsvImportRowModel.session_id.in_(session_ids),
            ),
            (
                CsvReviewResolutionRunModel.__table__,
                CsvReviewResolutionRunModel.session_id.in_(session_ids),
            ),
            (
                SubscriptionScheduleRevisionModel.__table__,
                SubscriptionScheduleRevisionModel.subscription_id.in_(
                    subscription_ids
                ),
            ),
            (
                SubscriptionPauseModel.__table__,
                SubscriptionPauseModel.subscription_id.in_(subscription_ids),
            ),
            (
                CreditCardProfileModel.__table__,
                CreditCardProfileModel.account_id.in_(account_ids),
            ),
        ),
        counts,
    )

    # ON DELETE RESTRICT is immediate even on a deferrable FK. Break the
    # Goal/current-definition cycle inside the authorized purge transaction;
    # the deferred required-definition check runs after both rows are gone.
    await session.execute(
        update(GoalModel.__table__)
        .where(GoalModel.ledger_id == target)
        .values(current_definition_revision_id=None)
    )
    await _delete_tables(
        session,
        (
            (table, table.c.ledger_id == target)
            for table in _peripheral_ledger_tables()
        ),
        counts,
    )

    # The immutable transaction graph is intentionally named and ordered.  Do
    # not replace this phase with metadata traversal or FK cascades.
    await _delete_tables(
        session,
        (
            (table, table.c.ledger_id == target)
            for table in _CANONICAL_TRANSACTION_TABLES
        ),
        counts,
    )
    await _delete_tables(
        session,
        ((table, table.c.ledger_id == target) for table in _RESOURCE_TABLES),
        counts,
    )

    await session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    if prepare_for_rebuild:
        await session.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    return counts


__all__ = ["count_ledger_contents", "purge_ledger_contents"]
