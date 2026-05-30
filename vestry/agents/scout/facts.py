"""
Scout-family fact extraction from normalized scout payloads (field paths only).

Market ticks are merged into the quant facts path in v1; this module covers
remaining scout-native fields such as `extracted_price`.
"""

from __future__ import annotations

from typing import Any


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def extract_scout_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Build fact kwargs for scout-specific structured fields (not `market_data` in v1)."""
    rows: list[dict[str, Any]] = []
    ep = payload.get("extracted_price")
    if ep is not None and ep != "":
        urls = payload.get("source_urls") or []
        url: str | None = None
        if isinstance(urls, list) and urls:
            u0 = urls[0]
            if isinstance(u0, str) and u0:
                url = u0
        num = _coerce_float(ep)
        rows.append(
            {
                "source": "scout",
                "kind": "price",
                "label": "Extracted Price",
                "numeric_value": num,
                "display_value": str(ep),
                "fact_scope": "external_market",
                "field_path": "extracted_price",
                "url": url,
            }
        )

    breakdown = payload.get("price_breakdown")
    if isinstance(breakdown, dict):
        for component, raw_value in breakdown.items():
            value = _coerce_float(raw_value)
            if value is None:
                continue
            rows.append(
                {
                    "source": "scout",
                    "kind": "price",
                    "label": f"Price: {component}",
                    "numeric_value": value,
                    "display_value": f"HKD {value:,.2f}",
                    "unit": "currency",
                    "currency": "HKD",
                    "fact_scope": "external_market",
                    "field_path": f"price_breakdown.{component}",
                }
            )
    return rows
