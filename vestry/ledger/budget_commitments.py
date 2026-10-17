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
    by_root: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    unscoped: list[dict[str, Any]] = field(default_factory=list)
    fixed_transaction_ids: set[str] = field(default_factory=set)
    unavailable_roots: set[str] = field(default_factory=set)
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
            )
    result = BudgetCommitments(
        available=as_of == current_date and start <= as_of <= end
    )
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
    rates: dict[str, Decimal] = {}

    async def add(root, key, due, amount, source_currency, kind, tags):
        if key in seen or key in posted_refs or not start <= due <= end:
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
                result.unavailable_roots.add(root or "")
                return
        converted = Decimal(amount) * rates[source_currency]
        if not converted.is_finite() or converted < 0:
            raise ValueError("Budget commitment requires a finite nonnegative amount")
        target = result.by_root.setdefault(root, []) if root else result.unscoped
        target.append(
            {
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
        if any(
            p.paused_from <= as_of and (p.resumed_on is None or as_of < p.resumed_on)
            for p in row_pauses
        ):
            continue
        posted_dates = {b.due_date for b in bindings if b.subscription_id == row.id}
        row_revisions = tuple(
            schedule_revision_from_model(r)
            for r in revisions
            if r.subscription_id == row.id
        )
        if sum(r.effective_until is None for r in row_revisions) != 1:
            result.unavailable_roots.add(root or "")
            continue
        for occurrence in project_occurrences(
            subscription_id=str(row.id),
            revisions=row_revisions,
            start=start,
            end=end,
            pauses=row_pauses,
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
            result.unavailable_roots.add(root or "")
            continue
        for entry in persisted_installment_schedule(vars(row)):
            if entry["sequence"] <= row.installments_paid:
                continue
            # Canonical posting puts principal in the contract category, whereas
            # the separate finance fee has no category. Do not assign it here.
            if not row.exclude_from_budget:
                await add(
                    root,
                    f"installment:{row.id}:{entry['sequence']}",
                    date.fromisoformat(entry["due_date"]),
                    Decimal(entry["principal"]),
                    row.currency,
                    "installment",
                    row.tags,
                )
            if Decimal(entry["fee"]) > 0:
                await add(
                    None,
                    f"installment_fee:{row.id}:{entry['sequence']}",
                    date.fromisoformat(entry["due_date"]),
                    Decimal(entry["fee"]),
                    row.currency,
                    "installment",
                    [],  # Canonical fee posting is always untagged.
                )
    return result
