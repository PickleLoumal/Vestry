"""Canonical and explicitly scaled presentation of exact quantities."""

from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Literal

from vestry.ledger.currencies import currency_minor_units, quantize_currency_amount
from vestry.quantities.types import CanonicalQuantity
from vestry.vql.sdk.ledger_client.presentation import (
    DECIMAL_RATIO_UNITS,
    format_quantity_display,
)


def format_currency(
    amount: Decimal | int | float | str,
    currency: str,
    *,
    per_unit: str | None = None,
    measure: str | None = None,
) -> str:
    """Render money at minor-unit precision and FX at rate precision."""

    code = currency.strip().upper()
    decimal = Decimal(str(amount))
    if not decimal.is_finite():
        raise ValueError("Money display requires a finite amount")
    digits = (
        (max(6, 1 - decimal.adjusted()) if decimal else 6)
        if measure == "fx_rate"
        else currency_minor_units(code)
    )
    with localcontext() as context:
        context.prec = max(
            context.prec,
            len(decimal.as_tuple().digits),
            decimal.adjusted() + digits + 2,
        )
        quantized = (
            decimal.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
            if measure == "fx_rate"
            else quantize_currency_amount(decimal, code)
        )
    if quantized.is_zero():
        quantized = abs(quantized)
    value = f"{quantized:,.{digits}f} {code}"
    if per_unit:
        value += f"/{per_unit}"
    return value


def format_percent(
    value: Decimal, *, unit: Literal["percent", "percentage_point"] = "percent"
) -> str:
    suffix = {"percent": "%", "percentage_point": " pp"}[unit]
    return f"{value:.2f}{suffix}"


def format_decimal(value: Decimal) -> str:
    """Display two decimal places, retaining two significant digits below 0.01."""
    if not value.is_finite():
        raise ValueError("Number display requires a finite value")
    if value.is_zero():
        return "0"
    digits = max(2, 1 - value.adjusted())
    with localcontext() as context:
        context.prec = max(context.prec, value.adjusted() + digits + 2)
        rounded = value.quantize(Decimal(1).scaleb(-digits))
    return f"{rounded:,.{digits}f}".rstrip("0").rstrip(".")


def format_quantity(
    value: Decimal,
    unit: str,
    *,
    currency: str | None = None,
    per_unit: str | None = None,
    measure: str | None = None,
) -> str:
    """Render the complete quantity, including a unitless numerator's cadence."""
    if currency:
        return format_currency(value, currency, per_unit=per_unit, measure=measure)
    if unit in {"percent", "percentage_point"}:
        display = format_percent(value, unit=unit)
    else:
        display = format_decimal(value)
        if unit not in DECIMAL_RATIO_UNITS | {"count"}:
            display += f" {unit.removeprefix('count:')}"
    return f"{display}/{per_unit}" if per_unit else display


def format_quantity_reference(
    quantity: CanonicalQuantity, *, format_spec: str | None, scale: str
) -> str:
    """Present an owned quantity without creating a new observation or formula."""
    return format_quantity_display(
        quantity.decimal_value,
        unit=quantity.canonical_unit,
        currency=quantity.currency,
        per_unit=quantity.per_unit,
        format_spec=format_spec,
        scale=scale,
    )
