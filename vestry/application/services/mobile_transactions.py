"""Bounded revision windows over the canonical current transactions.

The change index stores only identities and the existing Ledger revision.
Values are always read from the canonical view; missing values are tombstones.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, true
from sqlalchemy.orm import aliased

from vestry.ledger.db import session_scope
from vestry.ledger.models import CurrentTransactionModel, TransactionSyncRevisionModel
from vestry.ledger.revision import LedgerRevisionService
from vestry.ledger.tag_query import normalize_tags_for_api


class MobileSnapshotChanged(ValueError):
    pass


class MobileTransactionService:
    def __init__(self, *, actor: str) -> None:
        self.actor = actor

    async def page(
        self,
        *,
        ledger_id: UUID,
        known_revision: int | None = None,
        snapshot_revision: int | None = None,
        after_id: UUID | None = None,
        limit: int = 200,
    ) -> dict:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if after_id is not None and snapshot_revision is None:
            raise ValueError("Continuation requires snapshot_revision")
        # The canonical frontier reader checks the active owner before every
        # read, including the unchanged response; do not duplicate that gate.
        revisions = LedgerRevisionService()
        current = await revisions.current(ledger_id=ledger_id)
        revision = current if snapshot_revision is None else snapshot_revision
        if revision > current:
            raise MobileSnapshotChanged("Snapshot revision is ahead of the Ledger")
        if known_revision is not None and known_revision > revision:
            raise MobileSnapshotChanged("Client revision is ahead of the Ledger")
        envelope = {
            "ledger_id": str(ledger_id),
            "actor": self.actor,
            "revision": revision,
            "unchanged": revision == known_revision,
            "transactions": [],
            "deleted_ids": [],
            "next_after_id": None,
        }
        if envelope["unchanged"]:
            return envelope
        index = TransactionSyncRevisionModel
        query = select(index.transaction_id).where(
            index.ledger_id == ledger_id, index.revision <= revision
        )
        if known_revision is not None:
            query = query.where(index.revision > known_revision)
        if after_id is not None:
            query = query.where(index.transaction_id > after_id)
        identities = query.order_by(index.transaction_id).limit(limit + 1).subquery()
        # Limit identities before expanding the canonical view. The lateral
        # single-current lookup keeps even large ledgers bounded to this page.
        current_row = (
            select(CurrentTransactionModel)
            .where(
                CurrentTransactionModel.ledger_id == ledger_id,
                CurrentTransactionModel.id == identities.c.transaction_id,
            )
            .limit(1)
            .lateral()
        )
        async with session_scope() as session:
            rows = list(
                await session.execute(
                    select(
                        identities.c.transaction_id,
                        aliased(CurrentTransactionModel, current_row),
                    )
                    .select_from(identities)
                    .outerjoin(current_row, true())
                    .order_by(identities.c.transaction_id)
                )
            )
            transactions = [
                {
                    "id": str(row.id),
                    "journal_entry_id": str(row.journal_entry_id),
                    "idempotency_key": row.idempotency_key,
                    "type": row.type,
                    "amount_decimal": format(row.amount, "f"),
                    "currency": row.currency,
                    "description": row.description,
                    "date": row.date.isoformat(),
                    "source_account_id": str(row.account_id),
                    "destination_account_id": str(row.counter_account_id)
                    if row.counter_account_id
                    else None,
                    "category_id": str(row.category_id) if row.category_id else None,
                    "tags": normalize_tags_for_api(row.tags),
                    "entry_kind": row.entry_kind,
                    "source_type": row.source_type,
                    "exclude_from_budget": row.exclude_from_budget,
                    "exclude_from_ei": row.exclude_from_ei,
                }
                for _, row in rows[:limit]
                if row is not None
            ]
        # One SQL statement reads the index and canonical values together.
        # Changes committed after this window move beyond its upper bound and
        # are delivered next time, even if their IDs precede the current cursor.
        envelope["transactions"] = transactions
        envelope["deleted_ids"] = [
            str(identity) for identity, row in rows[:limit] if row is None
        ]
        if len(rows) > limit:
            envelope["next_after_id"] = str(rows[limit - 1][0])
        return envelope
