"""Shared semantic and presentation contract for financial evidence producers."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.attribution.tool_evidence import (
    materialize_observations as _base_materialize_observations,
)
from vestry.ledger.currencies import currency_minor_units, quantize_currency_amount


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
) -> str:
    """Render one amount at the ISO 4217 minor-unit precision."""

    code = currency.strip().upper()
    digits = currency_minor_units(code)
    quantized = quantize_currency_amount(Decimal(str(amount)), code)
    return f"{code} {quantized:,.{digits}f}"


def format_percent(value: Decimal) -> str:
    return f"{value:.2f}%"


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
    entity_id = (
        row.get("entity_id")
        or metadata.get("entity_id")
        or metadata.get("category_id")
        or metadata.get("account_id")
        or metadata.get("source_record_key")
    )
    if entity_id:
        row["entity_id"] = str(entity_id)
    period_id = (
        row.get("period_id")
        or row.get("temporal_scope")
        or metadata.get("period_id")
        or metadata.get("period")
        or _period_id_from_metadata(metadata)
    )
    if period_id:
        row["period_id"] = str(period_id)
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
    start = metadata.get("period_start_date") or metadata.get("start_date")
    end = metadata.get("period_end_date") or metadata.get("end_date")
    if start and end:
        return f"{start}/{end}"
    return str(end or start) if (end or start) else None


__all__ = [
    "coerce_finite_decimal",
    "format_currency",
    "format_percent",
    "materialize_financial_observations",
]
