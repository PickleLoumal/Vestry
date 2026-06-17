"""Tests for FactCollector and per-family fact extractors (tool-output paths, not markdown)."""

from __future__ import annotations

import importlib
import importlib.util
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest
import vestry

_root = Path(vestry.__file__).resolve().parent
_presentation = _root / "presentation"
_schemas = _presentation / "schemas"
_application = _root / "application"
_application_services = _application / "services"
if "vestry.presentation" not in sys.modules:
    _vp = types.ModuleType("vestry.presentation")
    _vp.__path__ = [str(_presentation)]
    sys.modules["vestry.presentation"] = _vp
if "vestry.presentation.schemas" not in sys.modules:
    _vs = types.ModuleType("vestry.presentation.schemas")
    _vs.__path__ = [str(_schemas)]
    sys.modules["vestry.presentation.schemas"] = _vs
if "vestry.application" not in sys.modules:
    _va = types.ModuleType("vestry.application")
    _va.__path__ = [str(_application)]
    sys.modules["vestry.application"] = _va
if "vestry.application.services" not in sys.modules:
    _vas = types.ModuleType("vestry.application.services")
    _vas.__path__ = [str(_application_services)]
    sys.modules["vestry.application.services"] = _vas


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# File-based loads avoid `vestry.agents.quant` and `vestry.application` package inits.
_fact_collector_mod = _load_module(
    "_test_vestry_application_services_facts",
    _root / "application" / "services" / "facts.py",
)
FactCollector = _fact_collector_mod.FactCollector

_quant_facts_mod = _load_module(
    "_test_vestry_agents_quant_facts",
    _root / "agents" / "quant" / "facts.py",
)
extract_quant_facts = _quant_facts_mod.extract_quant_facts

_ledger_facts_mod = _load_module(
    "_test_vestry_agents_ledger_facts",
    _root / "agents" / "ledger" / "facts.py",
)
extract_recent_spending_read_facts = _ledger_facts_mod.extract_recent_spending_read_facts


def test_fact_collector_assigns_opaque_ids_and_display_order() -> None:
    collector = FactCollector()
    collector.add(
        source="quant",
        kind="metric",
        label="Net Worth",
        display_value="HKD 1.00",
        fact_scope="user_financial",
        field_path="metrics.net_worth.net_worth",
    )
    collector.add(
        source="calc",
        kind="ratio",
        label="Runway",
        display_value="6.0个月",
        fact_scope="derived",
        field_path="metrics.survival_runway.months",
    )
    facts = collector.get_facts()
    assert len(facts) == 2
    assert facts[0].id == "fact_0001"
    assert facts[1].id == "fact_0002"
    assert facts[0].display_order == 1
    assert facts[1].display_order == 2
    assert facts[0].query_timestamp
    assert facts[1].query_timestamp
    # ISO-like timestamps assigned on add
    datetime.fromisoformat(facts[0].query_timestamp.replace("Z", "+00:00"))


def test_extract_quant_facts_emits_net_burn_runway_without_balance_duplication() -> None:
    payload = {
        "metrics": {
            "net_worth": {
                "total_assets": 5_000_000.0,
                "total_liabilities": 1_000_000.0,
                "net_worth": 4_000_000.0,
                "base_currency": "HKD",
                "assets_breakdown": [],
            },
            "survival_runway": {
                "months": 6.2,
                "status": "Warning",
                "recommendation": "Reduce burn",
            },
        },
    }
    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}
    assert "Net-Burn Runway (3-mo)" in labels
    assert "Net Worth" not in labels
    rw = next(r for r in rows if r["label"] == "Net-Burn Runway (3-mo)")
    assert rw["source"] == "calc"
    assert rw["numeric_value"] == 6.2
    assert rw["unit"] == "months"
    assert rw["display_value"] == "6.2个月"
    assert rw["calculation_method"] == "Liquid assets / avg monthly net burn (3-mo cash flow)"


