"""Per-entry native account balances, independent of list filters/pagination."""

from decimal import Decimal

from sqlalchemy import func, select

from vestry.ledger.models import (
    CurrentTransactionModel,
    JournalEntryModel,
    PostingModel,
)
from vestry.ledger.services.account_balance import compute_account_balance_series


async def transaction_balances_after(*, session, account, transactions):
    dates = sorted({tx.date for tx in transactions})
    if not dates:
        return {}
    closing = await compute_account_balance_series(
        session=session,
        ledger_id=account.ledger_id,
        accounts=[account],
        as_of_dates=dates,
    )
    # Read every posted entry on the requested days, including entries hidden by
    # the caller's category filters or pagination. Sum all legs of one entry.
    rows = (
        await session.execute(
            select(
                JournalEntryModel.id,
                JournalEntryModel.occurred_at,
                func.sum(PostingModel.amount_signed),
            )
            .join(PostingModel, PostingModel.journal_entry_id == JournalEntryModel.id)
            .outerjoin(
                CurrentTransactionModel,
                CurrentTransactionModel.journal_entry_id == JournalEntryModel.id,
            )
            .where(
                JournalEntryModel.ledger_id == account.ledger_id,
                PostingModel.ledger_id == account.ledger_id,
                PostingModel.account_id == account.id,
                JournalEntryModel.status == "posted",
                JournalEntryModel.occurred_at.in_(dates),
            )
            .group_by(
                JournalEntryModel.id,
                CurrentTransactionModel.created_at,
                CurrentTransactionModel.id,
            )
            .order_by(
                JournalEntryModel.occurred_at.desc(),
                func.coalesce(
                    CurrentTransactionModel.created_at, JournalEntryModel.created_at
                ).desc(),
                func.coalesce(CurrentTransactionModel.id, JournalEntryModel.id).desc(),
            )
        )
    ).all()
    return balances_from_day_closes(account, closing, rows)


def balances_from_day_closes(account, closing, rows):
    """Walk each day's entries backwards from the canonical day close."""
    remaining = {day: values.get(account.id) for day, values in closing.items()}
    result = {}
    for journal_id, day, delta in rows:
        balance = remaining.get(day)
        # A date-only opening snapshot is end-of-day evidence, not evidence for
        # the ordering/balances of individual transactions on that opening day.
        if day == account.opening_balance_as_of:
            balance = None
        result[str(journal_id)] = balance
        if balance is not None:
            remaining[day] = balance - Decimal(str(delta))
    return result
