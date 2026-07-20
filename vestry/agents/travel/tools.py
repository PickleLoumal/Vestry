from __future__ import annotations

import dataclasses
import math
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from vestry.agents.travel.calcs import (
    TravelBudgetInput,
    TravelScenarioInput,
    build_travel_budget,
    compare_travel_scenarios,
    compute_recovery_plan,
)
from vestry.attribution.anchors import (
    BLOCK_ANCHOR_RENDER_CONTRACT,
    artifact_anchor,
)
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.orchestrator.models import ScoutDirectives

if TYPE_CHECKING:
    from vestry.agents.scout import ScoutAgent

_BUDGET_SCENARIO_MULTIPLIERS: tuple[tuple[str, float, float, float], ...] = (
    ("minimum", 0.60, 0.75, 0.90),
    ("economy", 0.90, 1.00, 1.20),
    ("comfortable", 1.20, 1.45, 1.80),
)
_TRAVEL_AFFORDABILITY_SCENARIO_ORDER = (
    "user_budget",
    "minimum",
    "economy",
    "comfortable",
)
_TRAVEL_AFFORDABILITY_COLUMNS = (
    {
        "key": "label",
        "label": "方案",
        "value_type": "text",
        "source": "input",
    },
    {
        "key": "trip_total",
        "label": "总预算",
        "value_type": "currency",
        "source": "input",
    },
    {
        "key": "remaining_to_pay",
        "label": "剩余待付",
        "value_type": "currency",
        "source": "backend",
    },
    {
        "key": "post_trip_liquid_assets",
        "label": "旅行后流动资产",
        "value_type": "currency",
        "source": "backend",
    },
    {
        "key": "spend_to_liquid_assets_ratio",
        "label": "占流动资产比例",
        "value_type": "percent",
        "source": "backend",
    },
    {
        "key": "recovery_months",
        "label": "恢复周期",
        "value_type": "months",
        "source": "backend",
    },
    {
        "key": "is_within_threshold",
        "label": "达标",
        "value_type": "boolean",
        "source": "backend",
    },
    {
        "key": "verdict",
        "label": "判断",
        "value_type": "text",
        "source": "llm_text",
    },
)


def _normalize_output(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if dataclasses.is_dataclass(value):
        return dataclasses.asdict(value)
    if isinstance(value, list):
        return [_normalize_output(item) for item in value]
    if isinstance(value, dict):
        return {k: _normalize_output(v) for k, v in value.items()}
    return value


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) and numeric >= 0 else None
    try:
        numeric = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) and numeric >= 0 else None


def _money(value: float) -> float:
    return round(float(value), 2)


