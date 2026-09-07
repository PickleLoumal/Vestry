"""
Installment exposure helpers for credit utilization and balance-sheet analytics.
"""

from __future__ import annotations

import uuid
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
    stmt = select(InstallmentModel).where(InstallmentModel.ledger_id == ledger_id)
    if as_of is None:
        stmt = stmt.where(
            InstallmentModel.status == "active",
            InstallmentModel.installments_paid < InstallmentModel.installments_total,
        )
    else:
        created_before = datetime.combine(
            as_of + timedelta(days=1),
            time.min,
            tzinfo=UTC,
        )
        stmt = stmt.where(
            InstallmentModel.status.in_(("active", "completed")),
            InstallmentModel.start_date <= as_of,
            InstallmentModel.created_at < created_before,
        )
    if account_ids is not None:
        if not account_ids:
            return []
        stmt = stmt.where(InstallmentModel.account_id.in_(account_ids))

    rows = (await session.execute(stmt)).scalars().all()
    historical_paid_counts: dict[uuid.UUID, int] = {}
    if as_of is not None and rows:
        installment_ids = {row.id for row in rows}
        payment_stmt = select(InstallmentPaymentRequestModel).where(
            InstallmentPaymentRequestModel.ledger_id == ledger_id,
            InstallmentPaymentRequestModel.installment_id.in_(installment_ids),
        )
        payment_rows = (await session.execute(payment_stmt)).scalars().all()
        all_event_counts: dict[uuid.UUID, int] = {}
        as_of_event_counts: dict[uuid.UUID, int] = {}
        for payment in payment_rows:
            installment_id = payment.installment_id
            all_event_counts[installment_id] = (
                all_event_counts.get(installment_id, 0) + 1
            )
            if payment.payment_date <= as_of:
                as_of_event_counts[installment_id] = (
                    as_of_event_counts.get(installment_id, 0) + 1
                )
        for row in rows:
            initial_reported_progress = max(
                int(row.installments_paid or 0) - all_event_counts.get(row.id, 0),
                0,
            )
            historical_paid_counts[row.id] = (
                initial_reported_progress + as_of_event_counts.get(row.id, 0)
            )

    exposures: list[InstallmentExposure] = []
    for row in rows:
        remaining = compute_contractual_remaining_amount(
            row,
            installments_paid=historical_paid_counts.get(row.id),
        )
        if remaining <= 0:
            continue
        exposures.append(
            InstallmentExposure(
                installment_id=row.id,
                account_id=row.account_id,
                currency=row.currency,
                contractual_remaining_amount=remaining,
                name=row.name,
            )
        )
    return exposures
