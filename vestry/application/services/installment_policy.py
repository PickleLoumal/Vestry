"""
Shared installment policy helpers for tenor, frequency, and fee allocation.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

from vestry.ledger.currencies import currency_quantum, quantize_currency_amount

INSTALLMENT_TENOR_PRESETS: tuple[int, ...] = (3, 6, 12, 24)
ALLOWED_INSTALLMENT_FREQUENCIES = frozenset({"weekly", "monthly", "yearly"})
_ZERO = Decimal("0")


@dataclass(frozen=True)
class ValidatedInstallmentContract:
    """Normalized monetary terms for an immutable installment contract."""

    total_amount: Decimal
    original_amount: Decimal
    installment_amount: Decimal
    fee_total: Decimal
    fee_per_period: Decimal


@dataclass(frozen=True)
class InstallmentPaymentAllocation:
    total: Decimal
    principal: Decimal
    fee: Decimal


def _decimal(value: Decimal | float | int | str) -> Decimal:
    return Decimal(str(value))


def quantize_money(
    value: Decimal | float | int | str,
    *,
    currency: str = "HKD",
) -> Decimal:
    return quantize_currency_amount(_decimal(value), currency)


def _quantize_non_negative_money(
    value: Decimal | float | int | str,
    *,
    field_name: str,
    currency: str,
) -> Decimal:
    decimal_value = _decimal(value)
    if decimal_value < _ZERO:
        raise ValueError(f"{field_name} must be non-negative")
    return quantize_currency_amount(decimal_value, currency)


def normalize_frequency(frequency: str | None) -> str:
    normalized = (frequency or "monthly").strip().lower()
    if normalized in ALLOWED_INSTALLMENT_FREQUENCIES:
        return normalized
    return "monthly"


def validate_installment_tenor(installments_total: int) -> int:
    tenor = int(installments_total)
    if tenor not in INSTALLMENT_TENOR_PRESETS:
        allowed = ", ".join(str(item) for item in INSTALLMENT_TENOR_PRESETS)
        raise ValueError(f"installments_total must be one of: {allowed}")
    return tenor


def derive_fee_inputs(
    *,
    installments_total: int,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str = "HKD",
) -> tuple[Decimal, Decimal]:
    validate_installment_tenor(installments_total)
    if fee_total is not None and fee_per_period is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
            currency=currency,
        )
        per_period = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
            currency=currency,
        )
        implied_total = quantize_money(
            per_period * Decimal(installments_total),
            currency=currency,
        )
        if abs(implied_total - total) > currency_quantum(currency):
            raise ValueError(
                "fee_total and fee_per_period differ by more than "
                f"{currency_quantum(currency)}"
            )
        return (total, per_period)

    if fee_total is None and fee_per_period is None:
        return (_ZERO, _ZERO)

    if fee_total is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
            currency=currency,
        )
        per_period = (total / Decimal(installments_total)).quantize(
            currency_quantum(currency),
            rounding=ROUND_DOWN,
        )
        return (total, per_period)

    per_period = _quantize_non_negative_money(
        fee_per_period or _ZERO,
        field_name="fee_per_period",
        currency=currency,
    )
    total = quantize_money(
        per_period * Decimal(installments_total),
        currency=currency,
    )
    return (total, per_period)


def validate_installment_contract(
    *,
    installments_total: int,
    total_amount: Decimal | float | int | str,
    original_amount: Decimal | float | int | str | None,
    installment_amount: Decimal | float | int | str,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str = "HKD",
) -> ValidatedInstallmentContract:
    """Validate the cash contract instead of accepting unrelated amount fields.

    ``total_amount`` is the contractual cash repayment (principal plus fees),
    while ``installment_amount`` is the ordinary period amount. Only the final
    period may differ, and only to absorb currency rounding.
    """

    tenor = validate_installment_tenor(installments_total)
    total = quantize_money(total_amount, currency=currency)
    per_period = quantize_money(installment_amount, currency=currency)
    if total <= _ZERO:
        raise ValueError("total_amount must be positive")
    if per_period <= _ZERO:
        raise ValueError("installment_amount must be positive")

    normalized_fee_total, normalized_fee_per_period = derive_fee_inputs(
        installments_total=tenor,
        fee_total=fee_total,
        fee_per_period=fee_per_period,
        currency=currency,
    )
    if original_amount is not None:
        principal = quantize_money(original_amount, currency=currency)
        if principal <= _ZERO:
            raise ValueError("original_amount must be positive")
        if total != quantize_money(
            principal + normalized_fee_total,
            currency=currency,
        ):
            raise ValueError("total_amount must equal original_amount plus fee_total")
    else:
        if normalized_fee_total >= total:
            raise ValueError("fee_total must be less than total_amount")
        principal = quantize_money(
            total - normalized_fee_total,
            currency=currency,
        )

    expected_regular_amount = quantize_money(
        total / Decimal(tenor),
        currency=currency,
    )
    if abs(per_period - expected_regular_amount) > currency_quantum(currency):
        raise ValueError(
            "installment_amount must equal the rounded regular repayment amount"
        )

    final_amount = quantize_money(
        total - per_period * Decimal(max(tenor - 1, 0)),
        currency=currency,
    )
    if final_amount <= _ZERO:
        raise ValueError("final installment amount must be positive")

    return ValidatedInstallmentContract(
        total_amount=total,
        original_amount=principal,
        installment_amount=per_period,
        fee_total=normalized_fee_total,
        fee_per_period=normalized_fee_per_period,
    )


def scheduled_installment_amount(
    *,
    total_amount: Decimal | float | int | str,
    regular_amount: Decimal | float | int | str,
    installments_total: int,
    payment_number: int,
    currency: str = "HKD",
) -> Decimal:
    """Return the exact amount for a 1-based payment number.

    The regular amount applies to every period except the final one, which
    absorbs the contract's cent-rounding remainder.
    """

    tenor = validate_installment_tenor(installments_total)
    if payment_number < 1 or payment_number > tenor:
        raise ValueError("payment_number must be within the installment tenor")
    total = quantize_money(total_amount, currency=currency)
    regular = quantize_money(regular_amount, currency=currency)
    if payment_number < tenor:
        return regular
    return quantize_money(
        total - regular * Decimal(tenor - 1),
        currency=currency,
    )


def derive_first_due_date(
    *,
    next_due_date: date,
    frequency: str,
    installments_paid: int,
) -> date:
    """Reconstruct a stable first-due anchor from legacy progress data."""

    paid = int(installments_paid)
    if paid < 0:
        raise ValueError("installments_paid must be non-negative")
    if paid == 0:
        return next_due_date

    normalized = normalize_frequency(frequency)
    if normalized == "weekly":
        candidate = date.fromordinal(next_due_date.toordinal() - 7 * paid)
    else:
        months = paid * (12 if normalized == "yearly" else 1)
        month_index = next_due_date.year * 12 + next_due_date.month - 1 - months
        year, zero_based_month = divmod(month_index, 12)
        month = zero_based_month + 1
        next_is_month_end = (
            next_due_date.day
            == calendar.monthrange(next_due_date.year, next_due_date.month)[1]
        )
        day = (
            calendar.monthrange(year, month)[1]
            if next_is_month_end
            else min(next_due_date.day, calendar.monthrange(year, month)[1])
        )
        candidate = date(year, month, day)

    if scheduled_due_date(
        anchor_date=candidate,
        frequency=normalized,
        payment_number=paid + 1,
    ) != next_due_date:
        raise ValueError("next_due_date cannot be reconciled to a first due anchor")
    return candidate


def scheduled_due_date(
    *,
    anchor_date: date,
    frequency: str,
    payment_number: int,
) -> date:
    """Return the due date for a 1-based payment while preserving its anchor.

    Month-end and leap-day contracts are derived from the original first due
    date rather than from the previously clamped date, preventing date drift.
    """

    if payment_number < 1:
        raise ValueError("payment_number must be positive")
    offset = payment_number - 1
    normalized = normalize_frequency(frequency)
    if normalized == "weekly":
        return date.fromordinal(anchor_date.toordinal() + 7 * offset)
    months = offset * (12 if normalized == "yearly" else 1)
    month_index = anchor_date.month - 1 + months
    year = anchor_date.year + month_index // 12
    month = month_index % 12 + 1
    anchor_is_month_end = (
        anchor_date.day
        == calendar.monthrange(
            anchor_date.year,
            anchor_date.month,
        )[1]
    )
    day = (
        calendar.monthrange(year, month)[1]
        if anchor_is_month_end
        else min(anchor_date.day, calendar.monthrange(year, month)[1])
    )
    return date(year, month, day)


def resolve_installment_payment(
    *,
    total_amount: Decimal | float | int | str,
    regular_amount: Decimal | float | int | str,
    installments_total: int,
    payment_number: int,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str = "HKD",
) -> InstallmentPaymentAllocation:
    """Allocate one scheduled cash payment between principal and fee."""

    payment_total = scheduled_installment_amount(
        total_amount=total_amount,
        regular_amount=regular_amount,
        installments_total=installments_total,
        payment_number=payment_number,
        currency=currency,
    )
    fee = resolve_fee_amount_for_payment(
        installments_total=installments_total,
        payment_number=payment_number,
        fee_total=fee_total,
        fee_per_period=fee_per_period,
        currency=currency,
    )
    if fee > payment_total:
        raise ValueError("installment fee cannot exceed the scheduled payment")
    return InstallmentPaymentAllocation(
        total=payment_total,
        principal=quantize_money(payment_total - fee, currency=currency),
        fee=fee,
    )


def resolve_fee_amount_for_payment(
    *,
    installments_total: int,
    payment_number: int,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str = "HKD",
) -> Decimal:
    validate_installment_tenor(installments_total)
    if fee_total is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
            currency=currency,
        )
    elif fee_per_period is not None:
        per_period_input = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
            currency=currency,
        )
        total = quantize_money(
            per_period_input * Decimal(installments_total),
            currency=currency,
        )
    else:
        total = _ZERO

    if fee_per_period is not None:
        base_per_period = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
            currency=currency,
        )
    elif total > 0:
        base_per_period = (total / Decimal(installments_total)).quantize(
            currency_quantum(currency),
            rounding=ROUND_DOWN,
        )
    else:
        base_per_period = _ZERO

    if total <= 0 or payment_number <= 0:
        return _ZERO

    if payment_number >= installments_total:
        prior_total = quantize_money(
            base_per_period * Decimal(max(installments_total - 1, 0)),
            currency=currency,
        )
        return quantize_money(total - prior_total, currency=currency)

    return base_per_period
