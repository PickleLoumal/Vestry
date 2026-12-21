"""Read current, identifiable budget obligations without creating transactions.

Schedules are current-state records, not historical commitment snapshots. Readers
must explicitly mark historical as-of requests unavailable instead of backfilling.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from vestry.application.services.installment_policy import (
    installment_occurrence_key,
    installment_posting_reference,
    persisted_installment_schedule,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    CurrentTransactionModel,
    InstallmentModel,
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
)
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.ledger.subscription_recurrence import (
    SubscriptionPauseInterval,
    project_occurrences,
)
from vestry.ledger.subscription_schedule_store import schedule_revision_from_model
from vestry.ledger.tag_query import extract_business_tag_from_stored


@dataclass
class BudgetCommitments:
    occurrences: list[dict[str, Any]] = field(default_factory=list)
    fixed_transaction_ids: set[str] = field(default_factory=set)
    available: bool = True


def category_root(category_id: Any, categories: dict) -> str | None:
    seen = set()
    row = categories.get(category_id)
    while row is not None and row.id not in seen:
        seen.add(row.id)
        if row.type != "expense" or not row.is_budgetable:
            return None
        if row.parent_id is None:
            return str(row.id)
        row = categories.get(row.parent_id)
    return None


async def load_budget_commitments(
    *,
    session,
    ledger_id,
    categories: dict,
    start: date,
    end: date,
    as_of: date,
    current_date: date,
    currency: str,
    fx_service,
    account_id: str | None = None,
    respect_budget_exclusion: bool = True,
) -> BudgetCommitments:
    if session is None:
        async with session_scope() as read_session:
            return await load_budget_commitments(
                session=read_session,
                ledger_id=ledger_id,
                categories=categories,
                start=start,
                end=end,
                as_of=as_of,
                current_date=current_date,
                currency=currency,
                fx_service=fx_service,
                account_id=account_id,
                respect_budget_exclusion=respect_budget_exclusion,
            )
    result = BudgetCommitments(available=as_of == current_date and as_of <= end)
    transactions = list(
        (
            await session.execute(
                select(CurrentTransactionModel).where(
                    CurrentTransactionModel.ledger_id == ledger_id,
                    CurrentTransactionModel.source_type.in_(
                        ["subscription", "installment", "installment_fee"]
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    result.fixed_transaction_ids.update(str(row.id) for row in transactions)
    # Even an excluded or reclassified posted occurrence is already settled: do
    # not reintroduce it as a pending expense. Actuals use canonical posted flows.
    posted_refs = {row.external_ref for row in transactions if row.external_ref}
    subscriptions = list(
        (
            await session.execute(
                select(SubscriptionModel).where(
                    SubscriptionModel.ledger_id == ledger_id,
                    *(
                        [SubscriptionModel.account_id == account_id]
                        if account_id
                        else []
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    ids = [row.id for row in subscriptions]
    bindings = (
        list(
            (
                await session.execute(
                    select(SubscriptionOccurrenceBindingModel).where(
                        SubscriptionOccurrenceBindingModel.subscription_id.in_(ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        if ids
        else []
    )
    result.fixed_transaction_ids.update(str(row.transaction_id) for row in bindings)
    if not result.available:
        return result
    revisions = (
        list(
            (
                await session.execute(
                    select(SubscriptionScheduleRevisionModel).where(
                        SubscriptionScheduleRevisionModel.subscription_id.in_(ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        if ids
        else []
    )
    pauses = (
        list(
            (
                await session.execute(
                    select(SubscriptionPauseModel).where(
                        SubscriptionPauseModel.subscription_id.in_(ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        if ids
        else []
    )
    seen: set[str] = set()
    rates: dict[str, Decimal | None] = {}

    async def add(
        root, key, due, amount, source_currency, kind, tags, *, posting_ref=None
    ):
        if (
            key in seen
            or (posting_ref or key) in posted_refs
            or not start <= due <= end
        ):
            return
        seen.add(key)
        if source_currency not in rates:
            # Future rates do not exist: value known obligations at the as-of FX.
            try:
                rates[source_currency] = (
                    await fx_service.get_rate(
                        source_currency,
                        currency,
                        as_of=as_of,
                        session=session,
                        ledger_id=ledger_id,
                    )
                    if source_currency.upper() != currency.upper()
                    else Decimal(1)
                )
            except MissingFxRatesError:
                rates[source_currency] = None
        rate = rates[source_currency]
        converted = Decimal(amount) * rate if rate is not None else None
        if converted is not None and (not converted.is_finite() or converted < 0):
            raise ValueError("Budget commitment requires a finite nonnegative amount")
        result.occurrences.append(
            {
                "category_id": root,
                "occurrence_key": key,
                "due_date": due,
                "amount": converted,
                "source": kind,
                "business_tag": extract_business_tag_from_stored(tags or []),
            }
        )

    for row in subscriptions:
        root = category_root(row.category_id, categories)
        row_pauses = [
            SubscriptionPauseInterval(p.paused_from, p.resumed_on)
            for p in pauses
            if p.subscription_id == row.id
        ]
        posted_dates = {b.due_date for b in bindings if b.subscription_id == row.id}
        row_revisions = tuple(
            schedule_revision_from_model(r)
            for r in revisions
            if r.subscription_id == row.id
        )
        if sum(r.effective_until is None for r in row_revisions) != 1:
            result.occurrences.append(
                {
                    "category_id": root,
                    "business_tag": extract_business_tag_from_stored(row.tags or []),
                    "due_date": None,
                    "amount": None,
                }
            )
            continue
        for occurrence in project_occurrences(
            subscription_id=str(row.id),
            revisions=row_revisions,
            start=start,
            end=end,
            pauses=row_pauses,
            as_of=as_of,
        ):
            if occurrence.due_date not in posted_dates:
                await add(
                    root,
                    occurrence.occurrence_key,
                    occurrence.due_date,
                    row.amount,
                    row.currency,
                    "subscription",
                    row.tags,
                )

    installments = list(
        (
            await session.execute(
                select(InstallmentModel).where(
                    InstallmentModel.ledger_id == ledger_id,
                    *(
                        [InstallmentModel.account_id == account_id]
                        if account_id
                        else []
                    ),
                    InstallmentModel.status.in_(["active", "needs_repair"]),
                )
            )
        )
        .scalars()
        .all()
    )
    for row in installments:
        root = category_root(row.category_id, categories)
        if row.status == "needs_repair":
            result.occurrences.append(
                {
                    "category_id": root,
                    "business_tag": extract_business_tag_from_stored(row.tags or []),
                    "due_date": None,
                    "amount": None,
                }
            )
            continue
        for entry in persisted_installment_schedule(vars(row)):
            if entry["sequence"] <= row.installments_paid:
                continue
            # Canonical posting puts principal in the contract category, whereas
            # the separate finance fee has no category. Do not assign it here.
            due = date.fromisoformat(entry["due_date"])
            number = entry["sequence"]
            for fee in (False, True):
                if not fee and respect_budget_exclusion and row.exclude_from_budget:
                    continue
                amount = Decimal(entry["fee" if fee else "principal"])
                if not amount:
                    continue
                await add(
                    None if fee else root,
                    installment_occurrence_key(str(row.id), number, due, fee=fee),
                    due,
                    amount,
                    row.currency,
                    "installment",
                    [] if fee else row.tags,
                    posting_ref=installment_posting_reference(
                        str(row.id), number, fee=fee
                    ),
                )
    return result
