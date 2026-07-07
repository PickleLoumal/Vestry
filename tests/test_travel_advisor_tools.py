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

    exposed_expected = {
        "travel_budget_builder",
        "travel_scenario_compare",
        "travel_budget_affordability_table",
        "travel_recovery_plan",
    }
    assert exposed_expected <= tool_names
    assert "travel_destination_cost_search" not in tool_names
    assert exposed_expected <= set(registry.custom_tool_handlers)
    assert "travel_destination_cost_search" not in registry.custom_tool_handlers
    affordability_tool = registry.get_tool_def("travel_budget_affordability_table")
    assert affordability_tool is not None
    assert affordability_tool.results.never_persist is True
    assert affordability_tool.display.result_kind == "table"
    expected = exposed_expected | {"travel_destination_cost_search"}
    assert expected <= set(TOOL_FACT_CONFIGS)


def test_travel_affordability_artifact_survives_tool_result_fetch_output() -> None:
    from vestry.orchestrator.langgraph.nodes import _artifact_payloads_from_tool_output

    artifact = {
        "artifact_id": "travel_budget_affordability_london_rome",
        "kind": "table",
        "title": "Travel budget affordability",
        "mime_type": "application/vnd.vestry.table+json",
        "data": {
            "columns": [{"key": "label", "label": "Scenario"}],
            "rows": [{"scenario_id": "economy", "label": "Base"}],
        },
        "provenance_ids": [],
        "metadata": {"inline": True, "table_kind": "travel_budget_affordability"},
    }

    artifacts = _artifact_payloads_from_tool_output(
        {
            "kind": "tool_result_fetch_result",
            "reference_id": "tr_table",
            "tool_name": "travel_budget_affordability_table",
            "view": "full",
            "value": {
                "summary": "Building travel affordability table",
                "_artifacts": [artifact],
            },
        }
    )

    assert len(artifacts) == 1
    assert artifacts[0].artifact_id == "travel_budget_affordability_london_rome"
    assert artifacts[0].metadata["inline"] is True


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
    assert [row["name"] for row in result["budget_scenarios"]] == [
        "minimum",
        "economy",
        "comfortable",
    ]
    economy = next(
        row for row in result["budget_scenarios"] if row["name"] == "economy"
    )
    assert economy["amount_mid"] == 2275.0
    assert economy["currency"] == "HKD"
    assert economy["source_urls"] == ["https://example.com/source"]
    assert result["missing_inputs"] == []


@pytest.mark.asyncio
async def test_destination_cost_search_does_not_relabel_total_price_as_daily() -> None:
    from vestry.agents.travel.tools import travel_destination_cost_search_impl

    result = await travel_destination_cost_search_impl(
        scout_agent=FakeScoutTotalOnlyAgent(),
        destination="Paris, France",
        currency="USD",
    )

    assert result["daily_cost_estimates"] == []
    assert result["budget_scenarios"] == []
    assert "budget_scenarios" in result["missing_inputs"]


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


def test_travel_fact_extractor_emits_destination_budget_scenario_facts() -> None:
    from vestry.agents.travel.facts import extract_travel_facts

    rows = extract_travel_facts(
        {
            "currency": "HKD",
            "budget_scenarios": [
                {
                    "name": "minimum",
                    "amount_low": 9000,
                    "amount_mid": 12000,
                    "amount_high": 15000,
                    "currency": "HKD",
                    "source_urls": ["https://example.com/source"],
                }
            ],
        }
    )

    labels = {row["label"] for row in rows}
    assert "Destination Budget Midpoint (minimum)" in labels
    assert "Destination Budget Low (minimum)" in labels
    assert "Destination Budget High (minimum)" in labels
    midpoint = next(
        row
        for row in rows
        if row["label"] == "Destination Budget Midpoint (minimum)"
    )
    assert midpoint["numeric_value"] == 12000
    assert midpoint["url"] == "https://example.com/source"


@pytest.mark.asyncio
async def test_travel_budget_affordability_table_fills_backend_columns() -> None:
    from vestry.agents.travel.tools import travel_budget_affordability_table_impl

    result = await travel_budget_affordability_table_impl(
        currency="HKD",
        destination="Tokyo",
        liquid_assets=100_000,
        prepaid_amount=2_000,
        monthly_recovery_capacity=5_000,
        max_recovery_months=4,
        max_spend_to_liquid_assets_ratio=0.25,
        scenarios=[
            {"scenario_id": "user_budget", "trip_total": 12_000, "verdict": "Tight"},
            {"scenario_id": "minimum", "trip_total": 15_000, "verdict": "Floor"},
            {"scenario_id": "economy", "trip_total": 22_000, "verdict": "Balanced"},
            {"scenario_id": "comfortable", "trip_total": 34_000, "verdict": "Delay"},
        ],
    )

    assert result["missing_inputs"] == []
    assert result["artifact"]["kind"] == "table"
    assert result["artifact"]["metadata"]["inline"] is True
    assert [row["scenario_id"] for row in result["rows"]] == [
        "user_budget",
        "minimum",
        "economy",
        "comfortable",
    ]
    user_row = result["rows"][0]
    assert user_row["remaining_to_pay"] == 10_000
    assert user_row["post_trip_liquid_assets"] == 90_000
    assert user_row["recovery_months"] == 2
    assert user_row["verdict"] == "Tight"
    comfortable = result["rows"][3]
    assert comfortable["is_within_threshold"] is False
    assert "spend_ratio_exceeds_threshold" in comfortable["warnings"]
    assert result["_artifacts"][0]["artifact_id"] == result["artifact"]["artifact_id"]
    assert result["answer_part"] == {
        "type": "artifact_ref",
        "artifact_id": result["artifact"]["artifact_id"],
    }
    assert result["answer_token"] == (
        f"{{{{ARTIFACT:{result['artifact']['artifact_id']}}}}}"
    )
    assert "Do not recreate" in result["render_contract"]


@pytest.mark.asyncio
async def test_travel_budget_affordability_table_surfaces_missing_inputs() -> None:
    from vestry.agents.travel.tools import travel_budget_affordability_table_impl

    result = await travel_budget_affordability_table_impl(
        currency="HKD",
        liquid_assets=None,
        scenarios=[
            {"scenario_id": "user_budget", "trip_total": 12_000},
            {"scenario_id": "minimum", "trip_total": 15_000},
        ],
    )

    assert result["artifact"] is None
    assert "_artifacts" not in result
    assert "liquid_assets" in result["missing_inputs"]
    assert "scenario:economy" in result["missing_inputs"]
    assert "scenario:comfortable" in result["missing_inputs"]


@pytest.mark.asyncio
async def test_travel_budget_affordability_table_rejects_non_finite_totals() -> None:
    from vestry.agents.travel.tools import travel_budget_affordability_table_impl

    result = await travel_budget_affordability_table_impl(
        currency="HKD",
        liquid_assets=100_000,
        scenarios=[
            {"scenario_id": "user_budget", "trip_total": "Infinity"},
            {"scenario_id": "minimum", "trip_total": 15_000},
            {"scenario_id": "economy", "trip_total": 22_000},
            {"scenario_id": "comfortable", "trip_total": 34_000},
        ],
    )

    assert result["artifact"] is None
    assert "trip_total:user_budget" in result["missing_inputs"]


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
