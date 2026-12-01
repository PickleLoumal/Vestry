from datetime import date
from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.quant.agent import QuantAgent
from vestry.application.services.financial_analysis import health
from vestry.domain.fx import MissingFxRatesError
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode


def _quant_agent() -> QuantAgent:
    return QuantAgent(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER)


def test_resilience_floor_uses_reporting_currency_minor_units() -> None:
    floor = QuantAgent._resilience_floor(
        inputs={
            "currency": "KWD",
            "target_months": 1.0,
            "upcoming_deterministic_payments_30d": 0.001,
            "minimum_debt_service_30d": 0.001,
            "horizon_days": 30,
            "as_of": "2026-07-31",
        },
        necessary_monthly_expense=1.234,
        reporting_currency="KWD",
    )

    assert floor is not None
    assert floor["necessary_monthly_expense"] == 1.234
    assert floor["upcoming_deterministic_payments_30d"] == 0.001
    assert floor["minimum_debt_service_30d"] == 0.001
    assert floor["value"] == 1.236


@pytest.mark.asyncio
@pytest.mark.parametrize("window", [5, 3.0])
async def test_quant_agent_rejects_unsupported_cash_flow_window(
    window: object,
) -> None:
    with pytest.raises(ValueError, match="cash_flow_months must be one of 3, 6, 12"):
        await _quant_agent().perform_deep_scan(  # type: ignore[arg-type]
            cash_flow_months=window
        )


@pytest.fixture
def mock_sql_repo():
    repo = AsyncMock()
    # Setup default returns
    repo.owner_user_id = None
    repo.resolved_ledger_id.return_value = "ledger-quant-test"
    repo.get_reporting_currency.return_value = "HKD"
    repo.get_net_worth.return_value = {
        "total_assets": 1000000.0,
        "total_liabilities": 0.0,
        "net_worth": 1000000.0,
        "assets_breakdown": [],
        "reporting_currency": "HKD",
        "financial_structure": {
            "liquid_assets": 1000000,
            "liquidity_coverage": {
                "state": "available",
                "months": 50,
                "liquid_assets": 1000000,
                "average_monthly_expense": 20000,
                "reason": None,
            },
            "mortgage_debt": 0,
            "other_debt": 0,
            "installment_commitments": 0,
        },
    }
    repo.get_monthly_cashflow.return_value = [
        {
            "period": "2024-01",
            "income": 50000.0,
            "expense": 20000.0,
            "net": 30000.0,
            "is_partial": False,
            "transaction_count": 1,
        }
    ]
    repo.get_cashflow_breakdowns.return_value = (
        repo.get_monthly_cashflow.return_value,
        [],
        [],
        repo.get_monthly_cashflow.return_value,
        repo.get_monthly_cashflow.return_value,
    )
    empty_exp_1m = {
        "days": [],
        "daily_average_expense": 0.0,
        "current_window_total_expense": 0.0,
        "prior_window_total_expense": 0.0,
    }
    empty_inc_1m = {
        "days": [],
        "daily_average_income": 0.0,
        "current_window_total_income": 0.0,
        "prior_window_total_income": 0.0,
    }
    repo.get_expense_daily_windows_1m.return_value = empty_exp_1m
    repo.get_expense_mtd_vs_prior_mtd.return_value = {
        "current_period": {"start_date": "2024-02-01", "end_date": "2024-02-17"},
        "prior_period": {"start_date": "2024-01-01", "end_date": "2024-01-17"},
        "current_mtd_expense": 0.0,
        "prior_mtd_expense": 0.0,
    }
    repo.get_income_daily_windows_1m.return_value = empty_inc_1m
    repo.get_income_mtd_vs_prior_mtd.return_value = {
        "current_period": {"start_date": "2024-02-01", "end_date": "2024-02-17"},
        "prior_period": {"start_date": "2024-01-01", "end_date": "2024-01-17"},
        "current_mtd_income": 0.0,
        "prior_mtd_income": 0.0,
    }
    repo.get_resilience_floor_inputs.return_value = {}
    return repo