def _format_percent(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%"


def _display_money(value: float, currency: str) -> str:
    return f"{currency} {_money(value):,.2f}"


def _scenario_label(scenario_id: str, fallback: str | None = None) -> str:
    labels = {
        "user_budget": "用户预算",
        "minimum": "最低",
        "economy": "经济",
        "comfortable": "舒适",
    }
    return labels.get(scenario_id, fallback or scenario_id)


def _normalize_scenario_id(value: Any) -> str:
    return str(value or "").strip()


def _travel_affordability_missing_inputs(
    *,
    scenarios: list[dict[str, Any]],
    liquid_assets: float | None,
) -> list[str]:
    missing: list[str] = []
    by_id = {_normalize_scenario_id(row.get("scenario_id")): row for row in scenarios}
    for scenario_id in _TRAVEL_AFFORDABILITY_SCENARIO_ORDER:
        row = by_id.get(scenario_id)
        if row is None:
            missing.append(f"scenario:{scenario_id}")
            continue
        if _coerce_float(row.get("trip_total")) is None:
            missing.append(f"trip_total:{scenario_id}")
    if liquid_assets is None:
        missing.append("liquid_assets")
    return missing


def _travel_affordability_artifact_id(destination: str | None = None) -> str:
    base = str(destination or "travel").strip().lower()
    slug = "".join(ch if ch.isalnum() else "_" for ch in base).strip("_")
    slug = "_".join(part for part in slug.split("_") if part)[:48] or "travel"
    return f"travel_budget_affordability_{slug}"


def _source_rows(payload: Any) -> list[dict[str, str]]:
    if not isinstance(payload, dict):
        return []
    rows: list[dict[str, str]] = []
    for url in payload.get("source_urls") or []:
        if isinstance(url, str) and url:
            rows.append({"url": url, "title": payload.get("query", "")})
    return rows


def _daily_cost_estimate(payload: dict[str, Any]) -> dict[str, Any] | None:
    breakdown = payload.get("price_breakdown")
    amount = None
    if isinstance(breakdown, dict):
        amount = breakdown.get("daily_cost") or breakdown.get("daily_budget")
    numeric_amount = _coerce_float(amount)
    if numeric_amount is None:
        return None
    source = (_source_rows(payload) or [{}])[0]
    return {
        "label": "Destination Daily Cost",
        "amount": numeric_amount,
        "currency": "",
        "source": source,
    }


async def _convert_scout_prices_to_reporting_currency(
    payload: dict[str, Any], reporting_currency: str
) -> dict[str, Any]:
    """Convert Scout's legacy HKD-normalized price fields before financial use."""
    normalized = dict(payload)
    if reporting_currency == "HKD":
        normalized["price_currency"] = reporting_currency
        return normalized

    rate = await LedgerFxService().get_rate("HKD", reporting_currency)

    def convert(value: Any) -> Any:
        amount = _coerce_float(value)
        if amount is None:
            return value
        return _money(float(Decimal(str(amount)) * rate))

    normalized["extracted_price"] = convert(normalized.get("extracted_price"))
    breakdown = normalized.get("price_breakdown")
    if isinstance(breakdown, dict):
        normalized["price_breakdown"] = {
            key: convert(value) for key, value in breakdown.items()
        }
    normalized["price_currency"] = reporting_currency
    return normalized


def _budget_scenarios_from_daily_cost(
    *,
    daily_cost_estimates: list[dict[str, Any]],
    duration_days: int | None,
    currency: str | None = None,
    confidence: str,
    sources: list[dict[str, str]],
    style: str,
) -> list[dict[str, Any]]:
    if duration_days is None or duration_days <= 0:
        return []

    daily_values = [
        amount
        for estimate in daily_cost_estimates
        if (amount := _coerce_float(estimate.get("amount"))) is not None
    ]
    if not daily_values:
        return []

    base_daily = sum(daily_values) / len(daily_values)
    base_total = base_daily * duration_days
    source_urls = [
        url for source in sources if isinstance((url := source.get("url")), str) and url
    ]

    scenarios: list[dict[str, Any]] = []
    for (
        name,
        low_multiplier,
        mid_multiplier,
        high_multiplier,
    ) in _BUDGET_SCENARIO_MULTIPLIERS:
        scenarios.append(
            {
                "name": name,
                "amount_low": _money(base_total * low_multiplier),
                "amount_mid": _money(base_total * mid_multiplier),
                "amount_high": _money(base_total * high_multiplier),
                "currency": currency,
                "confidence": confidence,
                "source_urls": source_urls,
                "assumptions": [
                    (
                        "Rough trip-level estimate derived from destination daily-cost "
                        f"evidence over {duration_days} days."
                    ),
                    f"Travel style requested: {style}.",
                    (
                        "Use as a budget band for affordability simulation, "
                        "not as a booking quote."
                    ),
                ],
            }
        )
    return scenarios


async def travel_destination_cost_search_impl(
    scout_agent: ScoutAgent,
    destination: str,
    *,
    origin: str = "",
    duration_days: int | None = None,
    style: str = "base",
    lodging_style: str = "normal hotel",
    currency: str,
    include_flights: bool = True,
) -> dict[str, Any]:
    if not currency:
        raise ValueError("travel output currency must come from Settings")
    queries = [
        (
            f"{destination} travel cost daily budget food hotel local transport "
            f"activities {style} traveler"
        ),
        (
            f"{destination} cost of living restaurant prices public transport "
            f"tourist attractions {currency}"
        ),
    ]
    if include_flights and origin:
        queries.append(
            f"{origin} to {destination} flights price tracking booking window "
            f"{duration_days or ''} days"
        )

    sources: list[dict[str, str]] = []
    research_summaries: list[dict[str, str]] = []
    daily_cost_estimates: list[dict[str, Any]] = []
    for query in queries:
        payload = await scout_agent.execute(
            ScoutDirectives(should_search=True, search_topic=query)
        )
        normalized = _normalize_output(payload)
        if isinstance(normalized, dict):
            normalized = await _convert_scout_prices_to_reporting_currency(
                normalized, currency
            )
            sources.extend(_source_rows(normalized))
            estimate = _daily_cost_estimate(normalized)
            if estimate is not None:
                estimate["currency"] = currency
                daily_cost_estimates.append(estimate)
            research_summaries.append(
                {
                    "query": query,
                    "summary": str(normalized.get("summary") or ""),
                }
            )

    unique_sources = list({row["url"]: row for row in sources}.values())
    confidence = "medium" if len(unique_sources) >= 2 else "low"
    budget_scenarios = _budget_scenarios_from_daily_cost(
        daily_cost_estimates=daily_cost_estimates,
        duration_days=duration_days,
        currency=currency,
        confidence=confidence,
        sources=unique_sources,
        style=style,
    )
    missing_inputs = [] if budget_scenarios else ["budget_scenarios"]
    return {
        "destination": destination,
        "origin": origin,
        "duration_days": duration_days,
        "style": style,
        "lodging_style": lodging_style,
        "currency": currency,
        "sources": unique_sources,
        "research_summaries": research_summaries,
        "budget_scenarios": budget_scenarios,
        "daily_cost_estimates": daily_cost_estimates,
        "lodging_estimates": [],
        "food_estimates": [],
        "local_transport_estimates": [],
        "activity_estimates": [],
        "hidden_cost_notes": [],
        "seasonality_notes": [],
        "confidence": confidence,
        "missing_inputs": missing_inputs,
    }


async def travel_budget_builder_impl(
    scenarios: list[dict[str, Any]],
    currency: str,
) -> dict[str, Any]:
    built = [
        _normalize_output(build_travel_budget(TravelBudgetInput(**scenario)))
        for scenario in scenarios
    ]
    return {"currency": currency, "scenarios": built}


async def travel_scenario_compare_impl(
    scenarios: list[dict[str, Any]],
    max_recovery_months: int | None = None,
    max_spend_to_liquid_assets_ratio: float | None = None,
    liquid_assets: float | None = None,
) -> dict[str, Any]:
    comparison = compare_travel_scenarios(
        [TravelScenarioInput(**scenario) for scenario in scenarios],
        max_recovery_months=max_recovery_months,
        max_spend_to_liquid_assets_ratio=max_spend_to_liquid_assets_ratio,
        liquid_assets=liquid_assets,
    )
    return _normalize_output(comparison)


async def travel_budget_affordability_table_impl(
    scenarios: list[dict[str, Any]],
    *,
    currency: str,
    liquid_assets: float | None = None,
    prepaid_amount: float = 0.0,
    monthly_recovery_capacity: float | None = None,
    max_recovery_months: int | None = None,
    max_spend_to_liquid_assets_ratio: float | None = None,
    destination: str | None = None,
) -> dict[str, Any]:
    normalized_liquid_assets = _coerce_float(liquid_assets)
    normalized_prepaid = _coerce_float(prepaid_amount) or 0.0
    normalized_capacity = _coerce_float(monthly_recovery_capacity)
    missing_inputs = _travel_affordability_missing_inputs(
        scenarios=scenarios,
        liquid_assets=normalized_liquid_assets,
    )
    if missing_inputs:
        return {
            "table_kind": "travel_budget_affordability",
            "currency": currency,
            "missing_inputs": missing_inputs,
            "artifact": None,
        }

    by_id = {_normalize_scenario_id(row.get("scenario_id")): row for row in scenarios}
    rows: list[dict[str, Any]] = []
    compare_inputs: list[dict[str, Any]] = []
    for scenario_id in _TRAVEL_AFFORDABILITY_SCENARIO_ORDER:
        source = by_id[scenario_id]
        trip_total = _coerce_float(source.get("trip_total")) or 0.0
        remaining_to_pay = _money(max(0.0, trip_total - normalized_prepaid))
        post_trip_assets = _money(
            max(0.0, (normalized_liquid_assets or 0.0) - remaining_to_pay)
        )
        ratio = (
            remaining_to_pay / normalized_liquid_assets
            if normalized_liquid_assets and normalized_liquid_assets > 0
            else None
        )
        recovery_months: int | None = None
        if normalized_capacity is not None and normalized_capacity > 0:
            recovery_months = math.ceil(remaining_to_pay / normalized_capacity)
        compare_inputs.append(
            {
                "name": scenario_id,
                "trip_total": remaining_to_pay,
                "recovery_months": recovery_months,
            }
        )
        rows.append(
            {
                "scenario_id": scenario_id,
                "label": str(source.get("label") or _scenario_label(scenario_id)),
                "trip_total": _money(trip_total),
                "trip_total_display": _display_money(trip_total, currency),
                "remaining_to_pay": remaining_to_pay,
                "remaining_to_pay_display": _display_money(remaining_to_pay, currency),
                "post_trip_liquid_assets": post_trip_assets,
                "post_trip_liquid_assets_display": _display_money(
                    post_trip_assets,
                    currency,
                ),
                "spend_to_liquid_assets_ratio": ratio,
                "spend_to_liquid_assets_ratio_display": _format_percent(ratio),
                "recovery_months": recovery_months,
                "recovery_months_display": (
                    f"{recovery_months} mo" if recovery_months is not None else "—"
                ),
                "verdict": str(source.get("verdict") or "").strip(),
                "source": source.get("source") or None,
            }
        )

    comparison = compare_travel_scenarios(
        [TravelScenarioInput(**scenario) for scenario in compare_inputs],
        max_recovery_months=max_recovery_months,
        max_spend_to_liquid_assets_ratio=max_spend_to_liquid_assets_ratio,
        liquid_assets=normalized_liquid_assets,
    )
    assessments = {row.name: row for row in comparison.scenarios}
    for row in rows:
        assessment = assessments.get(row["scenario_id"])
        row["is_within_threshold"] = (
            assessment.is_within_threshold if assessment is not None else False
        )
        row["is_within_threshold_display"] = (
            "Yes" if row["is_within_threshold"] else "No"
        )
        row["warnings"] = assessment.warnings if assessment is not None else []

    artifact = {
        "artifact_id": _travel_affordability_artifact_id(destination),
        "kind": "table",
        "title": "Travel budget affordability",
        "mime_type": "application/vnd.vestry.table+json",
        "data": {
            "table_kind": "travel_budget_affordability",
            "columns": list(_TRAVEL_AFFORDABILITY_COLUMNS),
            "rows": rows,
            "currency": currency,
        },
        "source_ids": [],
        "metadata": {
            "inline": True,
            "placement": "after_intro",
            "table_kind": "travel_budget_affordability",
        },
    }
    return {
        "table_kind": "travel_budget_affordability",
        "currency": currency,
        "missing_inputs": [],
        "recommended_scenario": comparison.recommended_scenario,
        "columns": list(_TRAVEL_AFFORDABILITY_COLUMNS),
        "rows": rows,
        "artifact": artifact,
        "_artifacts": [artifact],
        "answer_part": {
            "type": "artifact_ref",
            "artifact_id": artifact["artifact_id"],
        },
        "answer_token": artifact_anchor(str(artifact["artifact_id"])),
        "render_contract": (
            BLOCK_ANCHOR_RENDER_CONTRACT
            + " Do not recreate these rows as a Markdown table."
        ),
    }


async def travel_recovery_plan_impl(**kwargs: Any) -> dict[str, Any]:
    currency = str(kwargs.pop("currency"))
    recovery = compute_recovery_plan(**kwargs)
    return {
        "currency": currency,
        "recovery": _normalize_output(recovery),
    }
