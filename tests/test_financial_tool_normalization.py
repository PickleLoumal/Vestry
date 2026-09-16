from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from vestry.agents.quant.engines.models import (
    RunwayProjection,
    RunwayState,
    SpendingRiskAssessment,
)
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.orchestrator.tools.registry import create_all_tools

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _validate_and_materialize(tool, output: dict[str, Any]) -> dict[str, Any]:
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence

    validated = tool.results.validate_output(output)
    assert isinstance(validated, dict)
    return attach_tool_evidence(tool.name, validated, tool.evidence)


class _LedgerRepo:
    async def resolved_ledger_id(self) -> str:
        return "ledger-normalized"

    async def get_reporting_currency(self) -> str:
        return "HKD"


class _PositionRepo(_LedgerRepo):
    async def get_monthly_cashflow(
        self,
        **_arguments: object,
    ) -> list[dict[str, object]]:
        raise AssertionError("drawdown must not query an unrelated cash-flow window")

    async def get_net_worth(
        self,
        *,
        as_of: object,
    ) -> dict[str, object]:
        assert str(as_of) == "2026-08-14"
        return {
            "net_worth": 200_000.0,
            "total_assets": 230_000.0,
            "total_liabilities": 30_000.0,
            "reporting_currency": "HKD",
            "financial_structure": {"liquid_assets": 100_000.0},
        }


class _RunwayRepo(_LedgerRepo):
    _owner_user_id = None

    async def get_monthly_cashflow(self, *, window: Any) -> list[dict[str, object]]:
        assert str(window.as_of) == "2026-08-14"
        return [
            {
                "period": "2026-07",
                "income": 8_000.0,
                "expense": 10_000.0,
                "net": -2_000.0,
                "transaction_count": 2,
            }
        ]

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: object,
    ) -> dict[str, object]:
        assert avg_monthly_expense == 10_000.0
        assert str(as_of) == "2026-08-14"
        return {
            "net_worth": 200_000.0,
            "total_assets": 230_000.0,
            "total_liabilities": 30_000.0,
            "reporting_currency": "HKD",
            "financial_structure": {"liquid_assets": 100_000.0},
        }


class _EmptyRunwayRepo(_RunwayRepo):
    async def get_monthly_cashflow(self, *, window: Any) -> list[dict[str, object]]:
        assert str(window.as_of) == "2026-08-14"
        return [
            {
                "period": "2026-07",
                "income": 0.0,
                "expense": 0.0,
                "net": 0.0,
                "transaction_count": 0,
            }
        ]

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: object,
    ) -> dict[str, object]:
        assert avg_monthly_expense == 0.0
        assert str(as_of) == "2026-08-14"
        return {
            "net_worth": 200_000.0,
            "total_assets": 230_000.0,
            "total_liabilities": 30_000.0,
            "reporting_currency": "HKD",
            "financial_structure": {"liquid_assets": 100_000.0},
        }


class _MismatchedPositionRepo(_PositionRepo):
    async def get_net_worth(
        self,
        *,
        as_of: object,
    ) -> dict[str, object]:
        result = await super().get_net_worth(as_of=as_of)
        result["reporting_currency"] = "USD"
        return result


class _CashFlowEngine:
    def project_runway(self, **_arguments: float) -> RunwayProjection:
        return RunwayProjection(
            base_scenario_months=10.0,
            base_scenario_state=RunwayState.FINITE,
            optimistic_scenario_months=12.0,
            optimistic_scenario_state=RunwayState.FINITE,
            pessimistic_scenario_months=8.0,
            pessimistic_scenario_state=RunwayState.FINITE,
            status="WARNING",
        )


class _NonDepletingCashFlowEngine:
    def project_runway(self, **_arguments: float) -> RunwayProjection:
        return RunwayProjection(
            base_scenario_months=None,
            base_scenario_state=RunwayState.NOT_DEPLETING,
            optimistic_scenario_months=None,
            optimistic_scenario_state=RunwayState.NOT_DEPLETING,
            pessimistic_scenario_months=None,
            pessimistic_scenario_state=RunwayState.NOT_DEPLETING,
            status="SAFE",
        )


