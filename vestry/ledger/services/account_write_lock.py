"""Deterministic account-scoped locking for every Ledger balance mutation."""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from vestry.ledger.models import AccountModel


async def lock_ledger_accounts_for_write(
    session,
    *,
    ledger_id: UUID,
    account_ids: Iterable[UUID],
) -> dict[UUID, AccountModel]:
    """Lock account rows in one global order before a balance mutation."""

    ordered_ids = sorted(set(account_ids), key=str)
    if not ordered_ids:
        return {}
    rows = list(
        (
            await session.execute(
                select(AccountModel)
                .options(selectinload(AccountModel.credit_card_profile))
                .where(
                    AccountModel.ledger_id == ledger_id,
                    AccountModel.id.in_(ordered_ids),
                )
                .order_by(AccountModel.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    return {row.id: row for row in rows}
