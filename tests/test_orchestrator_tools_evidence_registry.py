"""
Regression tests for the Response registry, evidence configs, and extractors.

Uses verification-before-completion: run
``pytest tests/test_orchestrator_tools_evidence_registry.py -q``.
"""

from __future__ import annotations

import inspect
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.agents.quant.engine_evidence import (
    extract_allocation_evidence,
    extract_anomaly_evidence,
    extract_balance_evidence,
    extract_bankruptcy_prob_evidence,
    extract_burn_stats_evidence,
    extract_debt_score_evidence,
    extract_drawdown_evidence,
    extract_formula_evidence,
    extract_fx_rate_evidence,
    extract_life_event_evidence,
    extract_macro_evidence,
    extract_market_evidence,
    extract_market_history_evidence,
    extract_portfolio_risk_evidence,
    extract_prepay_vs_invest_evidence,
    extract_runway_projection_evidence,
    extract_stress_test_evidence,
)
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.agents.scout.evidence import extract_scout_evidence
from vestry.attribution.tool_evidence import EvidenceObservation


def _function_names_from_registry(tools: list[dict]) -> set[str]:
    return {t["name"] for t in tools if t.get("type") == "function" and "name" in t}


@pytest.fixture
def empty_registry():
    from vestry.agents.ledger.tools import create_default_proposal_service
    from vestry.orchestrator import tools as ot

    return ot.create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=create_default_proposal_service(),
    )


def test_tool_evidence_configs_cover_all_function_tools(empty_registry) -> None:
    from vestry.agents.ledger.tools import (
        create_default_proposal_service,
        create_ledger_proposal_tools,
    )
    from vestry.orchestrator.tools import TOOL_EVIDENCE_CONFIGS

    _, proposal_handlers = create_ledger_proposal_tools(
        create_default_proposal_service()
    )
    proposal_names = set(proposal_handlers) - {"bookkeeping_suggest_defaults"}
    function_names = {tool_def.name for tool_def in empty_registry.tool_defs}
    vestry_function_tools = function_names - proposal_names
    configured = set(TOOL_EVIDENCE_CONFIGS)

    assert configured <= vestry_function_tools, (
        f"TOOL_EVIDENCE_CONFIGS mismatch:\n"
        f"  only in config: {sorted(configured - vestry_function_tools)}\n"
        f"  only in registry: {sorted(vestry_function_tools - configured)}"
    )


def test_every_configured_tool_has_handler(empty_registry) -> None:
    from vestry.orchestrator.tools import TOOL_EVIDENCE_CONFIGS

    for name in TOOL_EVIDENCE_CONFIGS:
        assert empty_registry.get_tool_def(name) is not None, (
            f"missing definition: {name}"
        )


def test_budget_diagnostics_tool_is_registered_end_to_end(empty_registry) -> None:
    from vestry.orchestrator.tools import TOOL_EVIDENCE_CONFIGS

    function_names = _function_names_from_registry(empty_registry.provider_tools())

    assert "quant_get_budget_diagnostics" not in function_names
    assert "quant_get_budget_diagnostics" in empty_registry.handlers
    assert (
        empty_registry.get_tool_def("quant_get_budget_diagnostics").catalog.exposure
        == "searchable"
    )
    assert TOOL_EVIDENCE_CONFIGS["quant_get_budget_diagnostics"].extractors == (
        extract_quant_evidence,
    )


def test_tool_evidence_config_exposes_optional_source_override() -> None:
    from vestry.orchestrator.tools import ToolEvidenceConfig

    params = inspect.signature(ToolEvidenceConfig).parameters
    assert "source_override" in params