class _RiskEngine:
    async def analyze_historical_drawdown(
        self, **arguments: object
    ) -> dict[str, object]:
        return {
            "scenario_id": str(arguments["scenario"]),
            "scenario_start_date": "2020-02-01",
            "scenario_end_date": "2020-04-30",
            "scenario_duration_months": 3,
            "current_net_worth": arguments["current_net_worth"],
            "current_liquid_assets": arguments["current_liquid_assets"],
            "portfolio_holdings": arguments["portfolio_holdings"],
            "portfolio_value_at_peak": 200_000.0,
            "portfolio_value_at_trough": 150_000.0,
            "peak_to_trough_loss_pct": 0.25,
            "peak_to_trough_loss_amount": 50_000.0,
            "worst_month_return_pct": -0.2,
            "worst_month_loss_amount": 40_000.0,
            "liquid_assets_at_trough": 75_000.0,
            "liquidity_evaporated_amount": 25_000.0,
            "liquidity_evaporated_pct": 0.25,
            "months_to_recover": 5,
            "recovered": True,
            "max_drawdown": 0.25,
            "volatility_annualized": 0.3,
            "cvar_95": -0.1,
            "var_95": -0.08,
            "calculation_method": "historical_returns",
            "source_issues": [],
        }


class _EstimatedRiskEngine(_RiskEngine):
    async def analyze_historical_drawdown(
        self, **arguments: object
    ) -> dict[str, object]:
        result = await super().analyze_historical_drawdown(**arguments)
        result["calculation_method"] = "benchmark_estimate"
        result["source_issues"] = ["market_data_unavailable"]
        return result


class _ValuationEngine:
    def compare_prepay_vs_invest(self, **_arguments: object) -> dict[str, object]:
        return {
            "prepay_npv": 10_000.0,
            "invest_npv": 12_500.0,
            "prepay_irr_percent": 4.0,
            "invest_irr_percent": 7.0,
            "recommendation": "invest",
            "net_benefit_invest_over_prepay": 2_500.0,
            "investment_final_value": 140_255.17,
            "calculation_method": "npv_monthly_cash_flow",
            "assumption_source": "explicit",
        }


class _MarketDataEngine:
    async def get_macro_indicators(self) -> dict[str, object]:
        return {
            "observations": [
                {
                    "metric_id": "inflation_rate",
                    "value_ratio": 0.025,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-07-01",
                    "provider": "openbb",
                    "source_key": "cpi_yoy_us",
                },
                {
                    "metric_id": "risk_free_rate",
                    "value_ratio": 0.041,
                    "unit": "ratio",
                    "entity_id": "instrument:US10Y",
                    "observation_date": "2026-08-13",
                    "provider": "openbb",
                    "source_key": "treasury_10y_us",
                },
                {
                    "metric_id": "gdp_growth",
                    "value_ratio": 0.02,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-04-01",
                    "provider": "openbb",
                    "source_key": "gdp_real_growth_yoy_us",
                },
            ],
            "source": "openbb",
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": [],
        }


class _UnavailableMarketDataEngine:
    async def get_macro_indicators(self) -> dict[str, object]:
        return {
            "observations": [],
            "source": "unavailable",
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": ["macro_provider_unavailable"],
        }


class _BurnRepo(_LedgerRepo):
    def __init__(self) -> None:
        self.window = None

    async def get_monthly_cashflow(self, *, window: object) -> list[dict[str, object]]:
        self.window = window
        return [
            {
                "period": "2026-07",
                "income": 8_000.0,
                "expense": 10_000.0,
                "net": -2_000.0,
                "transaction_count": 2,
            },
            {
                "period": "2026-06",
                "income": 9_000.0,
                "expense": 10_000.0,
                "net": -1_000.0,
                "transaction_count": 1,
            },
        ]


class _EmptyBurnRepo(_LedgerRepo):
    async def get_monthly_cashflow(self, *, window: object) -> list[dict[str, object]]:
        del window
        return [
            {
                "period": "2026-07",
                "income": 0.0,
                "expense": 0.0,
                "net": 0.0,
                "transaction_count": 0,
            }
        ]


class _ScoringEngine:
    def calculate_burn_stats(self, series: list[float]) -> dict[str, object]:
        assert series == [2_000.0, 1_000.0]
        return {
            "mean": 1_500.0,
            "median": 1_500.0,
            "std": 707.11,
            "mad": 500.0,
            "volatility": "Moderate",
        }


