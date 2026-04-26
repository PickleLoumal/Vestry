from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from vestry.agents.travel.calcs import (
    TravelBudgetInput,
    TravelScenarioInput,
    build_travel_budget,
    compare_travel_scenarios,
    compute_recovery_plan,
)
from vestry.orchestrator.models import ScoutDirectives

if TYPE_CHECKING:
    from vestry.agents.scout import ScoutAgent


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
    if amount is None:
        return None
    source = (_source_rows(payload) or [{}])[0]
    return {
        "label": "Destination Daily Cost",
        "amount": amount,
        "currency": "",
        "source": source,
    }


async def travel_destination_cost_search_impl(
    scout_agent: ScoutAgent,
    destination: str,
    origin: str = "",
    duration_days: int | None = None,
    style: str = "base",
    lodging_style: str = "normal hotel",
    currency: str = "HKD",
    include_flights: bool = True,
) -> dict[str, Any]:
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
    return {
        "destination": destination,
        "origin": origin,
        "duration_days": duration_days,
        "style": style,
        "lodging_style": lodging_style,
        "currency": currency,
        "sources": unique_sources,
        "research_summaries": research_summaries,
        "daily_cost_estimates": daily_cost_estimates,
        "lodging_estimates": [],
        "food_estimates": [],
        "local_transport_estimates": [],
        "activity_estimates": [],
        "hidden_cost_notes": [],
        "seasonality_notes": [],
        "confidence": confidence,
        "missing_inputs": [],
    }


async def travel_budget_builder_impl(
    scenarios: list[dict[str, Any]],
    currency: str = "HKD",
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


async def travel_recovery_plan_impl(**kwargs: Any) -> dict[str, Any]:
    currency = str(kwargs.pop("currency", "HKD"))
    recovery = compute_recovery_plan(**kwargs)
    return {
        "currency": currency,
        "recovery": _normalize_output(recovery),
    }
