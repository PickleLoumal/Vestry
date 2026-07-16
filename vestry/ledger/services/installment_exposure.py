"""
Installment exposure helpers for credit utilization and balance-sheet analytics.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select

from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.models import InstallmentModel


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
    currency: str = "HKD",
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


def compute_contractual_remaining_amount(row: InstallmentModel) -> Decimal:
    """
    Remaining contractual liability not yet reflected in posted ledger charges.

    The ledger only contains posted installment charges. For utilization and debt
    analytics we also need the unpaid future commitment implied by the installment
    contract itself.
    """
    paid_count = max(
        0, min(int(row.installments_paid or 0), int(row.installments_total or 0))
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
) -> list[InstallmentExposure]:
    stmt = select(InstallmentModel).where(
        InstallmentModel.ledger_id == ledger_id,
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
        remaining = compute_contractual_remaining_amount(row)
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
