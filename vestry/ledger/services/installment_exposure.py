"""
Installment exposure helpers for credit utilization and balance-sheet analytics.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select

from vestry.application.services.installment_policy import (
    persisted_installment_schedule,
)
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.models import InstallmentModel, InstallmentPaymentRequestModel


@dataclass(frozen=True)
class InstallmentExposure:
    installment_id: uuid.UUID
    account_id: uuid.UUID
    currency: str
    contractual_remaining_amount: Decimal
    name: str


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
    if as_of is not None:
        return (
            await load_installment_exposure_series(
                session=session,
                ledger_id=ledger_id,
                account_ids=account_ids,
                as_of_dates=(as_of,),
            )
        )[as_of]

    stmt = select(InstallmentModel).where(InstallmentModel.ledger_id == ledger_id)
    stmt = stmt.where(
        InstallmentModel.status == "active",
        InstallmentModel.installments_paid < InstallmentModel.installments_total,
    )
    if account_ids is not None:
        if not account_ids:
            return []
        stmt = stmt.where(InstallmentModel.account_id.in_(account_ids))

    rows = (await session.execute(stmt)).scalars().all()
    exposures: list[InstallmentExposure] = []
    for row in rows:
        exposure = _exposure_from_row(row)
        if exposure is not None:
            exposures.append(exposure)
    return exposures


async def load_installment_exposure_series(
    *,
    session,
    ledger_id,
    account_ids: set[uuid.UUID] | None = None,
    as_of_dates: Sequence[date],
) -> dict[date, list[InstallmentExposure]]:
    """Load exact historical installment exposure for many dates in two reads."""

    dates = tuple(sorted(set(as_of_dates)))
    if not dates:
        return {}
    if account_ids is not None and not account_ids:
        return {as_of: [] for as_of in dates}

    created_before = datetime.combine(
        dates[-1] + timedelta(days=1),
        time.min,
        tzinfo=UTC,
    )
    stmt = select(InstallmentModel).where(
        InstallmentModel.ledger_id == ledger_id,
        InstallmentModel.status.in_(("active", "completed")),
        InstallmentModel.start_date <= dates[-1],
        InstallmentModel.created_at < created_before,
    )
    if account_ids is not None:
        stmt = stmt.where(InstallmentModel.account_id.in_(account_ids))
    rows = (await session.execute(stmt)).scalars().all()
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
    payments_by_installment: dict[uuid.UUID, list[date]] = {
        installment_id: [] for installment_id in installment_ids
    }
    for payment in payment_rows:
        payments_by_installment[payment.installment_id].append(payment.payment_date)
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
        created_before_as_of = datetime.combine(
            as_of + timedelta(days=1),
            time.min,
            tzinfo=UTC,
        )
        for row in rows:
            if row.start_date > as_of or row.created_at >= created_before_as_of:
                continue
            paid_count = initial_progress[row.id] + sum(
                payment_date <= as_of
                for payment_date in payments_by_installment.get(row.id, ())
            )
            exposure = _exposure_from_row(row, installments_paid=paid_count)
            if exposure is not None:
                as_of_exposures.append(exposure)
        result[as_of] = as_of_exposures
    return result


def _exposure_from_row(
    row: InstallmentModel,
    *,
    installments_paid: int | None = None,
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
    )
