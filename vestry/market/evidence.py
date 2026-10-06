"""Canonical evidence extractors for market, macroeconomic, and FX reads."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from vestry.attribution.financial_evidence import (
    coerce_finite_decimal,
    format_currency,
    format_percent,
    materialize_financial_observations,
)
from vestry.attribution.tool_evidence import EvidenceObservation


def extract_market_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    market_data = payload.get("market_data")
    if not isinstance(market_data, dict):
        return materialize_financial_observations(rows)

    for ticker, raw in market_data.items():
        if not isinstance(raw, dict):
            continue
        price = coerce_finite_decimal(raw.get("price"))
        if price is None:
            continue
        currency = str(raw.get("currency") or "USD")
        source_url = str(
            raw.get("source_url") or f"https://finance.yahoo.com/quote/{ticker}"
        )
        rows.append(
            {
                "source": "market",
                "kind": "price",
                "label": f"{ticker} Price",
                "numeric_value": price,
                "display_value": format_currency(price, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "external_market",
                "locator": f"market_data.{ticker}.price",
                "url": source_url,
            }
        )

        change = coerce_finite_decimal(raw.get("change_percent"))
        if change is not None:
            rows.append(
                {
                    "source": "market",
                    "kind": "ratio",
                    "label": f"{ticker} Change %",
                    "numeric_value": change,
                    "display_value": format_percent(change),
                    "unit": "percent",
                    "scope": "external_market",
                    "locator": f"market_data.{ticker}.change_percent",
                }
            )

    return materialize_financial_observations(rows)


def extract_market_history_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Project compact, citable trend evidence from quote-history summaries."""

    rows: list[dict[str, Any]] = []
    summaries = payload.get("history_summary")
    if not isinstance(summaries, dict):
        return materialize_financial_observations(rows)

    metric_specs = (
        ("start_price", "Start Price", "currency"),
        ("end_price", "End Price", "currency"),
        ("period_return_percent", "Period Return", "percent"),
        ("period_high", "Period High", "currency"),
        ("period_low", "Period Low", "currency"),
        ("max_drawdown_percent", "Maximum Drawdown", "percent"),
        ("observation_count", "Observations", "count"),
    )
    for ticker, raw in summaries.items():
        if not isinstance(raw, dict):
            continue
        currency = str(raw.get("currency") or "USD")
        period = str(raw.get("period") or payload.get("period") or "period")
        source_url = f"https://finance.yahoo.com/quote/{ticker}"
        for field, suffix, unit in metric_specs:
            value = coerce_finite_decimal(raw.get(field))
            if value is None:
                continue
            if unit == "currency":
                display_value = format_currency(value, currency)
            elif unit == "percent":
                display_value = format_percent(value)
            else:
                display_value = f"{int(value):,}"
            rows.append(
                {
                    "source": "market",
                    "kind": "price" if unit == "currency" else "metric",
                    "label": f"{ticker} {period} {suffix}",
                    "numeric_value": value,
                    "display_value": display_value,
                    "unit": unit,
                    "currency": currency if unit == "currency" else None,
                    "scope": "external_market",
                    "locator": f"history_summary.{ticker}.{field}",
                    "url": source_url,
                }
            )

        for field, suffix in (("start_date", "Start Date"), ("as_of", "As Of")):
            value = raw.get(field)
            if isinstance(value, str) and value.strip():
                rows.append(
                    {
                        "source": "market",
                        "kind": "context",
                        "label": f"{ticker} {period} {suffix}",
                        "display_value": value.strip(),
                        "scope": "external_market",
                        "locator": f"history_summary.{ticker}.{field}",
                        "url": source_url,
                    }
                )
    return materialize_financial_observations(rows)


def extract_macro_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    observations = payload.get("observations")
    if not isinstance(observations, list):
        return materialize_financial_observations(rows)

    labels = {
        "inflation_rate": "Inflation Rate (CPI)",
        "risk_free_rate": "Risk-Free Rate (10Y Treasury)",
        "gdp_growth": "GDP Growth",
    }
    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            continue
        metric_id = str(observation.get("metric_id") or "").strip()
        value_ratio = coerce_finite_decimal(observation.get("value_ratio"))
        observation_date = str(observation.get("observation_date") or "").strip()
        entity_id = str(observation.get("entity_id") or "").strip()
        provider = str(observation.get("provider") or "").strip()
        source_key = str(observation.get("source_key") or "").strip()
        if (
            metric_id not in labels
            or value_ratio is None
            or not observation_date
            or not entity_id
            or not provider
            or not source_key
        ):
            continue
        percentage_points = value_ratio * Decimal("100")
        rows.append(
            {
                "source": "market",
                "kind": "metric",
                "label": labels[metric_id],
                "numeric_value": percentage_points,
                "display_value": format_percent(percentage_points),
                "unit": "percent",
                "scope": "external_market",
                "locator": f"observations.{index}.value_ratio",
                "captured_at": payload.get("retrieved_at"),
                "temporal_scope": observation_date,
                "entity_scope": entity_id,
                "measure": "rate",
                "metric_id": metric_id,
                "entity_id": entity_id,
                "period_id": observation_date,
                "raw_fields": observation,
                "metadata": {
                    "source_unit": "ratio",
                    "unit_conversion": "multiply_by_100",
                    "provider": provider,
                    "source_key": source_key,
                    "retrieved_at": payload.get("retrieved_at"),
                    "source_issues": payload.get("source_issues") or [],
                },
            }
        )

    return materialize_financial_observations(rows)


def extract_fx_rate_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rate = coerce_finite_decimal(payload.get("rate"))
    if rate is None or rate <= 0 or payload.get("availability") == "unavailable":
        return []
    base = str(payload["base_currency"])
    quote = str(payload["quote_currency"])
    return materialize_financial_observations(
        [
            {
                "source": "market",
                "kind": "price",
                "label": f"FX {base}_{quote}",
                "numeric_value": rate,
                "display_value": format_currency(
                    rate, quote, per_unit=base, measure="fx_rate"
                ),
                "unit": "currency",
                "currency": quote,
                "per_unit": base,
                "measure": "fx_rate",
                "scope": "external_market",
                "locator": "rate",
                "captured_at": payload.get("retrieved_at"),
                "temporal_scope": payload.get("rate_as_of"),
                "group": "fx_rates",
                "metadata": {
                    "provider": payload.get("source"),
                    "retrieved_at": payload.get("retrieved_at"),
                    "rate_as_of": payload.get("rate_as_of"),
                    "source_currency": base,
                    "target_currency": quote,
                },
            }
        ]
    )


__all__ = [
    "extract_fx_rate_evidence",
    "extract_macro_evidence",
    "extract_market_evidence",
    "extract_market_history_evidence",
]