class _ZeroScoringEngine:
    def calculate_burn_stats(self, series: list[float]) -> dict[str, object]:
        assert series == [0.0]
        return {
            "mean": 0.0,
            "median": 0.0,
            "std": 0.0,
            "mad": 0.0,
            "volatility": "Unknown",
        }


def test_runway_state_survives_json_boundary_on_strict_models() -> None:
    projection = RunwayProjection(
        base_scenario_months=10.0,
        base_scenario_state=RunwayState.FINITE,
        optimistic_scenario_months=12.0,
        optimistic_scenario_state=RunwayState.FINITE,
        pessimistic_scenario_months=8.0,
        pessimistic_scenario_state=RunwayState.FINITE,
        status="WARNING",
    )
    restored_projection = RunwayProjection.model_validate(
        projection.model_dump(mode="json")
    )
    assert restored_projection.base_scenario_state is RunwayState.FINITE

    risk = SpendingRiskAssessment(
        expense_amount=1_050.0,
        expense_currency="USD",
        liquid_assets_pre=200_000.0,
        liquid_assets_post=198_950.0,
        emergency_coverage_pre_months=31.25,
        emergency_coverage_post_months=31.09,
        emergency_coverage_pre_state=RunwayState.FINITE,
        emergency_coverage_post_state=RunwayState.FINITE,
        net_burn_runway_pre_months=None,
        net_burn_runway_post_months=None,
        net_burn_runway_pre_state=RunwayState.NOT_DEPLETING,
        net_burn_runway_post_state=RunwayState.NOT_DEPLETING,
        status="Warning",
        concentration_ratio=0.005,
        concentration_risk_level="Low",
        opportunity_cost_10yr=2_064.0,
        opportunity_cost_ratio=1.97,
        liquidity_coverage_pre=31.25,
        liquidity_coverage_post=31.09,
        emergency_fund_status="Healthy",
        net_worth=200_000.0,
        recommendation="Caution",
    )
    restored_risk = SpendingRiskAssessment.model_validate(risk.model_dump(mode="json"))
    assert restored_risk.emergency_coverage_pre_state is RunwayState.FINITE
    assert restored_risk.net_burn_runway_pre_state is RunwayState.NOT_DEPLETING
    runway_schema = RunwayProjection.model_json_schema()
    assert runway_schema["properties"]["base_scenario_state"]["$ref"] == (
        "#/$defs/RunwayState"
    )
    assert runway_schema["$defs"]["RunwayState"]["enum"] == [
        "finite",
        "not_depleting",
        "beyond_horizon",
        "depleted",
        "unavailable",
    ]


