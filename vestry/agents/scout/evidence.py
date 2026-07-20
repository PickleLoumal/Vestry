"""
Scout-family evidence extraction from normalized scout payload locators.

Market ticks are merged into the quant evidence path in v1; this module covers
remaining scout-native fields such as `extracted_price`.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)
from vestry.attribution.tool_evidence import (
    materialize_observations as _materialize_observations,
)


def _coerce_decimal(value: Any) -> Decimal | None:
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


def extract_scout_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    """Extract scout-specific structured evidence outside ``market_data``."""
    rows: list[dict[str, Any]] = []
    price_currency = str(payload.get("price_currency") or "").strip().upper()
    ep = payload.get("extracted_price")
    if ep is not None and ep != "" and price_currency:
        urls = payload.get("source_urls") or []
        url: str | None = None
        if isinstance(urls, list) and urls:
            u0 = urls[0]
            if isinstance(u0, str) and u0:
                url = u0
        num = _coerce_decimal(ep)
        rows.append(
            {
                "source": "scout",
                "kind": "price",
                "label": "Extracted Price",
                "numeric_value": num,
                "display_value": str(ep),
                "currency": price_currency,
                "scope": "external_market",
                "locator": "extracted_price",
                "url": url,
            }
        )

    breakdown = payload.get("price_breakdown")
    if isinstance(breakdown, dict) and price_currency:
        for component, raw_value in breakdown.items():
            value = _coerce_decimal(raw_value)
            if value is None:
                continue
            rows.append(
                {
                    "source": "scout",
                    "kind": "price",
                    "label": f"Price: {component}",
                    "numeric_value": value,
                    "display_value": f"{price_currency} {value:,.2f}",
                    "unit": "currency",
                    "currency": price_currency,
                    "scope": "external_market",
                    "locator": f"price_breakdown.{component}",
                }
            )
    return _materialize_observations(rows)