def test_attach_evidence_applies_configured_source_override() -> None:
    import vestry.orchestrator.tools as ot

    params = inspect.signature(ot.ToolEvidenceConfig).parameters
    assert "source_override" in params

    cfg = ot.ToolEvidenceConfig(
        extractors=(
            lambda _payload: [
                EvidenceObservation(
                    source="quant",
                    kind="metric",
                    label="A",
                    display_value="1",
                    locator="a",
                ),
                EvidenceObservation(
                    source="calc",
                    kind="observation",
                    label="B",
                    display_value="2",
                    locator="b",
                ),
            ],
        ),
        source_override="scout",
    )
    previous = ot.TOOL_EVIDENCE_CONFIGS.get("__override_test__")
    ot.TOOL_EVIDENCE_CONFIGS["__override_test__"] = cfg
    try:
        out = ot._attach_evidence(
            "__override_test__",
            {"ok": True, "a": "1", "b": "2"},
        )
    finally:
        if previous is None:
            ot.TOOL_EVIDENCE_CONFIGS.pop("__override_test__", None)
        else:
            ot.TOOL_EVIDENCE_CONFIGS["__override_test__"] = previous

    assert {fact["source"] for fact in out["evidence"]} == {"scout"}


def test_quant_deep_scan_preserves_mixed_quant_and_calc_sources() -> None:
    import vestry.orchestrator.tools as ot

    out = ot._attach_evidence(
        "quant_deep_scan",
        {
            "reporting_currency": "HKD",
            "report": {
                "metrics": {
                    "survival_runway": {
                        "months": 4.0,
                        "status": "ok",
                        "recommendation": "",
                    },
                    "burn_rate": {
                        "mean": 3610.0,
                        "median": 3500.0,
                        "std": 100.0,
                        "mad": 80.0,
                        "volatility": "low",
                    },
                    "avg_monthly_income": 37_560.0,
                    "avg_monthly_expense": 33_509.0,
                    "avg_monthly_net_flow": 4_051.0,
                    "savings_rate_percent": 10.8,
                },
                "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
            },
        },
    )

    assert {fact["source"] for fact in out["evidence"]} >= {"quant", "calc"}


def test_quant_deep_scan_does_not_publish_point_in_time_balance_evidence() -> None:
    import vestry.orchestrator.tools as ot

    out = ot._attach_evidence(
        "quant_deep_scan",
        {
            "reporting_currency": "HKD",
            "report": {
                "metrics": {
                    "net_worth": {
                        "net_worth": 92_214.0,
                        "total_assets": 95_959.0,
                        "total_liabilities": 3_745.0,
                        "reporting_currency": "HKD",
                        "financial_structure": {"liquid_assets": 50_000.0},
                    },
                    "burn_rate": {
                        "mean": 3_610.0,
                        "median": 3_500.0,
                        "std": 100.0,
                        "mad": 80.0,
                        "volatility": "low",
                    },
                },
                "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
            },
        },
    )

    labels = {item["label"] for item in out["evidence"]}
    assert labels.isdisjoint(
        {"Net Worth", "Total Assets", "Total Liabilities", "Liquid Assets"}
    )


def test_quant_deep_scan_resolves_duplicate_scan_from_nested_report_meta() -> None:
    import vestry.orchestrator.tools as ot

    out = ot._attach_evidence(
        "quant_deep_scan",
        {
            "reporting_currency": "HKD",
            "report": {
                "metrics": {},
                "meta": {
                    "query_type": "deep_scan",
                    "cash_flow_months": 3,
                    "duplicate_scan": {"high_confidence_group_count": 2},
                },
            },
        },
    )

    duplicate_count = next(
        item
        for item in out["evidence"]
        if item["label"] == "High-confidence duplicate group count"
    )
    assert duplicate_count["locator"] == (
        "report.meta.duplicate_scan.high_confidence_group_count"
    )


