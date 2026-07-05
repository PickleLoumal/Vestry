"""
Shared installment policy helpers for tenor, frequency, and fee allocation.
"""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

INSTALLMENT_TENOR_PRESETS: tuple[int, ...] = (3, 6, 12, 24)
ALLOWED_INSTALLMENT_FREQUENCIES = frozenset({"weekly", "monthly", "yearly"})
FEE_INPUT_ROUNDING_TOLERANCE = Decimal("0.01")

_CENT = Decimal("0.01")
_ZERO = Decimal("0")


def _decimal(value: Decimal | float | int | str) -> Decimal:
    return Decimal(str(value))


def quantize_money(value: Decimal | float | int | str) -> Decimal:
    return _decimal(value).quantize(_CENT)


def _quantize_non_negative_money(
    value: Decimal | float | int | str,
    *,
    field_name: str,
) -> Decimal:
    decimal_value = _decimal(value)
    if decimal_value < _ZERO:
        raise ValueError(f"{field_name} must be non-negative")
    return decimal_value.quantize(_CENT)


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
) -> tuple[Decimal, Decimal]:
    validate_installment_tenor(installments_total)
    if fee_total is not None and fee_per_period is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
        )
        per_period = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
        )
        implied_total = quantize_money(per_period * Decimal(installments_total))
        if abs(implied_total - total) > FEE_INPUT_ROUNDING_TOLERANCE:
            raise ValueError(
                "fee_total and fee_per_period differ by more than 0.01"
            )
        return (total, per_period)

    if fee_total is None and fee_per_period is None:
        return (_ZERO, _ZERO)

    if fee_total is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
        )
        per_period = (total / Decimal(installments_total)).quantize(
            _CENT,
            rounding=ROUND_DOWN,
        )
        return (total, per_period)

    per_period = _quantize_non_negative_money(
        fee_per_period or _ZERO,
        field_name="fee_per_period",
    )
    total = quantize_money(per_period * Decimal(installments_total))
    return (total, per_period)


def resolve_fee_amount_for_payment(
    *,
    installments_total: int,
    payment_number: int,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
) -> Decimal:
    validate_installment_tenor(installments_total)
    if fee_total is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
        )
    elif fee_per_period is not None:
        per_period_input = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
        )
        total = quantize_money(per_period_input * Decimal(installments_total))
    else:
        total = _ZERO

    if fee_per_period is not None:
        base_per_period = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
        )
    elif total > 0:
        base_per_period = (total / Decimal(installments_total)).quantize(
            _CENT,
            rounding=ROUND_DOWN,
        )
    else:
        base_per_period = _ZERO

    if total <= 0 or payment_number <= 0:
        return _ZERO

    if payment_number >= installments_total:
        prior_total = quantize_money(
            base_per_period * Decimal(max(installments_total - 1, 0))
        )
        return quantize_money(total - prior_total)

    return base_per_period
