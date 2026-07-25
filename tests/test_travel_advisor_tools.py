from __future__ import annotations

from types import SimpleNamespace

import pytest


def test_registry_exposes_travel_tools() -> None:
    from vestry.orchestrator.tools import TOOL_EVIDENCE_CONFIGS, create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
    )
    expected = {
        "travel_budget_builder",
        "travel_scenario_compare",
        "travel_budget_affordability_table",
        "travel_recovery_plan",
    }
    definition_names = {tool_def.name for tool_def in registry.tool_defs}
    assert expected <= definition_names
    assert all(registry.get_tool_def(name).custom_handler for name in expected)
    affordability_tool = registry.get_tool_def("travel_budget_affordability_table")
    assert affordability_tool is not None
    assert affordability_tool.results.never_persist is True
    assert affordability_tool.display.result_kind == "table"
    assert expected <= set(TOOL_EVIDENCE_CONFIGS)


def test_travel_affordability_artifact_survives_tool_result_fetch_output() -> None:
    from vestry.runtime.loop.execution import _artifact_payloads_from_tool_output

    artifact = {
        "artifact_id": "travel_budget_affordability_london_rome",
        "kind": "table",
        "title": "Travel budget affordability",
        "mime_type": "application/vnd.vestry.table+json",
        "data": {
            "columns": [{"key": "label", "label": "Scenario"}],
            "rows": [{"scenario_id": "economy", "label": "Base"}],
        },
        "source_ids": [],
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


def test_travel_evidence_extractor_emits_budget_and_recovery_evidence() -> None:
    from vestry.agents.travel.evidence import extract_travel_evidence

    rows = extract_travel_evidence(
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

    labels = {row.label for row in rows}
    assert "Trip Total (base)" in labels
    assert "Remaining To Pay (base)" in labels
    assert "Cash Recovery Gap" in labels
    assert "Overall Recovery Months" in labels


def test_travel_evidence_extractor_emits_destination_budget_scenario_evidence() -> None:
    from vestry.agents.travel.evidence import extract_travel_evidence

    rows = extract_travel_evidence(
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

    labels = {row.label for row in rows}
    assert "Destination Budget Midpoint (minimum)" in labels
    assert "Destination Budget Low (minimum)" in labels
    assert "Destination Budget High (minimum)" in labels
    midpoint = next(
        row for row in rows if row.label == "Destination Budget Midpoint (minimum)"
    )
    assert midpoint.numeric_value == 12000
    assert midpoint.url == "https://example.com/source"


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
        f"[artifact:{result['artifact']['artifact_id']}]"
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


def test_travel_evidence_extractor_prefers_scenario_currency() -> None:
    from vestry.agents.travel.evidence import extract_travel_evidence

    rows = extract_travel_evidence(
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

    trip_total = next(row for row in rows if row.label == "Trip Total (tokyo)")
    assert trip_total.currency == "JPY"
    assert trip_total.display_value.startswith("JPY")