@pytest.mark.asyncio
async def test_formula_handler_keeps_ledger_and_result_currencies_distinct() -> None:
    snapshot = create_all_tools(quant_agent=SimpleNamespace(sql_repo=_LedgerRepo()))
    tool = next(
        item for item in snapshot.tool_defs if item.name == "quant_eval_formula"
    )
    formulas = [
        {
            "label": "CNY social total",
            "formula": "fg_cny + gyx_cny",
            "unit": "currency",
            "currency": "CNY",
        },
        {
            "label": "HKD social total",
            "formula": "hkd_one + hkd_two",
            "unit": "currency",
            "currency": "HKD",
        },
        {
            "label": "Invalid mixed-currency total",
            "formula": "fg_cny + hkd_one",
            "unit": "currency",
            "currency": "CNY",
        },
    ]
    values = {
        "fg_cny": "88.00",
        "gyx_cny": "863.60",
        "hkd_one": "525.00",
        "hkd_two": "779.40",
    }
    currencies = {
        "fg_cny": "CNY",
        "gyx_cny": "CNY",
        "hkd_one": "HKD",
        "hkd_two": "HKD",
    }
    aliases = {name: f"e_{index + 1:020d}" for index, name in enumerate(values)}
    orders = (
        ("fg_cny", "gyx_cny", "hkd_one", "hkd_two"),
        ("hkd_one", "hkd_two", "fg_cny", "gyx_cny"),
    )
    normalized_results: list[list[dict[str, Any]]] = []

    assert tool.handler is not None
    for order in orders:
        output = await tool.handler(
            {
                "formulas": formulas,
                "extra_context": {
                    name: {
                        "value": values[name],
                        "evidence_alias": aliases[name],
                    }
                    for name in order
                },
                "_quantity_context": {
                    name: {
                        "decimal_value": Decimal(values[name]),
                        "dimension": "currency",
                        "canonical_unit": currencies[name],
                        "currency": currencies[name],
                    }
                    for name in order
                },
            }
        )
        validated = _validate_and_materialize(tool, output)

        assert validated["reporting_currency"] == "HKD"
        assert validated["query_scope"]["reporting_currency"] == "HKD"
        assert validated["batch_status"] == "partial"
        assert validated["success_count"] == 2
        assert validated["failure_count"] == 1
        assert validated["results"][0]["computed"] == "951.60"
        assert validated["results"][0]["currency"] == "CNY"
        assert validated["results"][1]["computed"] == "1304.40"
        assert validated["results"][1]["currency"] == "HKD"
        assert validated["results"][2]["ok"] is False
        assert (
            validated["results"][2]["error_code"]
            == "formula_quantity_identity_mismatch"
        )
        evidence_by_label = {item["label"]: item for item in validated["evidence"]}
        assert evidence_by_label["CNY social total"]["quantity"]["currency"] == "CNY"
        assert evidence_by_label["HKD social total"]["quantity"]["currency"] == "HKD"
        assert "Invalid mixed-currency total" not in evidence_by_label
        normalized_results.append(validated["results"])

    assert normalized_results[0] == normalized_results[1]

    fg_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-normalized",
            "entity_scope": "ledger:ledger-normalized",
            "text_query": "FG",
        }
    )
    gyx_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-normalized",
            "entity_scope": "ledger:ledger-normalized",
            "text_query": "gyx",
        }
    )
    scoped_output = await tool.handler(
        {
            "formulas": [formulas[0]],
            "extra_context": {
                name: {
                    "value": values[name],
                    "evidence_alias": aliases[name],
                }
                for name in ("fg_cny", "gyx_cny")
            },
            "_quantity_context": {
                name: {
                    "decimal_value": Decimal(values[name]),
                    "dimension": "currency",
                    "canonical_unit": "CNY",
                    "currency": "CNY",
                }
                for name in ("fg_cny", "gyx_cny")
            },
            "_scope_context": {
                "fg_cny": {
                    "source_authority": "current_run_live",
                    "scope_payload": fg_scope,
                    "scope_fingerprint": fg_scope["scope_fingerprint"],
                },
                "gyx_cny": {
                    "source_authority": "current_run_live",
                    "scope_payload": gyx_scope,
                    "scope_fingerprint": gyx_scope["scope_fingerprint"],
                },
            },
        }
    )
    scoped_validated = _validate_and_materialize(tool, scoped_output)

    assert scoped_validated["reporting_currency"] == "HKD"
    assert scoped_validated["batch_status"] == "success"
    assert scoped_validated["results"][0]["ok"] is True
    composed = scoped_validated["results"][0]["derived_scope"]
    assert {scope["text_query"] for scope in composed["input_scopes"]} == {"FG", "gyx"}
    assert scoped_validated["evidence"]


