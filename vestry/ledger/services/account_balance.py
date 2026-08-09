"""Canonical per-account balance computation from posted Postings only."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, or_, select

from vestry.ledger.models import (
    AccountModel,
    JournalEntryModel,
    PostingModel,
)


def _current_effect_outside_opening_snapshot_clause(
    *,
    accounts: list[AccountModel],
    account_column,
    activity_date_column,
):
    """Select the current effect that is not already represented by a snapshot.

    A precise snapshot (one with ``opening_balance_recorded_at``) is corrected
    by subtracting the Journal revision that was current at snapshot time.  Its
    current revision must therefore be included in full here; the subtraction
    turns revisions into deltas and a terminal void into a reversal.
    """

    conditions = []
    for account in accounts:
        opening_date = getattr(account, "opening_balance_as_of", None)
        recorded_at = getattr(account, "opening_balance_recorded_at", None)
        if opening_date is None or recorded_at is not None:
            conditions.append(account_column == account.id)
        else:
            conditions.append(
                and_(
                    account_column == account.id,
                    activity_date_column > opening_date,
                )
            )
    return or_(*conditions) if conditions else False


def _revision_embedded_in_opening_snapshot_clause(
    *,
    accounts: list[AccountModel],
    account_column,
    activity_date_column,
    activity_recorded_at_column,
    activity_status_column,
    activity_status_changed_at_column,
):
    """Select the one Journal revision whose effect a precise snapshot embeds."""

    conditions = []
    for account in accounts:
        opening_date = getattr(account, "opening_balance_as_of", None)
        recorded_at = getattr(account, "opening_balance_recorded_at", None)
        if opening_date is None or recorded_at is None:
            continue
        conditions.append(
            and_(
                account_column == account.id,
                activity_date_column <= opening_date,
                activity_recorded_at_column <= recorded_at,
                or_(
                    activity_status_column == "posted",
                    activity_status_changed_at_column > recorded_at,
                ),
            )
        )
    return or_(*conditions) if conditions else False


async def compute_account_balances(
    *,
    session,
    ledger_id: uuid.UUID,
    accounts: list[AccountModel],
    as_of: date | None = None,
) -> dict[Any, Decimal]:
    """Compute account-currency balances through an optional business date."""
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
    if not account_ids:
        return balances
    journal_as_of_clause = (
        JournalEntryModel.occurred_at <= as_of if as_of is not None else True
    )

    journal_rows = (
        await session.execute(
            select(
                PostingModel.account_id,
                func.coalesce(func.sum(PostingModel.amount_signed), 0).label("delta"),
            )
            .select_from(PostingModel)
            .join(
                JournalEntryModel,
                PostingModel.journal_entry_id == JournalEntryModel.id,
            )
            .where(
                PostingModel.ledger_id == ledger_id,
                JournalEntryModel.ledger_id == ledger_id,
                JournalEntryModel.status == "posted",
                PostingModel.account_id.in_(account_ids),
                journal_as_of_clause,
                _current_effect_outside_opening_snapshot_clause(
                    accounts=eligible_accounts,
                    account_column=PostingModel.account_id,
                    activity_date_column=JournalEntryModel.occurred_at,
                ),
            )
            .group_by(PostingModel.account_id)
        )
    ).all()
    for account_id, delta in journal_rows:
        balances[account_id] = balances.get(account_id, Decimal("0")) + Decimal(
            str(delta or 0)
        )

    # A precise opening balance is a system-time snapshot of the economic
    # ledger.  Subtract the revision that was current at that instant.  Status
    # transition timestamps make that revision reconstructible even after it
    # has since been superseded or voided.
    precise_snapshot_accounts = [
        account
        for account in eligible_accounts
        if getattr(account, "opening_balance_as_of", None) is not None
        and getattr(account, "opening_balance_recorded_at", None) is not None
    ]
    if not precise_snapshot_accounts:
        return balances

    embedded_rows = (
        await session.execute(
            select(
                PostingModel.account_id,
                func.coalesce(func.sum(PostingModel.amount_signed), 0).label(
                    "embedded_delta"
                ),
            )
            .select_from(PostingModel)
            .join(
                JournalEntryModel,
                PostingModel.journal_entry_id == JournalEntryModel.id,
            )
            .where(
                PostingModel.ledger_id == ledger_id,
                JournalEntryModel.ledger_id == ledger_id,
                PostingModel.account_id.in_(account_ids),
                _revision_embedded_in_opening_snapshot_clause(
                    accounts=precise_snapshot_accounts,
                    account_column=PostingModel.account_id,
                    activity_date_column=JournalEntryModel.occurred_at,
                    activity_recorded_at_column=JournalEntryModel.created_at,
                    activity_status_column=JournalEntryModel.status,
                    activity_status_changed_at_column=(
                        JournalEntryModel.status_changed_at
                    ),
                ),
            )
            .group_by(PostingModel.account_id)
        )
    ).all()
    for account_id, embedded_delta in embedded_rows:
        balances[account_id] = balances.get(account_id, Decimal("0")) - Decimal(
            str(embedded_delta or 0)
        )

    return balances


async def compute_account_balance_series(
    *,
    session,
    ledger_id: uuid.UUID,
    accounts: list[AccountModel],
    as_of_dates: Sequence[date],
) -> dict[date, dict[Any, Decimal]]:
    """Compute many historical balances from one exact posting basis read."""

    dates = tuple(sorted(set(as_of_dates)))
    if not dates:
        return {}
    account_ids = {account.id for account in accounts}
    if not account_ids:
        return {as_of: {} for as_of in dates}

    current_rows = (
        await session.execute(
            select(
                PostingModel.account_id,
                JournalEntryModel.occurred_at,
                PostingModel.amount_signed,
            )
            .select_from(PostingModel)
            .join(
                JournalEntryModel,
                PostingModel.journal_entry_id == JournalEntryModel.id,
            )
            .where(
                PostingModel.ledger_id == ledger_id,
                JournalEntryModel.ledger_id == ledger_id,
                JournalEntryModel.status == "posted",
                PostingModel.account_id.in_(account_ids),
                JournalEntryModel.occurred_at <= dates[-1],
            )
        )
    ).all()
    current_by_account: dict[Any, list[tuple[date, Decimal]]] = {
        account_id: [] for account_id in account_ids
    }
    for account_id, occurred_at, amount_signed in current_rows:
        current_by_account[account_id].append(
            (occurred_at, Decimal(str(amount_signed)))
        )
    for rows in current_by_account.values():
        rows.sort(key=lambda item: item[0])

    precise_accounts = [
        account
        for account in accounts
        if getattr(account, "opening_balance_as_of", None) is not None
        and getattr(account, "opening_balance_recorded_at", None) is not None
    ]
    embedded_by_account: dict[Any, Decimal] = {}
    if precise_accounts:
        embedded_rows = (
            await session.execute(
                select(
                    PostingModel.account_id,
                    func.coalesce(func.sum(PostingModel.amount_signed), 0).label(
                        "embedded_delta"
                    ),
                )
                .select_from(PostingModel)
                .join(
                    JournalEntryModel,
                    PostingModel.journal_entry_id == JournalEntryModel.id,
                )
                .where(
                    PostingModel.ledger_id == ledger_id,
                    JournalEntryModel.ledger_id == ledger_id,
                    PostingModel.account_id.in_(account_ids),
                    _revision_embedded_in_opening_snapshot_clause(
                        accounts=precise_accounts,
                        account_column=PostingModel.account_id,
                        activity_date_column=JournalEntryModel.occurred_at,
                        activity_recorded_at_column=JournalEntryModel.created_at,
                        activity_status_column=JournalEntryModel.status,
                        activity_status_changed_at_column=(
                            JournalEntryModel.status_changed_at
                        ),
                    ),
                )
                .group_by(PostingModel.account_id)
            )
        ).all()
        embedded_by_account = {
            account_id: Decimal(str(delta or 0)) for account_id, delta in embedded_rows
        }

    result: dict[date, dict[Any, Decimal]] = {}
    for as_of in dates:
        balances: dict[Any, Decimal] = {}
        for account in accounts:
            opening_date = getattr(account, "opening_balance_as_of", None)
            if opening_date is not None and opening_date > as_of:
                continue
            recorded_at = getattr(account, "opening_balance_recorded_at", None)
            balance = Decimal(str(account.opening_balance or 0))
            for occurred_at, amount_signed in current_by_account[account.id]:
                if occurred_at > as_of:
                    break
                if (
                    opening_date is not None
                    and recorded_at is None
                    and occurred_at <= opening_date
                ):
                    continue
                balance += amount_signed
            if opening_date is not None and recorded_at is not None:
                balance -= embedded_by_account.get(account.id, Decimal("0"))
            balances[account.id] = balance
        result[as_of] = balances
    return result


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
