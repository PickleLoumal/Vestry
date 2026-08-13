from __future__ import annotations

import pytest

from vestry.agents.quant.reports import build_report


def test_build_report_uses_latest_cash_flow_month_for_mom_change() -> None:
    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=[
            {"period": "2026-04", "income": 0.0, "expense": 9139.44, "net": -9139.44},
            {"period": "2026-03", "income": 28102.13, "expense": 55659.53, "net": -27557.4},
            {"period": "2026-02", "income": 45047.63, "expense": 26262.71, "net": 18784.92},
        ],
        burn_stats={"mean": 0.0, "median": 0.0, "std": 0.0, "mad": 0.0, "volatility": "Low"},
        runway={"months": 0.0, "status": "Safe", "recommendation": "", "monthly_burn": 0.0},
        shock_case={
            "baseline_income": 0.0,
            "baseline_expense": 0.0,
            "baseline_net": 0.0,
            "shock_income": 0.0,
            "shock_expense": 0.0,
            "shock_net": 0.0,
            "shock_burn": 0.0,
            "income_drop_pct": 0.2,
            "expense_increase_pct": 0.15,
            "recovery_months": 0,
        },
        anomalies={"monthly_expense_spikes": [], "duplicate_review_groups": []},
        tx_count=3,
        net_worth={
            "total_assets": 69615.23189,
            "total_liabilities": 11269.6736,
            "net_worth": 58345.55829,
            "assets_breakdown": [],
            "reporting_currency": "HKD",
        },
    )

    assert report.metrics.net_worth is not None
    assert report.metrics.net_worth.mom_change == pytest.approx(-13.5429, rel=1e-4)


def test_build_report_preserves_installment_commitments_in_canonical_report() -> None:
    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=[],
        burn_stats={
            "mean": 0.0,
            "median": 0.0,
            "std": 0.0,
            "mad": 0.0,
            "volatility": "Low",
        },
        runway={
            "months": None,
            "state": "unavailable",
            "status": "No Data",
            "recommendation": "",
        },
        shock_case={
            "baseline_income": 0.0,
            "baseline_expense": 0.0,
            "baseline_net": 0.0,
            "shock_income": 0.0,
            "shock_expense": 0.0,
            "shock_net": 0.0,
            "shock_burn": 0.0,
            "income_drop_pct": 0.2,
            "expense_increase_pct": 0.15,
            "recovery_months": 0,
        },
        anomalies={"monthly_expense_spikes": [], "duplicate_review_groups": []},
        tx_count=0,
        net_worth={
            "total_assets": 120_000.0,
            "total_liabilities": 25_000.0,
            "net_worth": 95_000.0,
            "assets_breakdown": [],
            "reporting_currency": "HKD",
            "financial_structure": {
                "operational_net_worth": 103_000.0,
                "liquidity_coverage": {
                    "state": "unavailable",
                    "months": None,
                    "liquid_assets": 40_000.0,
                    "average_monthly_expense": None,
                    "reason": "missing_expense_baseline",
                },
                "debt_quality_score": 0.0,
                "mortgage_debt": 0.0,
                "other_debt": 25_000.0,
                "installment_commitments": 8_000.0,
                "liquid_assets": 40_000.0,
                "diagnosis_tags": [],
            },
        },
    )

    assert report.metrics.net_worth is not None
    assert report.metrics.net_worth.financial_structure is not None
    assert (
        report.metrics.net_worth.financial_structure.installment_commitments
        == 8_000
    )
    assert report.model_dump(mode="json")["metrics"]["net_worth"][
        "financial_structure"
    ]["installment_commitments"] == 8_000
