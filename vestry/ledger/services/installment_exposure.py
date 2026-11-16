"""
Installment exposure helpers for credit utilization and balance-sheet analytics.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import String, cast, func, or_, select

from vestry.application.services.installment_policy import (
    persisted_installment_schedule,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.installment_postings import (
    conversion_occurrence,
    installment_postings,
)
from vestry.ledger.models import (
    CurrentTransactionModel,
    InstallmentModel,
    InstallmentPaymentRequestModel,
)
from vestry.query_session import read_source


@dataclass(frozen=True)
class InstallmentExposure:
    installment_id: uuid.UUID
    account_id: uuid.UUID
    currency: str
    contractual_remaining_amount: Decimal
    name: str
    history_available: bool = True


def compute_credit_card_current_balance(
    *,
    ledger_balance: Decimal,
    installment_outstanding_amount: Decimal,
    currency: str,
) -> Decimal:
    """
    Credit-card current balance semantics shown to users.

    `ledger_balance` is the posted/accounting balance already in the ledger.
    `installment_outstanding_amount` is the unpaid contractual installment
    commitment that still occupies credit line but may not yet be posted.
    """
    effective = Decimal(str(ledger_balance)) - max(
        Decimal(str(installment_outstanding_amount)),
        Decimal("0.00"),
    )
    return quantize_currency_amount(effective, currency)


def compute_contractual_remaining_amount(
    row: InstallmentModel,
    *,
    installments_paid: int | None = None,
) -> Decimal:
    """
    Remaining contractual liability not yet reflected in posted ledger charges.

    The ledger only contains posted installment charges. For utilization and debt
    analytics we also need the unpaid future commitment implied by the installment
    contract itself.
    """
    raw_paid_count = (
        int(row.installments_paid or 0)
        if installments_paid is None
        else int(installments_paid)
    )
    paid_count = max(0, min(raw_paid_count, int(row.installments_total or 0)))
    if getattr(row, "schedule_snapshot", None) is not None:
        return sum(
            (
                Decimal(entry["total"])
                for entry in persisted_installment_schedule(vars(row))[paid_count:]
            ),
            Decimal(0),
        )
    if paid_count >= int(row.installments_total or 0):
        return quantize_currency_amount(Decimal("0"), row.currency)
    paid_amount = Decimal(str(row.installment_amount or 0)) * Decimal(paid_count)
    remaining = Decimal(str(row.total_amount or 0)) - paid_amount
    return max(
        quantize_currency_amount(remaining, row.currency),
        quantize_currency_amount(Decimal("0"), row.currency),
    )


async def load_active_installment_exposures(
    *,
    session,
    ledger_id,
    account_ids: set[uuid.UUID] | None = None,
    as_of: date | None = None,
) -> list[InstallmentExposure]:
    day = as_of or ledger_business_date()
    return (
        await load_installment_exposure_series(
            session=session,
            ledger_id=ledger_id,
            account_ids=account_ids,
            as_of_dates=(day,),
        )
    )[day]


async def load_installment_exposure_series(
    *,
    session,
    ledger_id,
    account_ids: set[uuid.UUID] | None = None,
    as_of_dates: Sequence[date],
) -> dict[date, list[InstallmentExposure]]:
    """Reconstruct progress from dated, currently posted charge occurrences.

    Recording time is not the contract start date. Unattributed reported progress
    is known only at its observation date, never projected into earlier months.
    """

    dates = tuple(sorted(set(as_of_dates)))
    if not dates:
        return {}
    if account_ids is not None and not account_ids:
        return {as_of: [] for as_of in dates}

    async def load():
        series = await _load_installment_exposure_series(
            session=session, ledger_id=ledger_id, account_ids=account_ids, dates=dates
        )
        return tuple((day, tuple(exposures)) for day, exposures in series.items())

    series, _ = await read_source(
        (
            "installment_exposure_series",
            ledger_id,
            None if account_ids is None else tuple(sorted(account_ids)),
            dates,
        ),
        load,
    )
    return {day: list(exposures) for day, exposures in series}


async def _load_installment_exposure_series(*, session, ledger_id, account_ids, dates):
    postings = installment_postings(ledger_id).subquery()
    conversions = (
        select(
            postings.c.installment_id,
            func.min(postings.c.posted_on).label("effective_date"),
        )
        .where(conversion_occurrence(postings.c.installment_id, postings.c.occurrence))
        .group_by(postings.c.installment_id)
        .subquery()
    )
    effective_date = func.coalesce(
        conversions.c.effective_date, InstallmentModel.start_date
    )
    stmt = (
        select(InstallmentModel, effective_date)
        .outerjoin(
            conversions,
            conversions.c.installment_id == cast(InstallmentModel.id, String),
        )
        .where(
            InstallmentModel.ledger_id == ledger_id,
            InstallmentModel.status.in_(("active", "completed")),
            effective_date <= dates[-1],
        )
    )
    if account_ids is not None:
        stmt = stmt.where(InstallmentModel.account_id.in_(account_ids))
    plans = (await session.execute(stmt)).all()
    rows = [row for row, _effective_date in plans]
    if not rows:
        return {as_of: [] for as_of in dates}

    installment_ids = {row.id for row in rows}
    payment_rows = (
        (
            await session.execute(
                select(InstallmentPaymentRequestModel).where(
                    InstallmentPaymentRequestModel.ledger_id == ledger_id,
                    InstallmentPaymentRequestModel.installment_id.in_(installment_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    source_ids = {
        row.source_transaction_id for row in rows if row.source_transaction_id
    }
    charges = (
        (
            await session.execute(
                select(CurrentTransactionModel).where(
                    CurrentTransactionModel.ledger_id == ledger_id,
                    or_(
                        (CurrentTransactionModel.source_type == "installment")
                        & CurrentTransactionModel.source_id.in_(
                            [str(i) for i in installment_ids]
                        )
                        & (CurrentTransactionModel.entry_kind == "installment_charge"),
                        CurrentTransactionModel.id.in_(source_ids),
                        CurrentTransactionModel.id.in_(
                            [p.transaction_id for p in payment_rows]
                        ),
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    charges_by_id = {charge.id: charge for charge in charges}
    occurrences: dict[uuid.UUID, dict[uuid.UUID, date]] = {
        i: {} for i in installment_ids
    }
    for charge in charges:
        if (
            charge.source_type == "installment"
            and charge.entry_kind == "installment_charge"
        ):
            plan_id = uuid.UUID(str(charge.source_id))
            if plan_id in occurrences:
                occurrences[plan_id][charge.id] = charge.date
    for payment in payment_rows:
        charge = charges_by_id.get(payment.transaction_id)
        if charge is not None:
            occurrences[payment.installment_id][charge.id] = charge.date
    for row in rows:
        source = charges_by_id.get(row.source_transaction_id)
        # A linked source can own the first already-recorded period. It must
        # not manufacture progress for a plan created with zero paid periods.
        if source is not None and int(row.installments_paid or 0) > len(
            occurrences[row.id]
        ):
            occurrences[row.id][source.id] = source.date
    payments_by_installment = {
        i: list(items.values()) for i, items in occurrences.items()
    }
    for payment_dates in payments_by_installment.values():
        payment_dates.sort()

    initial_progress = {
        row.id: max(
            int(row.installments_paid or 0)
            - len(payments_by_installment.get(row.id, ())),
            0,
        )
        for row in rows
    }
    result: dict[date, list[InstallmentExposure]] = {}
    for as_of in dates:
        as_of_exposures: list[InstallmentExposure] = []
        for row, activated_on in plans:
            if activated_on > as_of:
                continue
            history_available = not initial_progress[
                row.id
            ] or as_of >= ledger_business_date(row.created_at)
            paid_count = (initial_progress[row.id] if history_available else 0) + sum(
                payment_date <= as_of
                for payment_date in payments_by_installment.get(row.id, ())
            )
            exposure = _exposure_from_row(
                row, installments_paid=paid_count, history_available=history_available
            )
            if exposure is not None:
                as_of_exposures.append(exposure)
        result[as_of] = as_of_exposures
    return result


def _exposure_from_row(
    row: InstallmentModel,
    *,
    installments_paid: int | None = None,
    history_available: bool = True,
) -> InstallmentExposure | None:
    remaining = compute_contractual_remaining_amount(
        row,
        installments_paid=installments_paid,
    )
    if remaining <= 0:
        return None
    return InstallmentExposure(
        installment_id=row.id,
        account_id=row.account_id,
        currency=row.currency,
        contractual_remaining_amount=remaining,
        name=row.name,
        history_available=history_available,
    )