@pytest.mark.asyncio
async def test_cashflow_project_runway_uses_normalized_registry_contract() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            cashflow_engine=_CashFlowEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "cashflow_project_runway"
    )

    assert tool.tool_ref == "cashflow_project_runway@2"
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None

    assert tool.handler is not None
    output = await tool.handler(
        {
            "as_of": "2026-08-14",
            "liquid_assets": 100_000.0,
            "monthly_income": 0.0,
            "monthly_expense": 10_000.0,
        }
    )
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "available"
    assert validated["health"]["status"] == "healthy"
    assert validated["reporting_currency"] == "HKD"
    assert validated["input_snapshot"] == {
        "liquid_assets": {"value": 100_000.0, "source": "explicit"},
        "monthly_income": {"value": 0.0, "source": "explicit"},
        "monthly_expense": {"value": 10_000.0, "source": "explicit"},
        "monthly_net_burn": {"value": 10_000.0, "source": "derived"},
    }
    assert "bankruptcy_probability" not in validated
    assert all(
        item["label"] != "Bankruptcy Probability" for item in validated["evidence"]
    )
    assert validated["query_scope"] == {
        "ledger_id": "ledger-normalized",
        "entity_scope": "ledger:ledger-normalized",
        "tool_name": "cashflow_project_runway",
        "as_of": "2026-08-14",
        "timezone": validated["query_scope"]["timezone"],
        "reporting_currency": "HKD",
        "start_date": None,
        "end_date": None,
        "category_range": None,
        "exclude_from_ei": None,
        "arguments": {
            "as_of": "2026-08-14",
            "liquid_assets": 100_000.0,
            "monthly_income": 0.0,
            "monthly_expense": 10_000.0,
        },
        "scope_fingerprint": validated["scope_fingerprint"],
    }
    assert validated["summary_text"]
    assert validated["evidence"]
    base_runway = next(
        item
        for item in validated["evidence"]
        if item["label"] == "Income-Stable Runway"
    )
    assert base_runway["kind"] == "calculation"
    assert base_runway["derivation"] == {
        "expression": "x0 / x1",
        "evaluator_version": "decimal-expression-v1",
        "inputs": [
            {
                "locator": "input_snapshot.liquid_assets.value",
                "alias": None,
            },
            {
                "locator": "input_snapshot.monthly_net_burn.value",
                "alias": None,
            },
        ],
        "precision": 28,
        "rounding_mode": "ROUND_HALF_EVEN",
    }
    assert all(
        item["metadata"]["scope_fingerprint"] == validated["scope_fingerprint"]
        for item in validated["evidence"]
    )
    contradictory_health = {
        **validated,
        "health": {**validated["health"], "status": "empty"},
    }
    with pytest.raises(ValueError, match="availability differs"):
        tool.results.validate_output(contradictory_health)


@pytest.mark.asyncio
async def test_not_depleting_runway_publishes_typed_state_evidence() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            cashflow_engine=_NonDepletingCashFlowEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "cashflow_project_runway"
    )

    assert tool.handler is not None
    output = await tool.handler(
        {
            "as_of": "2026-08-14",
            "liquid_assets": 100_000.0,
            "monthly_income": 10_000.0,
            "monthly_expense": 9_000.0,
        }
    )
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "available"
    assert validated["base_scenario_months"] is None
    assert validated["base_scenario_state"] == "not_depleting"
    state_evidence = next(
        item
        for item in validated["evidence"]
        if item["label"] == "Income-Stable Runway State"
    )
    assert state_evidence["literal"]["lexical_value"] == "not_depleting"
    assert state_evidence["literal"]["datatype"] == "string"
    assert state_evidence["locator"] == "base_scenario_state"


@pytest.mark.asyncio
async def test_runway_resolves_all_ledger_inputs_at_the_explicit_as_of() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_RunwayRepo(),
            cashflow_engine=_CashFlowEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "cashflow_project_runway"
    )

    assert tool.handler is not None
    output = await tool.handler({"as_of": "2026-08-14"})
    validated = _validate_and_materialize(tool, output)

    assert validated["input_source"] == "ledger"
    assert validated["cash_flow_window"]["as_of"] == "2026-08-14"
    assert validated["query_scope"]["as_of"] == "2026-08-14"
    assert validated["query_scope"]["start_date"] == "2026-02-01"
    assert validated["query_scope"]["end_date"] == "2026-07-31"


@pytest.mark.asyncio
async def test_explicit_burn_runway_does_not_query_an_unused_cash_flow_window() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            cashflow_engine=_CashFlowEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "cashflow_project_runway"
    )

    assert tool.handler is not None
    output = await tool.handler(
        {
            "as_of": "2026-08-14",
            "liquid_assets": 100_000.0,
            "monthly_burn": 10_000.0,
        }
    )
    validated = _validate_and_materialize(tool, output)

    assert validated["input_source"] == "explicit"
    assert validated["cash_flow_window"] is None
    assert validated["query_scope"]["start_date"] is None
    assert validated["query_scope"]["end_date"] is None


@pytest.mark.asyncio
async def test_zero_activity_runway_is_typed_empty_not_not_depleting() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_EmptyRunwayRepo(),
            cashflow_engine=_CashFlowEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "cashflow_project_runway"
    )

    assert tool.handler is not None
    output = await tool.handler({"as_of": "2026-08-14"})
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "empty"
    assert validated["health"]["status"] == "empty"
    assert validated["base_scenario_state"] == "unavailable"
    assert [item["label"] for item in validated["evidence"]] == ["Data availability"]