def test_recent_spending_summary_fact_preserves_period_and_match_metadata() -> None:
    rows = extract_recent_spending_read_facts(
        {
            "items": [],
            "currency_totals": [{"currency": "HKD", "amount": 248.0, "count": 7}],
            "period": {
                "mode": "this_week",
                "start_date": "2026-06-08",
                "end_date": "2026-06-10",
                "timezone": "Asia/Hong_Kong",
            },
            "match": {
                "query": "coffee",
                "strategy": "bookkeeping_defaults_text_similarity",
                "matched_count": 7,
                "matched_terms": ["coffee"],
                "candidate_source": "ledger_recent_spending_rows",
            },
        }
    )

    total = next(row for row in rows if row["group"] == "recent_spending_summary")
    assert total["label"] == "Recent spending total (HKD)"
    assert total["field_path"] == "currency_totals.0.amount"
    assert total["metadata"] == {
        "metric_type": "recent_spending_total",
        "currency": "HKD",
        "transaction_count": 7,
        "period_mode": "this_week",
        "period_start_date": "2026-06-08",
        "period_end_date": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "match_query": "coffee",
        "matched_count": 7,
    }


def test_extract_quant_facts_does_not_own_market_payloads() -> None:
    payload = {
        "metrics": {},
        "market_data": {
            "AAPL": {
                "price": 182.5,
                "currency": "USD",
                "source_url": "https://finance.yahoo.com/quote/AAPL",
            },
        },
    }
    rows = extract_quant_facts(payload)
    assert not any(r.get("label") == "AAPL Price" for r in rows)


def test_extract_quant_facts_ignores_string_market_price() -> None:
    payload = {
        "market_data": {"BTC": {"price": "98000", "currency": "USD"}},
    }
    rows = extract_quant_facts(payload)
    assert not any("BTC" in r["label"] for r in rows)


def test_extract_quant_facts_emits_cashflow_aggregates_and_category_expenses() -> None:
    payload = {
        "metrics": {
            "net_worth": {
                "total_assets": 86_385.0,
                "total_liabilities": 5_214.0,
                "net_worth": 81_171.0,
                "base_currency": "HKD",
                "assets_breakdown": [],
                "financial_structure": {
                    "operational_net_worth": 80_000.0,
                    "liquidity_coverage_months": 2.7,
                    "debt_quality_score": 0.0,
                    "mortgage_debt": 0.0,
                    "other_debt": 5_214.0,
                    "liquid_assets": 20_000.0,
                    "diagnosis_tags": [],
                },
            },
            "avg_monthly_income": 32_156.0,
            "avg_monthly_expense": 31_786.0,
            "avg_monthly_net_flow": 370.0,
            "savings_rate": 1.1,
            "top_expenses": [
                ("购物", "19,594.82 HKD"),
                ("旅行", "18,122.81 HKD"),
                ("住房", "15,600.00 HKD"),
            ],
            "income_summary": [
                ("工资", "83,850.00 HKD"),
                ("红包", "11,341.99 HKD"),
            ],
        },
    }
    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}
    assert "Avg Monthly Income" in labels
    assert "Savings Rate (3-mo)" in labels
    assert "Expense: 购物" in labels
    assert "Expense: 旅行" in labels
    assert "Income: 工资" in labels
    assert "Zero-Income Emergency Coverage (3-mo)" in labels
    assert "Debt Quality Score" not in labels
    shop = next(r for r in rows if r["label"] == "Expense: 购物")
    assert shop["numeric_value"] == pytest.approx(19594.82)
    assert shop["group"] == "expense_category"
    inc = next(r for r in rows if r["label"] == "Avg Monthly Income")
    assert inc["display_value"].endswith("/月")
    liq = next(r for r in rows if r["label"] == "Zero-Income Emergency Coverage (3-mo)")
    assert "个月" in liq["display_value"]
    savings = next(r for r in rows if r["label"] == "Savings Rate (3-mo)")
    assert "3-mo ledger cash flow" in savings["calculation_method"]


def test_extract_quant_facts_does_not_extract_current_market_price() -> None:
    payload = {
        "market_data": {
            "MSFT": {"current_price": 310.25, "currency": "USD"},
        },
    }
    rows = extract_quant_facts(payload)
    assert not any(r.get("label") == "MSFT Price" for r in rows)


