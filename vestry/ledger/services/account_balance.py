"""Canonical account-currency balances, composed and calculated in PostgreSQL."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, and_, case, cast, column, func, or_, select, true, values

from vestry.ledger.models import AccountModel, JournalEntryModel, PostingModel
from vestry.query_session import read_source


def account_balance_relation(
    *,
    ledger_id: uuid.UUID,
    as_of_dates: Sequence[date | None],
    account_ids: Sequence[uuid.UUID] | None = None,
):
    """Return a composable SELECT at the (business date, account) grain.

    A null business date includes all current posted activity. A dated legacy
    opening amount excludes activity through its opening day. A precise opening
    snapshot includes current revisions and subtracts the revisions embedded at
    its recorded instant; later revisions and voids thus contribute only their
    change. Both current and historical callers execute this same definition.
    """
    accounts = select(
        AccountModel.id.label("account_id"),
        AccountModel.opening_balance,
        AccountModel.opening_balance_as_of,
        AccountModel.opening_balance_recorded_at,
    ).where(AccountModel.ledger_id == ledger_id)
    if account_ids is not None:
        accounts = accounts.where(AccountModel.id.in_(account_ids))
    basis = accounts.cte()
    dates = (
        values(column("as_of", Date))
        .data([(cast(day, Date),) for day in dict.fromkeys(as_of_dates)])
        .cte()
    )
    entries = (
        select(
            PostingModel.account_id,
            PostingModel.amount_signed,
            JournalEntryModel.occurred_at,
            JournalEntryModel.created_at,
            JournalEntryModel.status,
            JournalEntryModel.status_changed_at,
        )
        .select_from(PostingModel)
        .join(JournalEntryModel, PostingModel.journal_entry_id == JournalEntryModel.id)
        .where(
            PostingModel.ledger_id == ledger_id,
            JournalEntryModel.ledger_id == ledger_id,
        )
        .subquery()
    )
    current = and_(
        entries.c.status == "posted",
        or_(dates.c.as_of.is_(None), entries.c.occurred_at <= dates.c.as_of),
        or_(
            basis.c.opening_balance_as_of.is_(None),
            basis.c.opening_balance_recorded_at.is_not(None),
            entries.c.occurred_at > basis.c.opening_balance_as_of,
        ),
    )
    embedded = and_(
        entries.c.occurred_at <= basis.c.opening_balance_as_of,
        entries.c.created_at <= basis.c.opening_balance_recorded_at,
        or_(
            entries.c.status == "posted",
            entries.c.status_changed_at > basis.c.opening_balance_recorded_at,
        ),
    )
    return (
        select(
            dates.c.as_of,
            basis.c.account_id,
            (
                basis.c.opening_balance
                + func.sum(case((current, entries.c.amount_signed), else_=0))
                - func.sum(case((embedded, entries.c.amount_signed), else_=0))
            ).label("balance"),
        )
        .select_from(basis)
        .join(dates, true())
        .outerjoin(entries, entries.c.account_id == basis.c.account_id)
        .where(
            or_(
                dates.c.as_of.is_(None),
                basis.c.opening_balance_as_of.is_(None),
                basis.c.opening_balance_as_of <= dates.c.as_of,
            )
        )
        .group_by(dates.c.as_of, basis.c.account_id, basis.c.opening_balance)
    )


async def compute_account_balances(
    *,
    session,
    ledger_id: uuid.UUID,
    accounts: list[AccountModel],
    as_of: date | None = None,
) -> dict[Any, Decimal]:
    """Read account balances from the caller's persisted transaction state."""
    series = await compute_account_balance_series(
        session=session, ledger_id=ledger_id, accounts=accounts, as_of_dates=(as_of,)
    )
    return series[as_of]


async def compute_account_balance_series(
    *,
    session,
    ledger_id: uuid.UUID,
    accounts: list[AccountModel],
    as_of_dates: Sequence[date | None],
) -> dict[date | None, dict[Any, Decimal]]:
    """Read each immutable balance basis once within the existing query lifetime."""
    dates = tuple(sorted(set(as_of_dates), key=lambda day: day or date.min))
    result = {day: {} for day in dates}
    if not result or not accounts:
        return result
    account_ids = tuple(sorted({account.id for account in accounts}))

    async def load():
        rows = await session.execute(
            account_balance_relation(
                ledger_id=ledger_id, account_ids=account_ids, as_of_dates=dates
            )
        )
        return tuple(rows.all())

    rows, _ = await read_source(
        ("account_balance_series", ledger_id, account_ids, dates), load
    )
    for day, account_id, balance in rows:
        result[day][account_id] = balance
    return result


async def compute_single_account_balance(
    *,
    session,
    ledger_id: uuid.UUID,
    account: AccountModel,
) -> Decimal:
    balances = await compute_account_balances(
        session=session, ledger_id=ledger_id, accounts=[account]
    )
    return balances.get(account.id, Decimal("0"))
