"""Explicit, approved backfill against dated balance evidence.

Ordinary imports remain movements. Backfill is opt-in and requires an observed
balance for every affected account; it never emits a compensating transaction.
"""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select

from vestry.ledger.models import (
    AccountBalanceObservationModel,
    AccountModel,
    JournalEntryModel,
    PostingModel,
)
from vestry.ledger.services.account_balance import compute_account_balance_series


async def capture_backfill_basis(session, ledger_id, normalized):
    ids = [p.account_id for p in normalized["journal_spec"].postings]
    # Account locks are already held by the canonical writer's normalization.
    accounts = list(
        (
            await session.scalars(
                select(AccountModel).where(
                    AccountModel.ledger_id == ledger_id,
                    AccountModel.id.in_(ids),
                    AccountModel.is_system.is_(False),
                )
            )
        ).all()
    )
    observations = list(
        (
            await session.scalars(
                select(AccountBalanceObservationModel)
                .where(
                    AccountBalanceObservationModel.ledger_id == ledger_id,
                    AccountBalanceObservationModel.account_id.in_(
                        [a.id for a in accounts]
                    ),
                )
                .order_by(
                    AccountBalanceObservationModel.account_id,
                    AccountBalanceObservationModel.as_of.desc(),
                    AccountBalanceObservationModel.recorded_at.desc(),
                )
                .distinct(AccountBalanceObservationModel.account_id)
            )
        ).all()
    )
    by_account = {o.account_id: o for o in observations}
    for account in accounts:
        if (
            account.id not in by_account
            and account.opening_balance_as_of is not None
            and account.opening_balance_recorded_at is not None
        ):
            # New accounts already hold a precise observation. Preserve it
            # before their first approved backfill changes the technical basis.
            observation = AccountBalanceObservationModel(
                id=uuid4(),
                ledger_id=ledger_id,
                account_id=account.id,
                as_of=account.opening_balance_as_of,
                balance=account.opening_balance,
                currency=account.currency,
                source="opening",
                source_ref=f"opening:{account.id}",
                recorded_at=account.opening_balance_recorded_at,
            )
            session.add(observation)
            observations.append(observation)
            by_account[account.id] = observation
    await session.flush()
    balances = await compute_account_balance_series(
        session=session,
        ledger_id=ledger_id,
        accounts=accounts,
        as_of_dates=[o.as_of for o in observations],
    )
    basis = []
    for account in accounts:
        observation = by_account.get(account.id)
        if (
            observation is None
            or normalized["journal_spec"].occurred_at > observation.as_of
        ):
            raise ValueError(
                "Backfill requires a balance observation after the movement "
                "for every account"
            )
        if balances[observation.as_of].get(account.id) != observation.balance:
            raise ValueError(
                "Observed balance has unresolved changes; diagnose before backfilling"
            )
        basis.append((account, observation))
    return basis


async def apply_backfill_basis(session, ledger_id, basis, transaction_id):
    if not basis:
        return
    rows = (
        await session.execute(
            select(
                PostingModel.account_id,
                func.min(JournalEntryModel.occurred_at),
                func.sum(PostingModel.amount_signed),
            )
            .join(
                JournalEntryModel, PostingModel.journal_entry_id == JournalEntryModel.id
            )
            .join(
                AccountBalanceObservationModel,
                AccountBalanceObservationModel.account_id == PostingModel.account_id,
            )
            .where(
                PostingModel.ledger_id == ledger_id,
                JournalEntryModel.ledger_id == ledger_id,
                JournalEntryModel.status == "posted",
                AccountBalanceObservationModel.id.in_([o.id for _, o in basis]),
                JournalEntryModel.occurred_at <= AccountBalanceObservationModel.as_of,
            )
            .group_by(PostingModel.account_id)
        )
    ).all()
    deltas = {aid: (first, Decimal(amount)) for aid, first, amount in rows}
    for account, observation in basis:
        first, amount = deltas[account.id]
        prior = {
            "amount": str(account.opening_balance),
            "as_of": str(account.opening_balance_as_of),
            "recorded_at": str(account.opening_balance_recorded_at),
        }
        account.opening_balance = observation.balance - amount
        account.opening_balance_as_of = min(
            account.opening_balance_as_of or first, first - timedelta(days=1)
        )
        account.opening_balance_recorded_at = None
        session.add(
            AccountBalanceObservationModel(
                ledger_id=ledger_id,
                account_id=account.id,
                as_of=observation.as_of,
                balance=observation.balance,
                currency=account.currency,
                source="historical_import",
                source_ref=str(transaction_id),
                details={"prior_opening": prior, "observation_id": str(observation.id)},
            )
        )
    await session.flush()
