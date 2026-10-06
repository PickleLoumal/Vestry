from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.agents.quant.reports import build_report
from vestry.domain.financial_metrics import RunwayMetric, RunwayState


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
        },
        runway=RunwayMetric.unavailable(),
        tx_count=0,
        reporting_currency="HKD",
        net_worth={
            "total_assets": 120_000.0,
            "total_liabilities": 25_000.0,
            "net_worth": 95_000.0,
            "assets_breakdown": [],
            "reporting_currency": "HKD",
            "financial_structure": {
                "liquidity_coverage": {
                    "state": "unavailable",
                    "months": None,
                    "liquid_assets": 40_000.0,
                    "average_monthly_expense": None,
                    "reason": "missing_expense_baseline",
                },
                "mortgage_debt": 0.0,
                "other_debt": 25_000.0,
                "installment_commitments": 8_000.0,
                "liquid_assets": 40_000.0,
            },
        },
    )

    assert report.metrics.net_worth is not None
    assert report.metrics.net_worth.financial_structure is not None
    assert report.metrics.net_worth.financial_structure.installment_commitments == 8_000
    assert (
        report.model_dump(mode="json")["metrics"]["net_worth"]["financial_structure"][
            "installment_commitments"
        ]
        == 8_000
    )


def test_build_report_quantizes_reporting_currency_money() -> None:
    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=[
            {
                "period": "2026-07",
                "income": 10.1234,
                "expense": 2.3455,
                "net": 7.7779,
                "is_partial": False,
                "transaction_count": 2,
            }
        ],
        burn_stats={
            "mean": 1.2345,
            "median": 2.3455,
            "std": 3.4565,
            "mad": 4.5675,
        },
        runway=RunwayMetric(
            months=10,
            state=RunwayState.FINITE,
            monthly_net_burn=2.3455,
        ),
        tx_count=2,
        reporting_currency="KWD",
        net_worth={
            "total_assets": 100.0005,
            "total_liabilities": 20.0005,
            "net_worth": 80.0,
            "assets_breakdown": [
                {
                    "name": "Cash",
                    "value": 100.0005,
                    "allocation": 1.0,
                    "account_id": "foreign-cash",
                    "account_type": "asset",
                    "liquidity_class": "cash",
                    "debt_class": None,
                    "account_currency": "JPY",
                }
            ],
            "reporting_currency": "KWD",
            "financial_structure": {
                "liquidity_coverage": {
                    "state": "available",
                    "months": 5.0,
                    "liquid_assets": 100.0005,
                    "average_monthly_expense": 20.0005,
                    "reason": None,
                },
                "mortgage_debt": 0.0,
                "other_debt": 20.0005,
                "installment_commitments": 1.0005,
                "liquid_assets": 100.0005,
            },
        },
        expense_overview_1m={
            "days": [
                {
                    "date": "2026-07-01",
                    "expense": 0.5555,
                    "prior_period_expense": 0.0,
                    "by_category": [],
                    "prior_by_category": [],
                }
            ],
            "daily_average_expense": 0.5555,
            "current_window_total_expense": 0.5555,
            "prior_window_total_expense": 0.0,
        },
    )

    assert report.metrics.cash_flow[0].income == 10.123
    assert report.metrics.cash_flow[0].expense == 2.346
    assert report.metrics.avg_monthly_income == Decimal("10.1234")
    assert report.metrics.avg_monthly_expense == Decimal("2.3455")
    assert report.metrics.avg_monthly_net_flow == Decimal("7.7779")
    assert report.metrics.burn_rate.mean == 1.2345
    assert report.metrics.net_worth is not None
    assert report.metrics.net_worth.total_assets == 100.001
    asset = report.metrics.net_worth.assets_breakdown[0]
    assert asset.account_type == "asset"
    assert asset.account_currency == "JPY"
    assert asset.liquidity_class == "cash"
    assert report.metrics.net_worth.financial_structure is not None
    assert report.metrics.net_worth.financial_structure.other_debt == 20.001
    # A monthly rate is not a posted monetary amount: rounding it before
    # multiplying by a duration changes the resulting reserve requirement.
    coverage = report.metrics.net_worth.financial_structure.liquidity_coverage
    assert Decimal(str(coverage.average_monthly_expense)) * 6 == Decimal("120.003")
    assert (
        report.model_dump(mode="json")["metrics"]["survival_runway"]["monthly_net_burn"]
        == "2.3455"
    )
    assert report.metrics.expense_chart_averages is not None
    assert report.metrics.expense_chart_averages.one_month_daily == 0.556
    assert report.metrics.expense_overview_1m is not None
    assert report.metrics.expense_overview_1m.days[0].expense == 0.556


def test_quant_report_rejects_non_finite_nested_values() -> None:
    with pytest.raises(ValueError, match="finite"):
        build_report(
            expenses=[],
            incomes=[],
            cash_flow=[],
            burn_stats={
                "mean": float("nan"),
                "median": 0.0,
                "std": 0.0,
                "mad": 0.0,
            },
            runway=RunwayMetric.unavailable(),
            tx_count=0,
            reporting_currency="HKD",
        )


@pytest.mark.parametrize("amount", [None, 0.0, 123.456])
def test_report_preserves_unknown_classification_without_inventing_zero(amount):
    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=[],
        burn_stats={"mean": 0, "median": 0, "std": 0, "mad": 0},
        runway=RunwayMetric.unavailable(),
        tx_count=0,
        reporting_currency="HKD",
        net_worth={
            "total_assets": 1000,
            "total_liabilities": 200,
            "net_worth": 800,
            "assets_breakdown": [],
            "reporting_currency": "HKD",
            "financial_structure": {
                "liquidity_coverage": {
                    "state": "unavailable",
                    "months": None,
                    "liquid_assets": amount,
                    "average_monthly_expense": None,
                    "reason": "unclassified_accounts",
                },
                "mortgage_debt": amount,
                "other_debt": amount,
                "installment_commitments": 0,
                "liquid_assets": amount,
            },
        },
    )
    structure = report.model_dump(mode="json")["metrics"]["net_worth"][
        "financial_structure"
    ]
    expected = None if amount is None else round(amount, 2)
    for key in ("liquid_assets", "mortgage_debt", "other_debt"):
        assert structure[key] == expected
    assert structure["liquidity_coverage"]["liquid_assets"] == expected