@pytest.mark.asyncio
async def test_risk_drawdown_preserves_method_and_normalized_scope() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            risk_model_engine=_RiskEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "risk_analyze_drawdown"
    )

    assert tool.tool_ref == "risk_analyze_drawdown@2"
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None
    assert tool.handler is not None

    output = await tool.handler(
        {
            "as_of": "2026-08-14",
            "portfolio_holdings": {"SPY": 1.0},
            "current_net_worth": 200_000.0,
            "current_liquid_assets": 100_000.0,
            "scenario": "2020_covid",
        }
    )
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "available"
    assert validated["health"]["status"] == "healthy"
    assert validated["calculation_method"] == "historical_returns"
    assert validated["source_issues"] == []
    assert validated["query_scope"]["as_of"] == "2026-08-14"
    assert validated["query_scope"]["reporting_currency"] == "HKD"
    assert validated["query_scope"]["start_date"] is None
    assert validated["query_scope"]["end_date"] is None
    assert validated["evidence"]
    assert all(
        item["metadata"]["calculation_method"] == "historical_returns"
        for item in validated["evidence"]
        if item["label"] != "Data availability"
    )


@pytest.mark.asyncio
async def test_estimated_drawdown_is_typed_partial_not_observed_data() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            risk_model_engine=_EstimatedRiskEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "risk_analyze_drawdown"
    )

    assert tool.handler is not None
    output = await tool.handler(
        {
            "as_of": "2026-08-14",
            "portfolio_holdings": {"SPY": 1.0},
            "current_net_worth": 200_000.0,
            "current_liquid_assets": 100_000.0,
            "scenario": "2020_covid",
        }
    )
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "partial"
    assert validated["health"]["status"] == "partial"
    assert validated["calculation_method"] == "benchmark_estimate"
    assert validated["source_issues"] == ["market_data_unavailable"]
    assert "historical_market_data" in validated["health"]["failed_sources"]
    assert all(
        item["metadata"]["calculation_method"] == "benchmark_estimate"
        for item in validated["evidence"]
        if item["label"] != "Data availability"
    )


@pytest.mark.asyncio
async def test_drawdown_resolves_point_in_time_inputs_without_cash_flow() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_PositionRepo(),
            risk_model_engine=_RiskEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "risk_analyze_drawdown"
    )

    assert tool.handler is not None
    output = await tool.handler(
        {
            "as_of": "2026-08-14",
            "portfolio_holdings": {"SPY": 1.0},
            "scenario": "2020_covid",
        }
    )
    validated = _validate_and_materialize(tool, output)

    assert validated["input_source"] == "ledger"
    assert validated["current_net_worth"] == 200_000.0
    assert validated["current_liquid_assets"] == 100_000.0
    assert validated["query_scope"]["start_date"] is None
    assert validated["query_scope"]["end_date"] is None


@pytest.mark.asyncio
async def test_drawdown_rejects_a_position_currency_outside_the_ledger_scope() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_MismatchedPositionRepo(),
            risk_model_engine=_RiskEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "risk_analyze_drawdown"
    )

    assert tool.handler is not None
    with pytest.raises(ValueError, match="position currency USD differs"):
        await tool.handler(
            {
                "as_of": "2026-08-14",
                "portfolio_holdings": {"SPY": 1.0},
                "scenario": "2020_covid",
            }
        )