@pytest.mark.asyncio
async def test_deep_scan_reads_the_canonical_ledger_repository(mock_sql_repo):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo

    report = await agent.perform_deep_scan()

    # Verify SQL repo was called
    mock_sql_repo.get_net_worth.assert_called_once()
    primary_call = mock_sql_repo.get_cashflow_breakdowns.call_args
    assert primary_call.kwargs["scope"].window.mode == "complete_months"
    assert primary_call.kwargs["scope"].window.months == 3
    mock_sql_repo.get_cashflow_breakdowns.assert_awaited_once()

    # Verify report content from mocked data
    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.cash_flow[0].net == 30000.0


@pytest.mark.asyncio
async def test_health_window_reuses_dashboard_financials_without_dashboard_reads(
    mock_sql_repo,
):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=3,
        as_of=date(2026, 10, 29),
    )

    selected = await agent.perform_health(window=window)
    mock_sql_repo.get_cashflow_breakdowns.assert_awaited_once()
    mock_sql_repo.get_expense_daily_windows_1m.assert_not_awaited()
    mock_sql_repo.get_income_daily_windows_1m.assert_not_awaited()
    mock_sql_repo.get_expense_mtd_vs_prior_mtd.assert_not_awaited()
    mock_sql_repo.get_income_mtd_vs_prior_mtd.assert_not_awaited()
    assert selected.metrics.expense_chart_averages is None
    assert selected.metrics.account_activity is None

    dashboard = await agent.perform_deep_scan(window=window)
    for field in (
        "cash_flow",
        "burn_rate",
        "survival_runway",
        "net_worth",
        "avg_monthly_income",
        "avg_monthly_expense",
        "avg_monthly_net_flow",
        "savings_rate_ratio",
        "savings_rate_percent",
        "resilience_floor",
    ):
        assert getattr(selected.metrics, field) == getattr(dashboard.metrics, field)
    assert selected.meta == dashboard.meta
    assert dashboard.metrics.expense_mtd_month is not None
    assert dashboard.metrics.income_mtd_month is not None
    assert dashboard.metrics.expense_chart_averages is not None


@pytest.mark.parametrize("assets, state", [(None, "unavailable"), (0, "depleted")])
async def test_runway_distinguishes_zero_liquid_assets_from_unknown(
    mock_sql_repo, assets, state
):
    structure = mock_sql_repo.get_net_worth.return_value["financial_structure"]
    structure["liquid_assets"] = assets
    month = mock_sql_repo.get_monthly_cashflow.return_value[0]
    month.update(income=0, expense=200, net=-200)
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    window = CashFlowWindow.resolve(
        mode="complete_months", months=3, as_of=date(2024, 2, 17)
    )
    report = await agent.perform_health(window=window)
    assert report.metrics.survival_runway.state.value == state


@pytest.mark.asyncio
async def test_deep_scan_unknown_liquidity_retains_net_worth_and_flows(mock_sql_repo):
    mock_sql_repo.get_net_worth.return_value["financial_structure"] = {
        "liquid_assets": None,
        "liquidity_coverage": {
            "state": "unavailable",
            "months": None,
            "liquid_assets": None,
            "average_monthly_expense": 20000,
            "reason": "missing_liquidity_data",
        },
        "mortgage_debt": 0,
        "other_debt": 0,
        "installment_commitments": 0,
    }
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    report = await agent.perform_deep_scan()
    assert report.metrics.net_worth.net_worth == 1000000
    assert report.metrics.cash_flow[0].income == 50000
    assert report.metrics.survival_runway.state.value == "unavailable"
    structure = report.metrics.net_worth.financial_structure
    assert structure.liquid_assets is None
    assert structure.liquidity_coverage.liquid_assets is None
    assert structure.liquidity_coverage.state == "unavailable"