def test_extract_quant_facts_uses_income_breakdown_and_skips_zero_light_report_metrics() -> None:
    payload = {
        "report": {
            "metrics": {
                "survival_runway": {"months": 0.0, "status": "N/A - Limited Query", "recommendation": ""},
                "burn_rate": {"mean": 0.0, "median": 0.0, "volatility": "stable"},
                "avg_monthly_income": 0.0,
                "avg_monthly_expense": 0.0,
                "avg_monthly_net_flow": 0.0,
            },
            "meta": {"query_type": "income_breakdown"},
        },
        "income_breakdown": {
            "period": "2026-02",
            "currency": "HKD",
            "total_income": 45_047.63,
            "sources": [
                {"name": "工资", "amount": 32_950.0},
                {"name": "红包", "amount": 11_300.0},
            ],
        },
    }

    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert "Total Income" in labels
    assert "Income: 工资" in labels
    assert "Income Share: 工资" in labels
    assert not any(l.startswith("Runway") for l in labels)
    assert "Burn Rate" not in labels
    assert "Avg Monthly Income" not in labels

    total = next(r for r in rows if r["label"] == "Total Income")
    assert total["numeric_value"] == pytest.approx(45_047.63)
    assert total["field_path"] == "income_breakdown.total_income"

    share = next(r for r in rows if r["label"] == "Income Share: 工资")
    assert share["display_value"] == "73.1%"


def test_extract_quant_facts_uses_expense_breakdown_and_skips_zero_light_report_metrics() -> None:
    payload = {
        "report": {
            "metrics": {
                "survival_runway": {"months": 0.0, "status": "N/A - Limited Query", "recommendation": ""},
                "burn_rate": {"mean": 0.0, "median": 0.0, "volatility": "stable"},
                "avg_monthly_income": 0.0,
                "avg_monthly_expense": 0.0,
                "avg_monthly_net_flow": 0.0,
            },
            "meta": {"query_type": "expense_breakdown"},
        },
        "expense_breakdown": {
            "period": "2026-02",
            "start_date": "2026-02-01",
            "end_date": "2026-02-28",
            "currency": "HKD",
            "total_expense": 26_262.71,
            "categories": [
                {"name": "住房", "amount": 5_200.0},
                {"name": "购物 / 学习", "amount": 4_562.07},
            ],
        },
    }

    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert "Total Expense" in labels
    assert "Expense: 住房" in labels
    assert "Expense Share: 住房" in labels
    assert not any(l.startswith("Runway") for l in labels)
    assert "Burn Rate" not in labels
    assert "Avg Monthly Expense" not in labels

    total = next(r for r in rows if r["label"] == "Total Expense")
    assert total["numeric_value"] == pytest.approx(26_262.71)
    assert total["field_path"] == "expense_breakdown.total_expense"
    assert total["metadata"] == {
        "metric_type": "expense_total",
        "period": "2026-02",
        "period_start_date": "2026-02-01",
        "period_end_date": "2026-02-28",
    }
    housing = next(r for r in rows if r["label"] == "Expense: 住房")
    assert housing["metadata"] == {
        "metric_type": "expense_category",
        "period": "2026-02",
        "period_start_date": "2026-02-01",
        "period_end_date": "2026-02-28",
        "category": "住房",
    }


def test_extract_quant_facts_emits_expense_trend_rows_with_filter_context() -> None:
    payload = {
        "report": {
            "metrics": {},
            "meta": {"query_type": "expense_breakdown"},
        },
        "expense_breakdown": {
            "period": "last_3_months",
            "currency": "HKD",
            "total_expense": 1329.9,
            "categories": [],
            "trend": [
                {"period": "2026-03", "amount": 438.9, "percentage": 33.0},
                {"period": "2026-04", "amount": 891.0, "percentage": 67.0},
            ],
            "filters": {
                "categories": ["社交"],
                "group_by": "month",
                "sort_by": "amount",
            },
        },
    }

    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert "Monthly Expense: 2026-03 (社交)" in labels
    assert "Monthly Expense: 2026-04 (社交)" in labels

    march = next(r for r in rows if r["label"] == "Monthly Expense: 2026-03 (社交)")
    assert march["numeric_value"] == pytest.approx(438.9)
    assert march["display_value"] == "438.90 HKD"
    assert march["field_path"] == "expense_breakdown.trend.0.amount"
    assert march["raw_fields"] == ["社交", "2026-03"]
    assert march["group"] == "expense_trend"
    assert march["metadata"] == {
        "metric_type": "monthly_expense",
        "period": "2026-03",
        "category": "社交",
        "categories": "社交",
        "group_by": "month",
    }

    total = next(r for r in rows if r["label"] == "Total Expense")
    assert total["calculation_method"] == "period=last_3_months; categories=社交; group_by=month"


