"""Shared semantic and presentation contract for financial evidence producers."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import (
    ROUND_HALF_UP,
    Decimal,
    InvalidOperation,
    localcontext,
)
from typing import TYPE_CHECKING, Any, Literal

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.attribution.tool_evidence import (
    materialize_observations as _base_materialize_observations,
)
from vestry.ledger.currencies import currency_minor_units, quantize_currency_amount
from vestry.vql.sdk.ledger_client.presentation import format_quantity_display

if TYPE_CHECKING:
    from vestry.attribution.contracts import (
        CanonicalQuantity,
        EvidenceItem,
        EvidencePresentation,
    )


def period_metadata(scope: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve explicit unbounded endpoints, separately from missing metadata."""
    return {
        **({"period": scope["period"]} if scope.get("period") else {}),
        **{
            f"period_{key}": scope[key]
            for key in ("start_date", "end_date")
            if key in scope
        },
    }


def extract_availability_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    """Keep missing/partial data citable at the source, before transport wrapping."""
    health = payload.get("health")
    status = (
        str(health.get("status") or "").strip().lower()
        if isinstance(health, dict)
        else ""
    )
    if status not in {"partial", "empty", "unavailable"}:
        return []
    return [
        EvidenceObservation(
            source="ledger",
            kind="context",
            label="Data availability",
            display_value=status.title(),
            locator="health.status",
            scope="user_financial",
            captured_at=payload.get("retrieved_at"),
            metadata={
                "health_status": status,
                "retrieved_at": payload.get("retrieved_at"),
                "source_issues": payload.get("source_issues") or [],
            },
        )
    ]


def coerce_finite_decimal(value: Any) -> Decimal | None:
    """Return a finite Decimal for one provider or ledger numeric value."""

    if value is None or isinstance(value, bool):
        return None
    try:
        result = (
            value
            if isinstance(value, Decimal)
            else Decimal(str(value).replace(",", ""))
        )
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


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
        if unit not in {"1", "scalar", "ratio", "multiple", "x", "rate", "count"}:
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


def materialize_financial_observations(
    values: Iterable[Mapping[str, Any]],
) -> list[EvidenceObservation]:
    """Attach producer-owned identity and deterministic display permissions."""

    return _base_materialize_observations(
        _financial_observation_contract(value) for value in values
    )


def _financial_observation_contract(value: Mapping[str, Any]) -> dict[str, Any]:
    row = dict(value)
    metadata = dict(row["metadata"]) if isinstance(row.get("metadata"), Mapping) else {}
    locator = str(row.get("locator") or "").strip()
    metric_id = (
        row.get("metric_id")
        or row.get("measure")
        or metadata.get("metric_id")
        or metadata.get("metric_type")
        or locator
    )
    if metric_id:
        row["metric_id"] = str(metric_id)
    period_id = (
        row.get("period_id")
        or row.get("temporal_scope")
        or metadata.get("period_id")
        or _period_id_from_metadata(metadata)
        or metadata.get("period")
    )
    if period_id:
        row["period_id"] = str(period_id)
        if not row.get("temporal_scope"):
            row["temporal_scope"] = str(period_id)
    if not row.get("aggregation"):
        aggregation = metadata.get("aggregation") or metadata.get("group_by")
        if aggregation:
            row["aggregation"] = str(aggregation)
    row.setdefault(
        "source_authority",
        (
            "current_run_derivation"
            if row.get("derivation") is not None
            else "current_run_live"
        ),
    )
    if "allowed_display_quantums" not in row:
        unit = str(row.get("unit") or "").strip().casefold()
        if unit in {"currency", "money"} or row.get("currency"):
            row["allowed_display_quantums"] = (Decimal("1"),)
        elif unit in {"%", "pct", "percent", "percentage"}:
            row["allowed_display_quantums"] = (
                Decimal("1"),
                Decimal("0.1"),
            )
    return row


def _period_id_from_metadata(metadata: Mapping[str, Any]) -> str | None:
    if "period_start_date" in metadata and "period_end_date" in metadata:
        start = metadata["period_start_date"]
        end = metadata["period_end_date"]
        return f"{start or '..'}/{end or '..'}"
    start = metadata.get("period_start_date") or metadata.get("start_date")
    end = metadata.get("period_end_date") or metadata.get("end_date")
    if start and end:
        return f"{start}/{end}"
    return str(end or start) if (end or start) else None


__all__ = [
    "coerce_finite_decimal",
    "format_currency",
    "format_decimal",
    "format_percent",
    "format_quantity",
    "materialize_financial_observations",
]


def evidence_presentation(item: EvidenceItem) -> EvidencePresentation:
    """Derive UI-only strings from exact evidence; never modify source proof."""
    from vestry.attribution.contracts import EvidencePresentation

    quantity = item.quantity
    value = item.display_value
    if quantity is not None and quantity.dimension == "currency":
        value = format_currency(
            quantity.decimal_value,
            quantity.currency,
            per_unit=quantity.per_unit,
            measure=quantity.measure,
        )
    detail = item.metadata.get("detail")
    metadata = {**(detail if isinstance(detail, dict) else {}), **item.metadata}
    currency = (quantity.currency if quantity else None) or metadata.get("currency")
    amounts: dict[str, str] = {}
    if currency:
        for key in (
            "statement_balance",
            "minimum_payment_due",
            "settled_amount",
            "paid_amount",
            "total_amount",
            "original_amount",
            "fee_per_period",
        ):
            amount = coerce_finite_decimal(metadata.get(key))
            if amount is not None:
                code = (
                    metadata.get("original_currency")
                    if key == "original_amount"
                    else None
                )
                amounts[key] = format_currency(amount, code or currency)
        transaction_type = metadata.get("transaction_type")
        if (
            quantity is not None
            and quantity.dimension == "currency"
            and transaction_type in {"expense", "income"}
        ):
            amount = quantity.decimal_value.copy_abs()
            amounts["transaction_amount"] = (
                format_currency(amount.copy_negate(), currency)
                if transaction_type == "expense"
                else "+" + format_currency(amount, currency)
            )
    return EvidencePresentation(value=value, amounts=amounts)