def test_cashflow_summary_evidence_carries_metric_and_window_semantics() -> None:
    rows = extract_quant_evidence(
        {
            "reporting_currency": "HKD",
            "report": {
                "metrics": {
                    "avg_monthly_income": 37_560.0,
                    "avg_monthly_expense": 33_509.0,
                    "avg_monthly_net_flow": 4_051.0,
                    "savings_rate_percent": 10.8,
                },
                "meta": {"query_type": "deep_scan", "cash_flow_months": 6},
            },
        }
    )
    by_label = {row.label: row for row in rows}

    assert by_label["Avg Monthly Income"].metadata == {
        "metric_type": "avg_monthly_income",
        "period": "last_6_months",
    }
    assert by_label["Avg Monthly Expense"].metadata["metric_type"] == (
        "avg_monthly_expense"
    )
    assert by_label["Avg Monthly Net Flow"].metadata["metric_type"] == (
        "avg_monthly_net_flow"
    )
    assert by_label["Savings Rate (6-mo)"].metadata["metric_type"] == "savings_rate"
    assert by_label["Savings Rate (6-mo)"].display_value == "10.80%"
    assert by_label["Avg Monthly Income"].per_unit == "month"
    assert by_label["Avg Monthly Expense"].per_unit == "month"
    assert by_label["Avg Monthly Net Flow"].per_unit == "month"
    assert all(
        by_label[label].temporal_scope == "last_6_months"
        for label in (
            "Avg Monthly Income",
            "Avg Monthly Expense",
            "Avg Monthly Net Flow",
            "Savings Rate (6-mo)",
        )
    )


def test_burn_stats_evidence_is_currency_per_month() -> None:
    rows = extract_burn_stats_evidence(
        {"mean": 12_000.0, "median": 11_500.0, "std": 500.0, "currency": "HKD"}
    )
    by_label = {row.label: row for row in rows}

    assert by_label["Mean Burn Rate"].per_unit == "month"
    assert by_label["Median Burn Rate"].per_unit == "month"
    assert by_label["Burn Volatility (StdDev)"].per_unit == "month"


def test_extract_quant_evidence_skips_balance_sheet_when_net_worth_in_metrics() -> None:
    """Deep scan must leave balance-sheet evidence to quant_get_balance."""
    payload = {
        "reporting_currency": "HKD",
        "report": {
            "metrics": {
                "net_worth": {
                    "net_worth": 92_214.0,
                    "total_assets": 95_959.0,
                    "total_liabilities": 3_745.0,
                    "base_currency": "HKD",
                    "financial_structure": {
                        "liquidity_coverage": {
                            "state": "available",
                            "months": 2.9,
                        },
                        "debt_quality_score": 0.0,
                    },
                },
                "survival_runway": {
                    "months": 4.0,
                    "status": "ok",
                    "recommendation": "",
                },
                "burn_rate": {
                    "mean": 3610.0,
                    "median": 3500.0,
                    "std": 100.0,
                    "mad": 80.0,
                    "volatility": "low",
                },
                "avg_monthly_income": 37_560.0,
                "avg_monthly_expense": 33_509.0,
                "avg_monthly_net_flow": 4_051.0,
                "savings_rate_percent": 10.8,
            },
            "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
        },
    }
    rows = extract_quant_evidence(payload)
    labels = {r.label for r in rows}

    assert "Net Worth" not in labels
    assert "Total Assets" not in labels
    assert "Total Liabilities" not in labels
    assert "Liquidity Coverage" not in labels
    assert "Debt Quality Score" not in labels
    # Cash-flow style evidence should still appear
    assert "Burn Rate" in labels or "Net-Burn Runway (3-mo)" in labels


def test_income_and_expense_shares_store_replayable_decimal_formulas() -> None:
    payload = {
        "income_breakdown": {
            "currency": "HKD",
            "period": "2026-05-01 to 2026-07-21",
            "start_date": "2026-05-01",
            "end_date": "2026-07-21",
            "total_income": "92500.00",
            "sources": [{"name": "Salary", "amount": "84000.00"}],
        },
        "expense_breakdown": {
            "currency": "HKD",
            "period": "2026-05-01 to 2026-07-21",
            "start_date": "2026-05-01",
            "end_date": "2026-07-21",
            "total_expense": "105151.36",
            "categories": [{"name": "Groceries", "amount": "12197.56"}],
        },
    }

    rows = extract_quant_evidence(payload)
    shares = [
        row
        for row in rows
        if row.label.startswith(("Income Share", "Expense Share"))
    ]

    assert {row.display_value for row in shares} == {"90.8%", "11.6%"}
    assert all(row.derivation is not None for row in shares)
    assert all(
        row.derivation and row.derivation.expression == "round(x0 / x1 * 100, 1)"
        for row in shares
    )
    assert all(
        row.metadata and row.metadata["period_start_date"] == "2026-05-01"
        for row in shares
    )