def test_extract_quant_facts_emits_budget_diagnostic_category_rows() -> None:
    payload = {
        "report": {"metrics": {}, "meta": {"query_type": "budget_diagnostics"}},
        "budget_diagnostics": {
            "period": "last_3_complete_months",
            "currency": "HKD",
            "cash_flow_summary": {
                "average_income": 25_000.0,
                "average_expense": 22_000.0,
                "average_net": 3_000.0,
                "savings_rate": 0.12,
                "liquidity_coverage_months": 6.5,
            },
            "categories": [
                {
                    "category": "社交",
                    "category_type": "variable_observed",
                    "classification_basis": "varies_across_complete_months",
                    "requires_user_confirmation": False,
                    "average": 443.3,
                    "active_months": 2,
                    "zero_months": 1,
                    "monthly_amounts": {
                        "2026-02": 0.0,
                        "2026-03": 891.0,
                        "2026-04": 438.9,
                    },
                }
            ],
        },
    }

    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert "Budget Avg: 社交" in labels
    assert "Budget Monthly: 社交 2026-03" in labels
    avg = next(r for r in rows if r["label"] == "Budget Avg: 社交")
    assert avg["numeric_value"] == pytest.approx(443.3)
    assert avg["field_path"] == "budget_diagnostics.categories.0.average"
    assert avg["calculation_method"] == (
        "period=last_3_complete_months; category_type=variable_observed; "
        "active_months=2; zero_months=1"
    )


def test_extract_quant_facts_skips_placeholder_runway_for_cashflow_light_report() -> None:
    payload = {
        "report": {
            "metrics": {
                "survival_runway": {
                    "months": 0.0,
                    "status": "N/A - Limited Query",
                    "recommendation": "",
                },
                "burn_rate": {"mean": 12_223.73, "median": 12_223.73, "volatility": "Low"},
                "avg_monthly_income": 36_568.38,
                "avg_monthly_expense": 39_399.65,
                "avg_monthly_net_flow": -2_831.27,
                "cash_flow": [
                    {"period": "2026-02", "income": 38_000.0, "expense": 44_000.0, "net": -6_000.0},
                    {"period": "2026-03", "income": 35_136.76, "expense": 34_799.29, "net": 337.47},
                ],
            },
            "meta": {"query_type": "cashflow", "months": 2},
        },
        "cash_flow": [
            {"period": "2026-02", "income": 38_000.0, "expense": 44_000.0, "net": -6_000.0},
            {"period": "2026-03", "income": 35_136.76, "expense": 34_799.29, "net": 337.47},
        ],
    }

    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert not any(l.startswith("Runway") for l in labels)
    assert "Burn Rate" in labels
    assert "Avg Monthly Income" in labels
    assert "Avg Monthly Expense" in labels


def test_extract_quant_facts_skips_placeholder_runway_for_balance_light_report() -> None:
    payload = {
        "report": {
            "metrics": {
                "net_worth": {
                    "total_assets": 120_000.0,
                    "total_liabilities": 10_000.0,
                    "net_worth": 110_000.0,
                    "base_currency": "HKD",
                    "assets_breakdown": [],
                },
                "survival_runway": {
                    "months": 0.0,
                    "status": "N/A - Limited Query",
                    "recommendation": "",
                },
                "burn_rate": {"mean": 0.0, "median": 0.0, "volatility": "Unknown"},
                "avg_monthly_income": 0.0,
                "avg_monthly_expense": 0.0,
                "avg_monthly_net_flow": 0.0,
            },
            "meta": {"query_type": "balance"},
        },
        "balance": {
            "total_assets": 120_000.0,
            "total_liabilities": 10_000.0,
            "net_worth": 110_000.0,
            "liquid_assets": 82_031.77,
            "currency": "HKD",
        },
    }

    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert "Net Worth" not in labels
    assert not any(l.startswith("Runway") for l in labels)
    assert "Burn Rate" not in labels