@pytest.mark.asyncio
async def test_prepay_vs_invest_uses_ledger_currency_contract() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            valuation_engine=_ValuationEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "valuation_prepay_vs_invest"
    )

    assert tool.tool_ref == "valuation_prepay_vs_invest@2"
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None
    assert tool.handler is not None

    output = await tool.handler(
        {
            "as_of": "2026-08-14",
            "prepay_amount": 100_000.0,
            "mortgage_rate": 4.0,
            "expected_return": 0.07,
            "years": 5,
        }
    )
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "available"
    assert validated["health"] == {
        "status": "healthy",
        "available_sources": ["deterministic_valuation_engine"],
        "failed_sources": [],
        "missing_data_types": [],
        "stale_data_warning": False,
        "user_action_required": None,
        "error_details": {},
    }
    assert validated["reporting_currency"] == "HKD"
    assert validated["query_scope"]["reporting_currency"] == "HKD"
    assert validated["query_scope"]["as_of"] == "2026-08-14"
    assert validated["evidence"]
    net_benefit = next(
        item
        for item in validated["evidence"]
        if item["label"] == "Net Benefit (Invest - Prepay)"
    )
    assert net_benefit["kind"] == "calculation"
    assert net_benefit["derivation"] == {
        "expression": "x0 - x1",
        "evaluator_version": "decimal-expression-v1",
        "inputs": [
            {"locator": "invest_npv", "alias": None},
            {"locator": "prepay_npv", "alias": None},
        ],
        "precision": 28,
        "rounding_mode": "ROUND_HALF_EVEN",
    }
    inconsistent_net_benefit = {
        **validated,
        "net_benefit_invest_over_prepay": 1.0,
    }
    with pytest.raises(ValueError, match="net benefit differs"):
        tool.results.validate_output(inconsistent_net_benefit)


@pytest.mark.asyncio
async def test_macro_indicators_preserve_provider_and_typed_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import date

    monkeypatch.setattr(
        "vestry.orchestrator.tools.handlers.market.ledger_business_date",
        lambda: date(2026, 8, 14),
    )
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            market_data_engine=_MarketDataEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "market_macro_indicators"
    )

    assert tool.tool_ref == "market_macro_indicators@2"
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None
    assert tool.handler is not None

    output = await tool.handler({"as_of": "2026-08-14"})
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "available"
    assert validated["health"]["status"] == "healthy"
    assert validated["source"] == "openbb"
    assert validated["retrieved_at"] == "2026-08-14T09:30:00+00:00"
    assert validated["source_issues"] == []
    assert [item["metric_id"] for item in validated["observations"]] == [
        "inflation_rate",
        "risk_free_rate",
        "gdp_growth",
    ]
    assert "fx_rates" not in validated
    assert "inflation_rate" not in validated
    assert validated["query_scope"]["as_of"] == "2026-08-14"
    assert validated["evidence"]
    assert all(
        item["metadata"]["provider"] == "openbb"
        for item in validated["evidence"]
        if item["kind"] != "context"
    )
    inflation_evidence = next(
        item
        for item in validated["evidence"]
        if item["label"] == "Inflation Rate (CPI)"
    )
    assert inflation_evidence["quantity"]["temporal_scope"] == "2026-07-01"
    assert inflation_evidence["quantity"]["entity_scope"] == "country:US"


@pytest.mark.asyncio
async def test_macro_provider_failure_is_typed_unavailable_without_fake_rates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import date

    monkeypatch.setattr(
        "vestry.orchestrator.tools.handlers.market.ledger_business_date",
        lambda: date(2026, 8, 14),
    )
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            market_data_engine=_UnavailableMarketDataEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "market_macro_indicators"
    )

    assert tool.handler is not None
    output = await tool.handler({"as_of": "2026-08-14"})
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "unavailable"
    assert validated["health"]["status"] == "unavailable"
    assert validated["source"] == "unavailable"
    assert validated["observations"] == []
    assert [item["label"] for item in validated["evidence"]] == ["Data availability"]


@pytest.mark.asyncio
async def test_macro_indicators_reject_a_historical_scope_the_provider_cannot_serve(
    monkeypatch,
) -> None:
    from datetime import date

    monkeypatch.setattr(
        "vestry.orchestrator.tools.handlers.market.ledger_business_date",
        lambda: date(2026, 8, 14),
    )
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            market_data_engine=_MarketDataEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "market_macro_indicators"
    )

    assert tool.handler is not None
    with pytest.raises(ValueError, match="only serves the current business date"):
        await tool.handler({"as_of": "2026-08-13"})


