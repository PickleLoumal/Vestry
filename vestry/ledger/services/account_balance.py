"""
Unified per-account balance computation (legacy transactions + journal postings).

All user-visible balances for a ledger should flow through this module so account
APIs and analytics stay aligned.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, or_, select

from vestry.ledger.models import (
    AccountModel,
    JournalEntryModel,
    PostingModel,
    TransactionModel,
)


def _activity_after_opening_balance_clause(
    *,
    accounts: list[AccountModel],
    account_column,
    activity_date_column,
    activity_recorded_at_column,
):
    """Scope activity using both its economic date and system-recorded time.

    ``opening_balance_as_of`` remains the business-date boundary. For accounts
    created under the precise snapshot contract, activity recorded after the
    balance snapshot also counts even when the user backdates it to that date
    or earlier.
    """
    unrestricted_ids = []
    dated_conditions = []
    for account in accounts:
        opening_date = getattr(account, "opening_balance_as_of", None)
        if opening_date is None:
            unrestricted_ids.append(account.id)
            continue
        recorded_at = getattr(account, "opening_balance_recorded_at", None)
        activity_after_snapshot = activity_date_column > opening_date
        if recorded_at is not None:
            activity_after_snapshot = or_(
                activity_after_snapshot,
                activity_recorded_at_column > recorded_at,
            )
        dated_conditions.append(
            and_(
                account_column == account.id,
                activity_after_snapshot,
            )
        )
    if unrestricted_ids:
        dated_conditions.append(account_column.in_(unrestricted_ids))
    return or_(*dated_conditions) if dated_conditions else False


async def compute_account_balances(
    *,
    session,
    ledger_id: uuid.UUID,
    accounts: list[AccountModel],
    as_of: date | None = None,
) -> dict[Any, Decimal]:
    """Compute per-account balances in account currency (no FX), optionally as of a date."""
    eligible_accounts = [
        account
        for account in accounts
        if as_of is None
        or getattr(account, "opening_balance_as_of", None) is None
        or account.opening_balance_as_of <= as_of
    ]
    balances: dict[Any, Decimal] = {
        account.id: account.opening_balance for account in eligible_accounts
    }
    account_ids = set(balances.keys())
    transaction_as_of_clause = TransactionModel.date <= as_of if as_of is not None else True
    journal_as_of_clause = (
        JournalEntryModel.occurred_at <= as_of if as_of is not None else True
    )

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
                TransactionModel.account_id.in_(account_ids) if account_ids else False,
                transaction_as_of_clause,
                _activity_after_opening_balance_clause(
                    accounts=eligible_accounts,
                    account_column=TransactionModel.account_id,
                    activity_date_column=TransactionModel.date,
                    activity_recorded_at_column=TransactionModel.created_at,
                )
                if account_ids
                else True,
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
                TransactionModel.counter_account_id.in_(account_ids)
                if account_ids
                else False,
                transaction_as_of_clause,
                _activity_after_opening_balance_clause(
                    accounts=eligible_accounts,
                    account_column=TransactionModel.counter_account_id,
                    activity_date_column=TransactionModel.date,
                    activity_recorded_at_column=TransactionModel.created_at,
                )
                if account_ids
                else True,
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
                JournalEntryModel.status == "posted",
                PostingModel.account_id.in_(account_ids) if account_ids else False,
                journal_as_of_clause,
                _activity_after_opening_balance_clause(
                    accounts=eligible_accounts,
                    account_column=PostingModel.account_id,
                    activity_date_column=JournalEntryModel.occurred_at,
                    activity_recorded_at_column=JournalEntryModel.created_at,
                )
                if account_ids
                else True,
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