def test_extract_balance_evidence_from_balance_key() -> None:
    rows = extract_balance_evidence(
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
    labels = {r.label for r in rows}
    assert {"Net Worth", "Total Assets", "Total Liabilities", "Liquid Assets"} <= labels
    assert all(r.source == "quant" for r in rows)
    assert {r.metadata["metric_type"] for r in rows} == {
        "net_worth",
        "total_assets",
        "total_liabilities",
        "liquid_assets",
    }


def test_extract_market_evidence_uses_scout_source() -> None:
    rows = extract_market_evidence(
        {
            "market_data": {
                "TSLA": {
                    "price": 361.83,
                    "currency": "USD",
                    "source_url": "https://example.com/tsla",
                },
            }
        }
    )
    assert len(rows) == 1
    assert rows[0].source == "scout"
    assert rows[0].label == "TSLA Price"


def test_attach_evidence_merges_extractors() -> None:
    import vestry.orchestrator.tools as ot

    out = ot._attach_evidence(
        "quant_get_balance",
        {"balance": {"net_worth": 1.0, "currency": "HKD"}},
    )
    assert out["tool_name"] == "quant_get_balance"
    assert "evidence" in out and len(out["evidence"]) >= 1
    assert out.get("summary") == "Checking balance"


@pytest.mark.parametrize(
    "tool_name,sample_payload,min_evidence",
    [
        (
            "cashflow_project_runway",
            {"base_scenario_months": 12.0, "bankruptcy_probability": 0.05},
            1,
        ),
        (
            "cashflow_simulate_life_event",
            {"event_type": "job_loss", "runway_before": 10.0, "runway_after": 6.0},
            1,
        ),
        (
            "cashflow_bankruptcy_prob",
            {
                "bankruptcy_probability": 0.1,
                "median_final_assets": 50_000.0,
                "currency": "HKD",
            },
            1,
        ),
        (
            "risk_portfolio_analysis",
            {"cvar_95": 0.12, "volatility": 0.2, "max_drawdown": -0.15},
            1,
        ),
        (
            "risk_optimize_allocation",
            {
                "optimization_method": "risk_parity",
                "recommended_allocation": {"A": 0.5, "B": 0.5},
            },
            1,
        ),
        (
            "risk_stress_test",
            {"scenario": "2020_covid", "portfolio_return": -0.2, "max_drawdown": 0.25},
            1,
        ),
        (
            "risk_analyze_drawdown",
            {
                "scenario_id": "2020_covid",
                "scenario_start_date": "2020-02-19",
                "scenario_end_date": "2020-03-23",
                "peak_to_trough_loss_pct": 0.3,
                "max_drawdown": 0.2,
                "calculation_method": "historical_returns",
                "source_issues": [],
            },
            1,
        ),
        (
            "valuation_debt_score",
            {
                "dscr": 1.4,
                "quality_score": 72.0,
                "monthly_mortgage_payment": 8000.0,
                "currency": "HKD",
            },
            1,
        ),
        (
            "valuation_prepay_vs_invest",
            {
                "prepay_npv": 100.0,
                "invest_npv": 120.0,
                "net_benefit_invest_over_prepay": 20.0,
                "recommendation": "invest",
                "currency": "HKD",
            },
            1,
        ),
        (
            "market_macro_indicators",
            {
                "observations": [
                    {
                        "metric_id": "inflation_rate",
                        "value_ratio": 0.032,
                        "unit": "ratio",
                        "entity_id": "country:US",
                        "observation_date": "2026-07-01",
                        "provider": "openbb",
                        "source_key": "cpi_yoy_us",
                    }
                ],
                "source": "openbb",
                "retrieved_at": "2026-08-14T09:30:00+00:00",
                "source_issues": [],
            },
            1,
        ),
        ("market_fx_rates", {"base_currency": "HKD", "rates": {"HKD_USD": 0.128}}, 1),
        (
            "market_quote_history",
            {
                "history_summary": {
                    "BTC-USD": {
                        "period": "3mo",
                        "period_return_percent": 12.5,
                        "currency": "USD",
                    }
                }
            },
            1,
        ),
        (
            "scoring_burn_stats",
            {"mean": 100.0, "median": 90.0, "std": 10.0, "currency": "HKD"},
            1,
        ),
        (
            "scoring_anomaly_detection",
            {"anomalies": [{"label": "Jan", "value": 999.0, "zscore": 3.0}]},
            1,
        ),
        (
            "quant_eval_formula",
            {
                "results": [
                    {"ok": True, "formula": "1+1", "label": "t", "computed": 2.0}
                ]
            },
            1,
        ),
        (
            "quant_account_snapshot",
            {
                "account": {
                    "name": "HSBC One",
                    "current_balance": 100.0,
                    "currency_code": "HKD",
                }
            },
            1,
        ),
        ("market_historical_returns", {"data": {"a": [1, 2]}}, 0),
    ],
)
def test_tool_evidence_extractor_smoke(
    tool_name: str,
    sample_payload: dict,
    min_evidence: int,
) -> None:
    import vestry.orchestrator.tools as ot

    cfg = ot.TOOL_EVIDENCE_CONFIGS[tool_name]
    evidence: list = []
    for ext in cfg.extractors:
        evidence.extend(ext(sample_payload))
    assert len(evidence) >= min_evidence, (
        f"{tool_name}: expected >= {min_evidence} evidence, got {len(evidence)}"
    )


def test_direct_extractor_functions_smoke() -> None:
    assert extract_runway_projection_evidence({"base_scenario_months": 6.0})
    assert extract_life_event_evidence({"event_type": "x", "impact_months": 2.0})
    assert extract_bankruptcy_prob_evidence({"bankruptcy_probability": 0.2})
    assert extract_portfolio_risk_evidence({"cvar_95": 0.1})
    assert extract_allocation_evidence(
        {"recommended_allocation": {"SPY": 1.0}, "optimization_method": "x"}
    )
    assert extract_stress_test_evidence({"scenario": "s", "portfolio_return": -0.1})
    assert extract_drawdown_evidence(
        {
            "scenario_id": "2020_covid",
            "scenario_start_date": "2020-02-19",
            "scenario_end_date": "2020-03-23",
            "peak_to_trough_loss_pct": 0.2,
            "calculation_method": "historical_returns",
        }
    )
    assert extract_market_history_evidence(
        {
            "history_summary": {
                "BTC-USD": {"period": "3mo", "period_return_percent": 10.0}
            }
        }
    )
    assert extract_debt_score_evidence({"quality_score": 50.0})
    assert extract_prepay_vs_invest_evidence(
        {"prepay_npv": 1.0, "invest_npv": 2.0, "currency": "HKD"}
    )


def test_drawdown_ratio_boundary_one_is_rendered_as_one_hundred_percent() -> None:
    rows = extract_drawdown_evidence(
        {
            "scenario_id": "total_loss",
            "scenario_start_date": "2020-02-19",
            "scenario_end_date": "2020-03-23",
            "peak_to_trough_loss_pct": 1.0,
            "max_drawdown": 1.0,
            "worst_month_return_pct": -1.0,
            "volatility_annualized": 1.0,
            "calculation_method": "historical_returns",
        }
    )
    values = {row.label: row.numeric_value for row in rows}

    assert values["Peak-to-Trough Loss (total_loss)"] == Decimal("100")
    assert values["Max Drawdown (total_loss)"] == Decimal("100")
    assert values["Worst Month (total_loss)"] == Decimal("-100")
    assert values["Annualized Volatility"] == Decimal("100")
    assert {row.temporal_scope for row in rows} == {
        "2020-02-19/2020-03-23"
    }
    assert extract_macro_evidence(
        {
            "observations": [
                {
                    "metric_id": "inflation_rate",
                    "value_ratio": 0.02,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-07-01",
                    "provider": "openbb",
                    "source_key": "cpi_yoy_us",
                }
            ]
        }
    )
    assert extract_fx_rate_evidence(
        {"base_currency": "HKD", "rates": {"HKD_EUR": 0.11}}
    )
    assert extract_burn_stats_evidence({"mean": 1.0, "currency": "HKD"})
    assert extract_anomaly_evidence(
        {"anomalies": [{"label": "a", "value": 1.0, "zscore": 2.0}]}
    )
    assert extract_formula_evidence(
        {"results": [{"ok": True, "formula": "x", "computed": 1.0}]}
    )


def test_macro_ratio_is_published_as_canonical_percentage_points() -> None:
    rows = extract_macro_evidence(
        {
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
                    "value_ratio": 0.045,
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
    )
    by_label = {row.label: row for row in rows}

    assert by_label["Inflation Rate (CPI)"].numeric_value == Decimal("2.500")
    assert by_label["Inflation Rate (CPI)"].display_value == "2.50%"
    assert by_label["Risk-Free Rate (10Y Treasury)"].numeric_value == Decimal(
        "4.500"
    )
    assert by_label["GDP Growth"].numeric_value == Decimal("2.00")
    assert by_label["GDP Growth"].metadata == {
        "source_unit": "ratio",
        "unit_conversion": "multiply_by_100",
        "provider": "openbb",
        "source_key": "gdp_real_growth_yoy_us",
        "retrieved_at": "2026-08-14T09:30:00+00:00",
        "source_issues": [],
    }
    assert by_label["GDP Growth"].temporal_scope == "2026-04-01"
    assert by_label["GDP Growth"].entity_scope == "country:US"


def test_cashflow_projection_evidence_use_explicit_income_assumption_labels() -> None:
    rows = extract_runway_projection_evidence(
        {
            "base_scenario_months": 6.0,
            "optimistic_scenario_months": 9.0,
            "pessimistic_scenario_months": 4.0,
        }
    )
    labels = {row.label for row in rows}

    assert "Runway (Base)" not in labels
    assert "Runway (Optimistic)" not in labels
    assert "Runway (Pessimistic)" not in labels
    assert "Income-Stable Runway" in labels
    assert "Income-Stable Runway (Optimistic Scenario)" not in labels
    assert "Income-Stable Runway (Pessimistic Scenario)" not in labels


# ---------------------------------------------------------------------------
# Phase 3.1 — market structured extractors gain change/PE/vol + units
# ---------------------------------------------------------------------------


def test_extract_market_evidence_emits_change_pe_vol_with_units() -> None:
    rows = extract_market_evidence(
        {
            "market_data": {
                "TSLA": {
                    "price": 361.83,
                    "currency": "USD",
                    "change_percent": 1.52,
                    "pe_ratio": 72.4,
                    "volatility_30d": 45.1,
                    "source_url": "https://example.com/tsla",
                },
            }
        }
    )
    by_label = {r.label: r for r in rows}

    assert "TSLA Price" in by_label
    assert "TSLA Change %" in by_label
    assert "TSLA P/E" in by_label
    assert "TSLA 30d Vol" in by_label

    # Existing Price row now carries a unit reflecting the currency; currency kept.
    assert by_label["TSLA Price"].unit
    assert by_label["TSLA Price"].currency == "USD"
    assert by_label["TSLA Price"].numeric_value == Decimal("361.83")

    assert by_label["TSLA Change %"].unit == "percent"
    assert by_label["TSLA Change %"].numeric_value == Decimal("1.52")
    assert by_label["TSLA P/E"].unit == "ratio"
    assert by_label["TSLA P/E"].numeric_value == Decimal("72.4")
    assert by_label["TSLA 30d Vol"].unit == "percent"
    assert by_label["TSLA 30d Vol"].numeric_value == Decimal("45.1")

    assert all(r.source == "scout" for r in rows)
    assert all(r.scope == "external_market" for r in rows)


def test_extract_market_evidence_skips_missing_optional_fields() -> None:
    rows = extract_market_evidence(
        {"market_data": {"AAPL": {"price": 200.0, "currency": "USD"}}}
    )
    labels = {r.label for r in rows}
    assert labels == {"AAPL Price"}


def test_extract_macro_evidence_does_not_own_fx_rates() -> None:
    rows = extract_macro_evidence(
        {
            "observations": [
                {
                    "metric_id": "inflation_rate",
                    "value_ratio": 0.025,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-07-01",
                    "provider": "openbb",
                    "source_key": "cpi_yoy_us",
                }
            ],
            "fx_rates": {"HKD_USD": 0.128, "HKD_EUR": 0.118},
        }
    )

    assert [row.label for row in rows] == ["Inflation Rate (CPI)"]


def test_extract_fx_rate_evidence_carries_directional_currency_identity() -> None:
    rows = extract_fx_rate_evidence(
        {"base_currency": "HKD", "rates": {"CNY_HKD": 1.165909}}
    )
    assert rows
    assert rows[0].unit == "currency"
    assert rows[0].currency == "HKD"
    assert rows[0].per_unit == "CNY"
    assert rows[0].display_value == "HKD 1.165909/CNY"


@pytest.mark.asyncio
async def test_directional_fx_evidence_converts_currency_in_formula() -> None:
    from vestry.agents.quant.tools import quant_eval_formula_impl
    from vestry.attribution.contracts import EvidenceDraft
    from vestry.orchestrator.tools.evidence import _attach_evidence

    fx_payload = _attach_evidence(
        "market_fx_rates",
        {"base_currency": "HKD", "rates": {"CNY_HKD": 1.165909}},
    )
    fx_draft = EvidenceDraft.model_validate_json(json.dumps(fx_payload["evidence"][0]))
    assert fx_draft.quantity is not None

    payload = await quant_eval_formula_impl(
        SimpleNamespace(),
        formulas=[
            {
                "label": "CNY cash in HKD",
                "formula": "cny_cash * cny_hkd",
                "unit": "currency",
                "currency": "HKD",
            }
        ],
        extra_context={
            "cny_cash": {
                "value": "3600",
                "evidence_alias": "e_11111111111111111111",
            },
            "cny_hkd": {
                "value": "1.165909",
                "evidence_alias": "e_22222222222222222222",
            },
        },
        _quantity_context={
            "cny_cash": {
                "decimal_value": Decimal("3600"),
                "dimension": "currency",
                "canonical_unit": "CNY",
                "currency": "CNY",
            },
            "cny_hkd": fx_draft.quantity.model_dump(mode="python"),
        },
    )

    assert payload["results"][0]["ok"] is True
    assert payload["results"][0]["computed"] == "4197.272400"


# ---------------------------------------------------------------------------
# Phase 3.2 — scout extractor also emits price_breakdown component rows
# ---------------------------------------------------------------------------


def test_extract_scout_evidence_emits_price_breakdown_rows() -> None:
    rows = extract_scout_evidence(
        {
            "extracted_price": 130000.0,
            "price_currency": "HKD",
            "source_urls": ["https://example.com/trip"],
            "price_breakdown": {"flights": 50000.0, "hotels": 80000.0},
        }
    )
    by_label = {r.label: r for r in rows}

    # Existing extracted_price row still present.
    assert "Extracted Price" in by_label
    # Component rows added, one per price_breakdown entry.
    flight_row = next(r for r in rows if r.locator == "price_breakdown.flights")
    hotel_row = next(r for r in rows if r.locator == "price_breakdown.hotels")
    assert flight_row.numeric_value == Decimal("50000")
    assert hotel_row.numeric_value == Decimal("80000")
    assert flight_row.currency == "HKD"
    assert flight_row.unit == "currency"
    assert flight_row.source == "scout"
    assert flight_row.scope == "external_market"


def test_extract_scout_evidence_without_breakdown_is_unchanged() -> None:
    rows = extract_scout_evidence(
        {
            "extracted_price": 100.0,
            "price_currency": "HKD",
            "source_urls": ["https://example.com"],
        }
    )
    assert len(rows) == 1
    assert rows[0].label == "Extracted Price"


def test_life_event_evidence_use_explicit_income_assumption_labels() -> None:
    rows = extract_life_event_evidence(
        {
            "event_type": "income_shock",
            "runway_before": 8.0,
            "runway_after": 5.0,
            "impact_months": -3.0,
        }
    )
    labels = {row.label for row in rows}

    assert "Runway Impact" not in labels
    assert "Income-Stable Runway Before income_shock" in labels
    assert "Income-Stable Runway After income_shock" in labels
    assert "Income-Stable Runway Impact" in labels
