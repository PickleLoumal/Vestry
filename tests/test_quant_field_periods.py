"""Producer date bounds survive the report and its field evidence."""

from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.agents.quant.models import ExpenseOverviewOneMonth, IncomeOverviewOneMonth
from vestry.agents.quant.reports import build_report
from vestry.domain.financial_metrics import MonthlyCashFlow, RunwayMetric
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["expense", "income"])
@pytest.mark.parametrize(
    "anchor,start,current,prior",
    [
        (
            date(2024, 3, 31),
            None,
            ("2024-03-01", "2024-03-31"),
            ("2024-02-01", "2024-02-29"),
        ),
        (
            date(2026, 1, 17),
            None,
            ("2026-01-01", "2026-01-31"),
            ("2025-12-01", "2025-12-31"),
        ),
        (
            date(2026, 3, 17),
            date(2026, 2, 20),
            ("2026-02-20", "2026-03-17"),
            ("2026-02-01", "2026-02-28"),
        ),
    ],
)
async def test_daily_and_mtd_ranges_are_the_producer_query_bounds(
    monkeypatch, flow, anchor, start, current, prior
):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    @asynccontextmanager
    async def session():
        yield object()

    monkeypatch.setattr("vestry.ledger.repositories.analytics.session_scope", session)
    monkeypatch.setattr(repo, "_analytics_ledger_id", AsyncMock(return_value="ledger"))
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    read = AsyncMock(return_value=[])
    monkeypatch.setattr(repo, "load_posted_flow_rows", read)
    result = await getattr(repo, f"get_{flow}_daily_windows_1m")(
        anchor_date=anchor, range_start=start
    )
    assert tuple(result["current_period"].values()) == current
    assert tuple(result["prior_period"].values()) == prior
    assert result["days"][0]["date"] == current[0]
    assert result["days"][-1]["date"] == current[1]
    assert read.await_args.kwargs["end_bound"].isoformat() == current[1]
    report_model = (
        ExpenseOverviewOneMonth if flow == "expense" else IncomeOverviewOneMonth
    )
    assert (
        report_model.model_validate(result).model_dump(mode="json")["current_period"]
        == result["current_period"]
    )

    mtd = await getattr(repo, f"get_{flow}_mtd_vs_prior_mtd")(as_of=anchor)
    assert mtd["current_period"]["end_date"] == anchor.isoformat()
    assert (
        mtd["prior_period"]["end_date"]
        == repo._calendar_aligned_prior_month_day(anchor).isoformat()
    )
    assert read.await_args.kwargs["end_bound"] == anchor


def test_field_evidence_uses_its_own_period_not_the_health_query_window():
    current = {"start_date": "2026-10-01", "end_date": "2026-10-31"}
    prior = {"start_date": "2026-09-01", "end_date": "2026-09-30"}
    report = build_report(
        expenses=[],
        incomes=[],
        cash_flow=MonthlyCashFlow.from_rows(
            [
                {
                    "period": f"2026-{month:02}",
                    "income": 100,
                    "expense": 50,
                    "net": 50,
                    "transaction_count": 2,
                    "is_partial": month == 10,
                }
                for month in range(1, 11)
            ]
        ),
        burn_stats={"mean": 0, "median": 0, "std": 0, "mad": 0},
        runway=RunwayMetric.unavailable(),
        tx_count=20,
        reporting_currency="HKD",
        expense_overview_1m={
            "current_period": current,
            "prior_period": prior,
            "days": [
                {
                    "date": "2026-10-01",
                    "expense": 31,
                    "prior_period_expense": 0,
                    "by_category": [],
                    "prior_by_category": [],
                }
            ],
            "daily_average_expense": 1,
            "current_window_total_expense": 31,
            "prior_window_total_expense": 60,
        },
        expense_mtd_month={
            "current_period": {**current, "end_date": "2026-10-17"},
            "prior_period": {**prior, "end_date": "2026-09-17"},
            "current_mtd_expense": 31,
            "prior_mtd_expense": 40,
        },
        analysis_scope={
            "ledger_id": "ledger",
            "reporting_currency": "HKD",
            "window": {"start_date": "2026-01-01", "end_date": "2026-10-17"},
        },
    )
    rows = extract_quant_evidence(
        {"report": report.model_dump(mode="json"), "reporting_currency": "HKD"}
    )
    values = {row.locator.removeprefix("report.metrics."): row for row in rows}
    expected = {
        "expense_overview_1m.daily_average_expense": "2026-10-01/2026-10-31",
        "expense_overview_1m.current_window_total_expense": "2026-10-01/2026-10-31",
        "expense_overview_1m.prior_window_total_expense": "2026-09-01/2026-09-30",
        "expense_mtd_month.current_mtd_expense": "2026-10-01/2026-10-17",
        "expense_mtd_month.prior_mtd_expense": "2026-09-01/2026-09-17",
        "expense_chart_averages.one_month_daily": "2026-10-01/2026-10-31",
        "expense_chart_averages.three_month": "2026-08/2026-10",
        "expense_chart_averages.six_month": "2026-05/2026-10",
        "expense_chart_averages.all_months": "2026-01/2026-10",
        "avg_monthly_expense": "2026-01-01/2026-10-17",
    }
    assert {field: values[field].temporal_scope for field in expected} == expected
    assert (
        values["expense_overview_1m.current_window_total_expense"].numeric_value == 31
    )
    assert values["expense_overview_1m.daily_average_expense"].per_unit == "day"
    assert values["expense_chart_averages.three_month"].per_unit == "month"