def test_extract_quant_facts_labels_deep_scan_net_burn_runway_with_window() -> None:
    payload_6 = {
        "report": {
            "metrics": {
                "net_worth": {
                    "base_currency": "HKD",
                    "financial_structure": {
                        "liquidity_coverage_months": 3.9,
                    },
                },
                "survival_runway": {
                    "months": 6.710865165078566,
                    "status": "Warning",
                    "recommendation": "Reduce burn",
                },
            },
            "meta": {"query_type": "deep_scan", "cash_flow_months": 6},
        },
    }

    rows = extract_quant_facts(payload_6)
    labels = {r["label"] for r in rows}

    assert "Net-Burn Runway (6-mo)" in labels
    assert "Zero-Income Emergency Coverage (6-mo)" in labels
    emergency = next(
        r for r in rows if r["label"] == "Zero-Income Emergency Coverage (6-mo)"
    )
    assert emergency["numeric_value"] == pytest.approx(3.9)
    assert emergency["calculation_method"] == (
        "Liquid assets / avg monthly expenses; assumes income stops."
    )
    runway = next(r for r in rows if r["label"] == "Net-Burn Runway (6-mo)")
    assert runway["numeric_value"] == pytest.approx(6.710865165078566)
    assert runway["display_value"] == "6.7个月"
    assert runway["calculation_method"] == "Liquid assets / avg monthly net burn (6-mo cash flow)"

    payload_3 = {
        "report": {
            "metrics": {
                "survival_runway": {
                    "months": 10.1,
                    "status": "Warning",
                    "recommendation": "Reduce burn",
                },
            },
            "meta": {"query_type": "deep_scan", "cash_flow_months": 3},
        },
    }

    rows_3 = extract_quant_facts(payload_3)
    labels_3 = {r["label"] for r in rows_3}
    assert "Net-Burn Runway (3-mo)" in labels_3


def test_extract_quant_facts_labels_spending_simulation_as_emergency_coverage() -> None:
    payload = {
        "simulation": {
            "expense_reporting_amount": 18_900.0,
            "reporting_currency": "HKD",
            "liquid_assets_pre": 100_882.0,
            "runway_pre_months": 3.9,
            "runway_post_months": 3.2,
            "emergency_coverage_pre_months": 3.9,
            "emergency_coverage_post_months": 3.2,
            "net_burn_runway_pre_months": 25.6,
            "net_burn_runway_post_months": 20.8,
            "recovery_months_to_restore_spend": 4.8,
        },
    }

    rows = extract_quant_facts(payload)
    labels = {r["label"] for r in rows}

    assert "Runway" not in labels
    assert "Emergency Coverage (Pre-Spend)" in labels
    assert "Emergency Coverage (Post-Spend @ HKD 18,900)" in labels
    assert "Net-Burn Runway (Pre-Spend)" in labels
    assert "Net-Burn Runway (Post-Spend @ HKD 18,900)" in labels
    assert "Recovery Months To Restore Spend" in labels
    post = next(r for r in rows if r["label"] == "Emergency Coverage (Post-Spend @ HKD 18,900)")
    assert post["field_path"] == "simulation.emergency_coverage_post_months"
    assert post["calculation_method"] == (
        "Liquid assets after candidate spend / avg monthly expenses; assumes no income."
    )
    stable = next(r for r in rows if r["label"] == "Net-Burn Runway (Post-Spend @ HKD 18,900)")
    assert stable["field_path"] == "simulation.net_burn_runway_post_months"
    assert stable["calculation_method"] == (
        "Liquid assets after candidate spend / avg monthly net burn; assumes income continues."
    )
    recovery = next(r for r in rows if r["label"] == "Recovery Months To Restore Spend")
    assert recovery["numeric_value"] == pytest.approx(4.8)


def test_extract_quant_facts_displays_stable_income_runway_months_when_not_depleting() -> None:
    payload = {
        "simulation": {
            "expense_reporting_amount": 10_500.0,
            "reporting_currency": "HKD",
            "net_burn_runway_pre_months": 9999.0,
            "net_burn_runway_post_months": 9999.0,
        },
    }

    rows = extract_quant_facts(payload)

    pre = next(r for r in rows if r["label"] == "Net-Burn Runway (Pre-Spend)")
    post = next(
        r
        for r in rows
        if r["label"] == "Net-Burn Runway (Post-Spend @ HKD 10,500)"
    )
    assert pre["numeric_value"] == pytest.approx(9999.0)
    assert pre["display_value"] == "∞ (收入稳定)"
    assert post["numeric_value"] == pytest.approx(9999.0)
    assert post["display_value"] == "∞ (收入稳定)"


