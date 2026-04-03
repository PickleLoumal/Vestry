"""
Unified per-account balance computation (legacy transactions + journal postings).

All user-visible balances for a ledger should flow through this module so account
APIs and analytics stay aligned.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, select

from vestry.ledger.models import AccountModel, JournalEntryModel, PostingModel, TransactionModel


async def compute_account_balances(
    *,
    session,
    ledger_id: uuid.UUID,
    accounts: list[AccountModel],
) -> dict[Any, Decimal]:
    """Compute per-account balances in account currency (no FX)."""
    balances: dict[Any, Decimal] = {account.id: account.opening_balance for account in accounts}
    account_ids = set(balances.keys())

    outgoing_rows = (
        await session.execute(
            select(
                TransactionModel.account_id,
                func.coalesce(
                    func.sum(
                        case(
                            (TransactionModel.type == "income", TransactionModel.amount),
                            (TransactionModel.type == "expense", -TransactionModel.amount),
                            (TransactionModel.type == "transfer", -TransactionModel.amount),
                            else_=0,
                        )
                    ),
                    0,
                ).label("delta"),
            )
            .where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.journal_entry_id.is_(None),
                TransactionModel.account_id.in_(account_ids) if account_ids else True,
            )
            .group_by(TransactionModel.account_id)
        )
    ).all()
    for account_id, delta in outgoing_rows:
        balances[account_id] = balances.get(account_id, Decimal("0")) + Decimal(str(delta or 0))

    incoming_transfer_rows = (
        await session.execute(
            select(
                TransactionModel.counter_account_id,
                func.coalesce(func.sum(TransactionModel.amount), 0).label("delta"),
            )
            .where(
                TransactionModel.ledger_id == ledger_id,
                TransactionModel.journal_entry_id.is_(None),
                TransactionModel.type == "transfer",
                TransactionModel.counter_account_id.is_not(None),
                TransactionModel.counter_account_id.in_(account_ids) if account_ids else True,
            )
            .group_by(TransactionModel.counter_account_id)
        )
    ).all()
    for account_id, delta in incoming_transfer_rows:
        if account_id is None:
            continue
        balances[account_id] = balances.get(account_id, Decimal("0")) + Decimal(str(delta or 0))

    journal_rows = (
        await session.execute(
            select(
                PostingModel.account_id,
                func.coalesce(func.sum(PostingModel.amount_signed), 0).label("delta"),
            )
            .select_from(PostingModel)
            .join(JournalEntryModel, PostingModel.journal_entry_id == JournalEntryModel.id)
            .where(
                JournalEntryModel.ledger_id == ledger_id,
                PostingModel.account_id.in_(account_ids) if account_ids else True,
            )
            .group_by(PostingModel.account_id)
        )
    ).all()
    for account_id, delta in journal_rows:
        balances[account_id] = balances.get(account_id, Decimal("0")) + Decimal(str(delta or 0))

    return balances


async def compute_single_account_balance(
    *,
    session,
    ledger_id: uuid.UUID,
    account: AccountModel,
) -> Decimal:
    """Balance for one account on a specific ledger."""
    balances = await compute_account_balances(
        session=session,
        ledger_id=ledger_id,
        accounts=[account],
    )
    return balances.get(account.id, Decimal("0"))