@pytest.mark.asyncio
async def test_burn_stats_carries_observation_window_and_currency() -> None:
    repository = _BurnRepo()
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=repository,
            scoring_engine=_ScoringEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "scoring_burn_stats"
    )

    assert tool.tool_ref == "scoring_burn_stats@2"
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None
    assert tool.handler is not None

    output = await tool.handler({"as_of": "2026-08-14", "months": 2})
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "available"
    assert validated["health"]["status"] == "healthy"
    assert validated["input_source"] == "ledger"
    assert validated["observation_count"] == 2
    assert validated["source_transaction_count"] == 3
    assert validated["observations"] == [
        {"period": "2026-07", "burn": 2_000.0, "transaction_count": 2},
        {"period": "2026-06", "burn": 1_000.0, "transaction_count": 1},
    ]
    assert validated["cash_flow_window"]["start_date"] == "2026-06-01"
    assert validated["cash_flow_window"]["end_date"] == "2026-07-31"
    assert validated["query_scope"]["start_date"] == "2026-06-01"
    assert validated["query_scope"]["end_date"] == "2026-07-31"
    assert validated["reporting_currency"] == "HKD"
    assert validated["evidence"]
    mean_evidence = next(
        item for item in validated["evidence"] if item["label"] == "Mean Burn Rate"
    )
    assert mean_evidence["kind"] == "calculation"
    assert mean_evidence["derivation"]["expression"] == "(x0 + x1) / 2"
    assert [item["locator"] for item in mean_evidence["derivation"]["inputs"]] == [
        "observations.0.burn",
        "observations.1.burn",
    ]
    mad_evidence = next(
        item for item in validated["evidence"] if item["label"] == "Burn MAD"
    )
    assert mad_evidence["kind"] == "calculation"
    volatility_evidence = next(
        item
        for item in validated["evidence"]
        if item["label"] == "Burn Volatility Band"
    )
    assert volatility_evidence["literal"]["lexical_value"] == "Moderate"
    assert volatility_evidence["locator"] == "volatility"


@pytest.mark.asyncio
async def test_zero_transaction_burn_window_is_empty_not_zero_burn_evidence() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_EmptyBurnRepo(),
            scoring_engine=_ZeroScoringEngine(),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "scoring_burn_stats"
    )

    assert tool.handler is not None
    output = await tool.handler({"as_of": "2026-08-14", "months": 1})
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "empty"
    assert validated["health"]["status"] == "empty"
    assert validated["source_transaction_count"] == 0
    assert [item["label"] for item in validated["evidence"]] == ["Data availability"]


@pytest.mark.asyncio
async def test_normalized_handlers_reject_ambiguous_or_noncanonical_inputs() -> None:
    snapshot = create_all_tools(
        quant_agent=SimpleNamespace(
            sql_repo=_LedgerRepo(),
            cashflow_engine=_CashFlowEngine(),
            risk_model_engine=_RiskEngine(),
            scoring_engine=_ZeroScoringEngine(),
        )
    )
    tools = {item.name: item for item in snapshot.tool_defs}

    with pytest.raises(ValueError, match="as_of is required"):
        assert tools["risk_analyze_drawdown"].handler is not None
        await tools["risk_analyze_drawdown"].handler(
            {
                "portfolio_holdings": {"SPY": 1.0},
                "current_net_worth": 200_000.0,
                "current_liquid_assets": 100_000.0,
            }
        )

    with pytest.raises(ValueError, match="must sum to 1"):
        assert tools["risk_analyze_drawdown"].handler is not None
        await tools["risk_analyze_drawdown"].handler(
            {
                "as_of": "2026-08-14",
                "portfolio_holdings": {"SPY": 0.5},
                "current_net_worth": 200_000.0,
                "current_liquid_assets": 100_000.0,
            }
        )

    with pytest.raises(ValueError, match="cannot be combined"):
        assert tools["cashflow_project_runway"].handler is not None
        await tools["cashflow_project_runway"].handler(
            {
                "as_of": "2026-08-14",
                "liquid_assets": 100_000.0,
                "monthly_income": 10_000.0,
                "monthly_burn": 2_000.0,
            }
        )


def test_retired_cashflower_engine_is_absent_from_runtime_manifests() -> None:
    manifest_paths = (
        _REPO_ROOT / "pyproject.toml",
        _REPO_ROOT / "desktop/requirements-runtime.in",
        _REPO_ROOT / "desktop/requirements-runtime.lock",
    )
    for path in manifest_paths:
        assert "cashflower" not in path.read_text(encoding="utf-8").casefold()

    quant_sources = (_REPO_ROOT / "vestry/agents/quant").rglob("*.py")
    assert all(
        "cashflower" not in path.read_text(encoding="utf-8").casefold()
        for path in quant_sources
    )
