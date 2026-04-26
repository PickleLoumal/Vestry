from __future__ import annotations

from types import SimpleNamespace

import pytest


class FakeScoutAgent:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def execute(self, directives):
        self.queries.append(directives.search_topic)
        return {
            "query": directives.search_topic,
            "summary": f"summary for {directives.search_topic}",
            "extracted_price": 325,
            "price_breakdown": {"daily_cost": 325},
            "source_urls": ["https://example.com/source"],
        }


class FakeScoutTotalOnlyAgent:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def execute(self, directives):
        self.queries.append(directives.search_topic)
        return {
            "query": directives.search_topic,
            "summary": f"summary for {directives.search_topic}",
            "extracted_price": 2000,
            "source_urls": ["https://example.com/total"],
        }


def test_registry_exposes_travel_tools() -> None:
    from vestry.orchestrator.tools import TOOL_FACT_CONFIGS, create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=FakeScoutAgent(),
        proposal_service=None,
    )
    tool_names = {
        tool["name"] for tool in registry.tools if tool.get("type") == "function"
    }

    expected = {
        "travel_destination_cost_search",
        "travel_budget_builder",
        "travel_scenario_compare",
        "travel_recovery_plan",
    }
    assert expected <= tool_names
    assert expected <= set(registry.custom_tool_handlers)
    assert expected <= set(TOOL_FACT_CONFIGS)


@pytest.mark.asyncio
async def test_destination_cost_search_runs_multiple_research_queries() -> None:
    from vestry.agents.travel.tools import travel_destination_cost_search_impl

    scout = FakeScoutAgent()
    result = await travel_destination_cost_search_impl(
        scout_agent=scout,
        destination="Tokyo, Japan",
        origin="Hong Kong",
        duration_days=7,
        style="base",
        lodging_style="normal hotel",
        currency="HKD",
        include_flights=True,
    )

    assert result["destination"] == "Tokyo, Japan"
    assert result["currency"] == "HKD"
    assert len(scout.queries) >= 2
    assert any("travel cost" in query.lower() for query in scout.queries)
    assert any("cost of living" in query.lower() for query in scout.queries)
    assert result["confidence"] in {"low", "medium", "high"}
    assert result["sources"][0]["url"] == "https://example.com/source"
    assert result["daily_cost_estimates"][0]["amount"] == 325


@pytest.mark.asyncio
async def test_destination_cost_search_does_not_relabel_total_price_as_daily() -> None:
    from vestry.agents.travel.tools import travel_destination_cost_search_impl

    result = await travel_destination_cost_search_impl(
        scout_agent=FakeScoutTotalOnlyAgent(),
        destination="Paris, France",
        currency="USD",
    )

    assert result["daily_cost_estimates"] == []


@pytest.mark.asyncio
async def test_travel_recovery_plan_impl_accepts_currency_argument() -> None:
    from vestry.agents.travel.tools import travel_recovery_plan_impl

    result = await travel_recovery_plan_impl(
        currency="USD",
        trip_spend=12_000,
        post_trip_liquid_assets=38_000,
        target_cash_buffer=50_000,
        monthly_income=40_000,
        monthly_expense=34_000,
    )

    assert result["currency"] == "USD"
    assert result["recovery"]["cash_recovery_months"] == 2


def test_travel_fact_extractor_emits_budget_and_recovery_facts() -> None:
    from vestry.agents.travel.facts import extract_travel_facts

    rows = extract_travel_facts(
        {
            "currency": "HKD",
            "scenarios": [
                {
                    "name": "base",
                    "trip_total": 12540.0,
                    "remaining_to_pay": 11540.0,
                    "contingency": 1140.0,
                }
            ],
            "recovery": {
                "cash_recovery_gap": 12000.0,
                "monthly_recovery_capacity": 5000.0,
                "cash_recovery_months": 3,
                "debt_payoff_months": 4,
                "overall_recovery_months": 4,
            },
        }
    )

    labels = {row["label"] for row in rows}
    assert "Trip Total (base)" in labels
    assert "Remaining To Pay (base)" in labels
    assert "Cash Recovery Gap" in labels
    assert "Overall Recovery Months" in labels


def test_travel_fact_extractor_prefers_scenario_currency() -> None:
    from vestry.agents.travel.facts import extract_travel_facts

    rows = extract_travel_facts(
        {
            "currency": "HKD",
            "scenarios": [
                {
                    "name": "tokyo",
                    "currency": "JPY",
                    "trip_total": 10000.0,
                }
            ],
        }
    )

    trip_total = next(row for row in rows if row["label"] == "Trip Total (tokyo)")
    assert trip_total["currency"] == "JPY"
    assert trip_total["display_value"].startswith("JPY")