@pytest.mark.asyncio
async def test_deep_scan_as_of_anchors_every_point_in_time_ledger_read(
    mock_sql_repo,
):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    analysis_date = date(2026, 7, 31)

    report = await agent.perform_deep_scan(as_of=analysis_date)

    primary_call = mock_sql_repo.get_cashflow_breakdowns.call_args
    assert primary_call.kwargs["scope"].window.as_of == analysis_date
    mock_sql_repo.get_net_worth.assert_called_once_with(
        avg_monthly_expense=20_000.0,
        as_of=analysis_date,
        exact=True,
    )
    mock_sql_repo.get_expense_mtd_vs_prior_mtd.assert_called_once_with(
        None,
        as_of=analysis_date,
    )
    mock_sql_repo.get_income_mtd_vs_prior_mtd.assert_called_once_with(
        None,
        as_of=analysis_date,
    )
    mock_sql_repo.get_resilience_floor_inputs.assert_called_once_with(
        as_of=analysis_date,
        horizon_days=30,
    )
    assert report.meta["analysis_scope"]["window"]["as_of"] == "2026-07-31"


@pytest.mark.asyncio
async def test_deep_scan_derives_metrics_from_complete_month_ledger_flows(
    mock_sql_repo,
):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo

    primary = [
        {
            "period": "2026-05",
            "income": 10_000.0,
            "expense": 4_000.0,
            "net": 6_000.0,
            "is_partial": False,
            "transaction_count": 2,
        },
        {
            "period": "2026-06",
            "income": 14_000.0,
            "expense": 6_000.0,
            "net": 8_000.0,
            "is_partial": False,
            "transaction_count": 3,
        },
    ]
    by_tag = {
        "Fixed Expenses": [
            {**primary[0], "expense": 400.0},
            {**primary[1], "expense": 600.0},
        ],
        "Daily Expenses": [
            {**primary[0], "expense": 100.0},
            {**primary[1], "expense": 300.0},
        ],
    }

    mock_sql_repo.get_cashflow_breakdowns.return_value = (
        primary,
        [],
        [],
        by_tag["Fixed Expenses"],
        by_tag["Daily Expenses"],
    )
    mock_sql_repo.get_resilience_floor_inputs.return_value = {
        "currency": "HKD",
        "target_months": 3.0,
        "upcoming_deterministic_payments_30d": 50.0,
        "minimum_debt_service_30d": 25.0,
        "horizon_days": 30,
        "as_of": "2026-07-31",
    }

    report = await agent.perform_deep_scan(as_of="2026-07-31")

    assert report.metrics.avg_monthly_income == 12_000.0
    assert report.metrics.avg_monthly_expense == 5_000.0
    assert report.metrics.avg_monthly_net_flow == 7_000.0
    assert report.metrics.resilience_floor is not None
    assert report.metrics.resilience_floor.necessary_monthly_expense == 700.0
    assert report.metrics.resilience_floor.value == 2_175.0
    mock_sql_repo.get_cashflow_breakdowns.assert_awaited_once()
    assert mock_sql_repo.get_cashflow_breakdowns.call_args.kwargs["tag"] is None


@pytest.mark.asyncio
async def test_deep_scan_propagates_canonical_ledger_failure(mock_sql_repo):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo

    mock_sql_repo.get_cashflow_breakdowns.side_effect = RuntimeError(
        "DB Connection Refused"
    )

    with pytest.raises(RuntimeError, match="DB Connection Refused"):
        await agent.perform_deep_scan()

    mock_sql_repo.get_cashflow_breakdowns.assert_called()


@pytest.mark.asyncio
async def test_deep_scan_tool_propagates_canonical_ledger_failure(mock_sql_repo):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    mock_sql_repo.get_cashflow_breakdowns.side_effect = RuntimeError(
        "DB Connection Refused"
    )

    with pytest.raises(RuntimeError, match="DB Connection Refused"):
        await health(
            agent,
            CashFlowWindow.resolve(
                mode=CashFlowWindowMode.COMPLETE_MONTHS,
                months=3,
                as_of=date(2026, 10, 29),
            ),
        )


@pytest.mark.asyncio
async def test_deep_scan_keeps_core_metrics_when_resilience_floor_fx_is_missing(
    mock_sql_repo,
):
    """An optional resilience-floor failure must not blank the Overview report."""
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    mock_sql_repo.get_resilience_floor_inputs.side_effect = MissingFxRatesError(
        [{"from": "USD", "to": "HKD"}]
    )

    report = await agent.perform_deep_scan()

    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.resilience_floor is None