def test_fact_collector_dedupes_identical_liquid_assets() -> None:
    collector = FactCollector()
    first = collector.add(
        source="quant",
        kind="metric",
        label="Liquid Assets",
        display_value="HKD 163,850",
        fact_scope="user_financial",
        numeric_value=163850.0,
        unit="currency",
        currency="HKD",
    )
    second = collector.add(
        source="quant",
        kind="metric",
        label="Liquid Assets",
        display_value="HKD 163,850",
        fact_scope="user_financial",
        numeric_value=163850.0,
        unit="currency",
        currency="HKD",
    )
    facts = collector.get_facts()
    assert len(facts) == 1
    assert first.id == second.id


def test_fact_collector_keeps_distinct_values_separate() -> None:
    collector = FactCollector()
    pre = collector.add(
        source="quant",
        kind="metric",
        label="Liquid Assets",
        display_value="HKD 163,850",
        fact_scope="user_financial",
        numeric_value=163850.0,
        unit="currency",
        currency="HKD",
    )
    post = collector.add(
        source="quant",
        kind="metric",
        label="Liquid Assets",
        display_value="HKD 120,000",
        fact_scope="user_financial",
        numeric_value=120000.0,
        unit="currency",
        currency="HKD",
    )
    facts = collector.get_facts()
    assert len(facts) == 2
    assert pre.id != post.id


def test_fact_collector_dedupes_none_numeric_by_display_value() -> None:
    collector = FactCollector()
    first = collector.add(
        source="scout",
        kind="metric",
        label="Market Note",
        display_value="Stable outlook",
        fact_scope="external_market",
    )
    second = collector.add(
        source="scout",
        kind="metric",
        label="Market Note",
        display_value="Stable outlook",
        fact_scope="external_market",
    )
    third = collector.add(
        source="scout",
        kind="metric",
        label="Market Note",
        display_value="Bearish outlook",
        fact_scope="external_market",
    )
    facts = collector.get_facts()
    assert len(facts) == 2
    assert first.id == second.id
    assert third.id != first.id


def test_data_references_from_facts_preserves_order_label_source_value() -> None:
    """Legacy DataReference rows must be derived from FactRow (single extraction path)."""
    ref_mod = importlib.import_module("vestry.application.services.references")
    data_references_from_facts = ref_mod.data_references_from_facts

    collector = FactCollector()
    payload = {
        "metrics": {
            "net_worth": {
                "total_assets": 5_000_000.0,
                "total_liabilities": 1_000_000.0,
                "net_worth": 4_000_000.0,
                "base_currency": "HKD",
                "assets_breakdown": [],
            },
            "survival_runway": {
                "months": 6.2,
                "status": "Warning",
                "recommendation": "",
            },
        },
        "market_data": {
            "AAPL": {"price": 100.0, "currency": "USD"},
        },
    }
    for kw in extract_quant_facts(payload):
        collector.add(**kw)
    facts = collector.get_facts()
    refs = data_references_from_facts(facts)

    assert len(refs) == len(facts)
    for i, (ref, fact) in enumerate(zip(refs, facts, strict=True), start=1):
        assert ref.id == i
        assert ref.label == fact.label
        assert ref.source == fact.source
        assert ref.value == fact.display_value
        assert ref.api_endpoint == fact.api_endpoint
        assert ref.query_timestamp == fact.query_timestamp
        assert ref.calculation_method == fact.calculation_method
        assert ref.raw_fields == fact.raw_fields
        assert ref.url == fact.url
        assert ref.confidence == fact.confidence


def test_format_fact_rows_for_revise_guards_literal_currency_suffix() -> None:
    """A row carrying unit="currency" without a currency code must not render
    a literal " currency" suffix; an explicit currency code still wins."""
    from vestry.orchestrator.langgraph.nodes import _format_fact_rows_for_revise

    no_code = types.SimpleNamespace(
        id="f1",
        label="Opportunity Cost",
        display_value="HKD 12,345",
        unit="currency",
        currency=None,
    )
    with_code = types.SimpleNamespace(
        id="f2",
        label="Net Worth",
        display_value="HKD 1,000,000",
        unit="currency",
        currency="HKD",
    )

    rendered = _format_fact_rows_for_revise([no_code, with_code])

    assert "[ref:f1] Opportunity Cost: HKD 12,345" in rendered
    assert " currency" not in rendered
    assert "[ref:f2] Net Worth: HKD 1,000,000 HKD" in rendered
