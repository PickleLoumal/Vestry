"""Canonical OpenBB adapter for macroeconomic indicator observations."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from typing import Any


def _finite_ratio(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _iso_observation_date(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text or text.isdigit():
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            return None


def _latest_observation(
    frame: Any,
    *,
    value_field: str,
    metric_id: str,
    entity_id: str,
    source_key: str,
) -> dict[str, Any] | None:
    if frame.empty:
        return None
    row = frame.iloc[-1]
    value = _finite_ratio(row.get(value_field))
    if value is None:
        return None
    raw_date = next(
        (
            row.get(field)
            for field in ("observation_date", "date", "period", "timestamp")
            if row.get(field) is not None
        ),
        frame.index[-1],
    )
    observation_date = _iso_observation_date(raw_date)
    if observation_date is None:
        return None
    return {
        "metric_id": metric_id,
        "value_ratio": value,
        "unit": "ratio",
        "entity_id": entity_id,
        "observation_date": observation_date,
        "provider": "openbb",
        "source_key": source_key,
    }


def fetch_openbb_macro_payload(obb_client: Any) -> dict[str, Any]:
    """Read OpenBB routes into dated, source-identifiable ratio observations."""

    observations: list[dict[str, Any]] = []
    source_issues: list[str] = []

    try:
        cpi = obb_client.economy.cpi(
            country="united_states",
            transform="yoy",
        ).to_df()
        observation = _latest_observation(
            cpi,
            value_field="value",
            metric_id="inflation_rate",
            entity_id="country:US",
            source_key="cpi_yoy_us",
        )
        if observation is not None:
            observations.append(observation)
    except Exception:
        source_issues.append("cpi_provider_error")

    try:
        treasury = obb_client.fixedincome.government.treasury_rates().to_df()
        observation = _latest_observation(
            treasury,
            value_field="year_10",
            metric_id="risk_free_rate",
            entity_id="instrument:US10Y",
            source_key="treasury_10y_us",
        )
        if observation is not None:
            observations.append(observation)
    except Exception:
        source_issues.append("treasury_provider_error")

    try:
        gdp = obb_client.economy.gdp.real(country="united_states").to_df()
        observation = _latest_observation(
            gdp,
            value_field="real_growth_yoy",
            metric_id="gdp_growth",
            entity_id="country:US",
            source_key="gdp_real_growth_yoy_us",
        )
        if observation is not None:
            observations.append(observation)
    except Exception:
        source_issues.append("gdp_provider_error")

    missing_issue_by_metric = {
        "inflation_rate": "missing_inflation_rate",
        "risk_free_rate": "missing_risk_free_rate",
        "gdp_growth": "missing_gdp_growth",
    }
    observed_metrics = {item["metric_id"] for item in observations}
    for metric_id, issue in missing_issue_by_metric.items():
        if metric_id not in observed_metrics and issue not in source_issues:
            source_issues.append(issue)

    return {
        "observations": observations,
        "provider": "openbb",
        "retrieved_at": datetime.now(UTC).isoformat(),
        "source_issues": source_issues,
    }


__all__ = ["fetch_openbb_macro_payload"]
