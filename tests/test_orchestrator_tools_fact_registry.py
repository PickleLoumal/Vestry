"""
Regression tests for Response tool registry, ToolFactConfig parity, and fact extractors.

Uses verification-before-completion: run ``pytest tests/test_orchestrator_tools_fact_registry.py -q``.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from vestry.agents.quant.engine_facts import (
    extract_allocation_facts,
    extract_anomaly_facts,
    extract_balance_facts,
    extract_bankruptcy_prob_facts,
    extract_burn_stats_facts,
    extract_debt_score_facts,
    extract_drawdown_facts,
    extract_formula_facts,
    extract_fx_rate_facts,
    extract_life_event_facts,
    extract_macro_facts,
    extract_market_facts,
    extract_no_facts,
    extract_portfolio_risk_facts,
    extract_prepay_vs_invest_facts,
    extract_runway_projection_facts,
    extract_stress_test_facts,
)
from vestry.agents.quant.facts import extract_quant_facts


def _function_names_from_registry(tools: list[dict]) -> set[str]:
    return {t["name"] for t in tools if t.get("type") == "function" and "name" in t}


@pytest.fixture
def empty_registry():
    from vestry.orchestrator import tools as ot

    return ot.create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=None,
    )


def test_tool_fact_configs_cover_all_function_tools(empty_registry) -> None:
    from vestry.agents.ledger.tools import (
        create_default_proposal_service,
        create_ledger_proposal_tools,
    )
    from vestry.orchestrator.tools import TOOL_FACT_CONFIGS

    _, proposal_handlers = create_ledger_proposal_tools(create_default_proposal_service())
    proposal_names = set(proposal_handlers)
    function_names = _function_names_from_registry(empty_registry.tools)
    vestry_function_tools = function_names - proposal_names
    configured = set(TOOL_FACT_CONFIGS)

    assert configured == vestry_function_tools, (
        f"TOOL_FACT_CONFIGS mismatch:\n"
        f"  only in config: {sorted(configured - vestry_function_tools)}\n"
        f"  only in registry: {sorted(vestry_function_tools - configured)}"
    )


def test_every_configured_tool_has_handler(empty_registry) -> None:
    from vestry.orchestrator.tools import TOOL_FACT_CONFIGS

    for name in TOOL_FACT_CONFIGS:
        assert name in empty_registry.custom_tool_handlers, f"missing handler: {name}"


def test_budget_diagnostics_tool_is_registered_end_to_end(empty_registry) -> None:
    from vestry.orchestrator.tools import TOOL_FACT_CONFIGS

    function_names = _function_names_from_registry(empty_registry.tools)

    assert "quant_get_budget_diagnostics" in function_names
    assert "quant_get_budget_diagnostics" in empty_registry.custom_tool_handlers
    assert TOOL_FACT_CONFIGS["quant_get_budget_diagnostics"].extractors == (
        extract_quant_facts,
    )


def test_tool_fact_config_exposes_optional_source_override() -> None:
    from vestry.orchestrator.tools import ToolFactConfig

    params = inspect.signature(ToolFactConfig).parameters
    assert "fact_source_override" in params


def test_attach_facts_applies_configured_source_override() -> None:
    import vestry.orchestrator.tools as ot

    params = inspect.signature(ot.ToolFactConfig).parameters
    assert "fact_source_override" in params

    cfg = ot.ToolFactConfig(
        extractors=(lambda payload: [
            {"source": "quant", "label": "A", "display_value": "1"},
            {"source": "calc", "label": "B", "display_value": "2"},
        ],),
        fact_source_override="scout",
    )
    previous = ot.TOOL_FACT_CONFIGS.get("__override_test__")
    ot.TOOL_FACT_CONFIGS["__override_test__"] = cfg
    try:
        out = ot._attach_facts("__override_test__", {"ok": True})
    finally:
        if previous is None:
            ot.TOOL_FACT_CONFIGS.pop("__override_test__", None)
        else:
            ot.TOOL_FACT_CONFIGS["__override_test__"] = previous

    assert {fact["source"] for fact in out["facts"]} == {"scout"}


def test_quant_deep_scan_preserves_mixed_quant_and_calc_sources() -> None:
    import vestry.orchestrator.tools as ot

    out = ot._attach_facts(
        "quant_deep_scan",
        {
            "report": {
                "metrics": {
                    "survival_runway": {"months": 4.0, "status": "ok", "recommendation": ""},
                    "burn_rate": {"mean": 3610.0, "median": 3500.0, "std": 100.0, "mad": 80.0, "volatility": "low"},
                    "avg_monthly_income": 37_560.0,
                    "avg_monthly_expense": 33_509.0,
                    "avg_monthly_net_flow": 4_051.0,
                    "savings_rate": 10.8,
                },
                "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
            }
        },
    )

    assert {fact["source"] for fact in out["facts"]} >= {"quant", "calc"}


def test_extract_quant_facts_skips_balance_sheet_when_net_worth_in_metrics() -> None:
    """deep_scan-style payload must not emit Net Worth / Total Assets facts (quant_get_balance owns those)."""
    payload = {
        "report": {
            "metrics": {
                "net_worth": {
                    "net_worth": 92_214.0,
                    "total_assets": 95_959.0,
                    "total_liabilities": 3_745.0,
                    "base_currency": "HKD",
                    "financial_structure": {
                        "liquidity_coverage_months": 2.9,
                        "debt_quality_score": 0.0,
                    },
                },
                "survival_runway": {"months": 4.0, "status": "ok", "recommendation": ""},
                "burn_rate": {"mean": 3610.0, "median": 3500.0, "std": 100.0, "mad": 80.0, "volatility": "low"},
                "avg_monthly_income": 37_560.0,
                "avg_monthly_expense": 33_509.0,
                "avg_monthly_net_flow": 4_051.0,
                "savings_rate": 10.8,
            },
            "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
        },
    }
    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert "Net Worth" not in labels
    assert "Total Assets" not in labels
    assert "Total Liabilities" not in labels
    assert "Liquidity Coverage" not in labels
    assert "Debt Quality Score" not in labels
    # Cash-flow style facts should still appear
    assert "Burn Rate" in labels or "Net-Burn Runway (3-mo)" in labels


def test_extract_balance_facts_from_balance_key() -> None:
    rows = extract_balance_facts(
        {
            "balance": {
                "net_worth": 92_214.0,
                "total_assets": 95_959.0,
                "total_liabilities": 3_745.0,
                "liquid_assets": 50_000.0,
                "currency": "HKD",
            }
        }
    )
    labels = {r["label"] for r in rows}
    assert {"Net Worth", "Total Assets", "Total Liabilities", "Liquid Assets"} <= labels
    assert all(r["source"] == "quant" for r in rows)


def test_extract_market_facts_uses_scout_source() -> None:
    rows = extract_market_facts(
        {
            "market_data": {
                "TSLA": {"price": 361.83, "currency": "USD", "source_url": "https://example.com/tsla"},
            }
        }
    )
    assert len(rows) == 1
    assert rows[0]["source"] == "scout"
    assert rows[0]["label"] == "TSLA Price"


def test_attach_facts_merges_extractors() -> None:
    import vestry.orchestrator.tools as ot

    out = ot._attach_facts(
        "quant_get_balance",
        {"balance": {"net_worth": 1.0, "currency": "HKD"}},
    )
    assert out["tool_name"] == "quant_get_balance"
    assert "facts" in out and len(out["facts"]) >= 1
    assert out.get("summary") == "Checking balance"


@pytest.mark.parametrize(
    "tool_name,sample_payload,min_facts",
    [
        ("cashflow_project_runway", {"base_scenario_months": 12.0, "bankruptcy_probability": 0.05}, 1),
        ("cashflow_simulate_life_event", {"event_type": "job_loss", "runway_before": 10.0, "runway_after": 6.0}, 1),
        ("cashflow_bankruptcy_prob", {"bankruptcy_probability": 0.1, "median_final_assets": 50_000.0}, 1),
        ("risk_portfolio_analysis", {"cvar_95": 0.12, "volatility": 0.2, "max_drawdown": -0.15}, 1),
        ("risk_optimize_allocation", {"optimization_method": "risk_parity", "recommended_allocation": {"A": 0.5, "B": 0.5}}, 1),
        ("risk_stress_test", {"scenario": "2020_covid", "portfolio_return": -0.2, "max_drawdown": 0.25}, 1),
        ("risk_analyze_drawdown", {"scenario_id": "x", "peak_to_trough_loss_pct": -0.3, "max_drawdown": 0.2}, 1),
        ("valuation_debt_score", {"dscr": 1.4, "quality_score": 72.0, "monthly_mortgage_payment": 8000.0}, 1),
        (
            "valuation_prepay_vs_invest",
            {"prepay_npv": 100.0, "invest_npv": 120.0, "difference": 20.0, "recommendation": "invest"},
            1,
        ),
        ("market_macro_indicators", {"inflation_rate": 3.2, "risk_free_rate": 4.1, "gdp_growth": 2.0}, 1),
        ("market_fx_rates", {"base_currency": "HKD", "rates": {"HKD_USD": 0.128}}, 1),
        ("scoring_burn_stats", {"mean": 100.0, "median": 90.0, "std": 10.0}, 1),
        ("scoring_anomaly_detection", {"anomalies": [{"label": "Jan", "value": 999.0, "zscore": 3.0}]}, 1),
        ("quant_eval_formula", {"results": [{"ok": True, "formula": "1+1", "label": "t", "computed": 2.0}]}, 1),
        ("quant_account_snapshot", {"account": {"name": "HSBC One", "current_balance": 100.0, "currency_code": "HKD"}}, 1),
        ("quant_get_accounts", {"categories": []}, 0),
        ("market_historical_returns", {"data": {"a": [1, 2]}}, 0),
    ],
)
def test_tool_fact_extractor_smoke(tool_name: str, sample_payload: dict, min_facts: int) -> None:
    import vestry.orchestrator.tools as ot

    cfg = ot.TOOL_FACT_CONFIGS[tool_name]
    facts: list = []
    for ext in cfg.extractors:
        facts.extend(ext(sample_payload))
    assert len(facts) >= min_facts, f"{tool_name}: expected >= {min_facts} facts, got {len(facts)}"


def test_direct_extractor_functions_smoke() -> None:
    assert extract_runway_projection_facts({"base_scenario_months": 6.0})
    assert extract_life_event_facts({"event_type": "x", "impact_months": 2.0})
    assert extract_bankruptcy_prob_facts({"bankruptcy_probability": 0.2})
    assert extract_portfolio_risk_facts({"cvar_95": 0.1})
    assert extract_allocation_facts({"recommended_allocation": {"SPY": 1.0}, "optimization_method": "x"})
    assert extract_stress_test_facts({"scenario": "s", "portfolio_return": -0.1})
    assert extract_drawdown_facts({"scenario_id": "s", "peak_to_trough_loss_pct": -0.2})
    assert extract_debt_score_facts({"quality_score": 50.0})
    assert extract_prepay_vs_invest_facts({"prepay_npv": 1.0, "invest_npv": 2.0})
    assert extract_macro_facts({"inflation_rate": 2.0})
    assert extract_fx_rate_facts({"base_currency": "HKD", "rates": {"HKD_EUR": 0.11}})
    assert extract_burn_stats_facts({"mean": 1.0})
    assert extract_anomaly_facts({"anomalies": [{"label": "a", "value": 1.0, "zscore": 2.0}]})
    assert extract_formula_facts({"results": [{"ok": True, "formula": "x", "computed": 1.0}]})
    assert extract_no_facts({"x": 1}) == []


def test_cashflow_projection_facts_use_explicit_income_assumption_labels() -> None:
    rows = extract_runway_projection_facts(
        {
            "base_scenario_months": 6.0,
            "optimistic_scenario_months": 9.0,
            "pessimistic_scenario_months": 4.0,
        }
    )
    labels = {row["label"] for row in rows}

    assert "Runway (Base)" not in labels
    assert "Runway (Optimistic)" not in labels
    assert "Runway (Pessimistic)" not in labels
    assert "Income-Stable Runway" in labels
    assert "Income-Stable Runway (Optimistic Scenario)" not in labels
    assert "Income-Stable Runway (Pessimistic Scenario)" not in labels


def test_life_event_facts_use_explicit_income_assumption_labels() -> None:
    rows = extract_life_event_facts(
        {
            "event_type": "income_shock",
            "runway_before": 8.0,
            "runway_after": 5.0,
            "impact_months": -3.0,
        }
    )
    labels = {row["label"] for row in rows}

    assert "Runway Impact" not in labels
    assert "Income-Stable Runway Before income_shock" in labels
    assert "Income-Stable Runway After income_shock" in labels
    assert "Income-Stable Runway Impact" in labels
