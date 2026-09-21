from datetime import date
from unittest.mock import ANY, AsyncMock

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.quant.agent import QuantAgent
from vestry.agents.quant.tools import quant_deep_scan_impl
from vestry.ledger.repositories.fx import MissingFxRatesError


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
            "operational_net_worth": 1000000,
            "liquid_assets": 1000000,
            "liquidity_coverage": {
                "state": "available",
                "months": 50,
                "liquid_assets": 1000000,
                "average_monthly_expense": 20000,
                "reason": None,
            },
            "debt_quality_score": 100,
            "mortgage_debt": 0,
            "other_debt": 0,
            "installment_commitments": 0,
            "diagnosis_tags": [],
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
    repo.get_category_breakdown.return_value = []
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
        "current_mtd_expense": 0.0,
        "prior_mtd_expense": 0.0,
    }
    repo.get_income_daily_windows_1m.return_value = empty_inc_1m
    repo.get_income_mtd_vs_prior_mtd.return_value = {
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
    primary_call = next(
        call
        for call in mock_sql_repo.get_monthly_cashflow.call_args_list
        if call.kwargs.get("tag") is None
    )
    assert primary_call.kwargs["window"].mode == "complete_months"
    assert primary_call.kwargs["window"].months == 3
    mock_sql_repo.get_category_breakdown.assert_any_call("Expense", scope=ANY, tag=None)
    mock_sql_repo.get_category_breakdown.assert_any_call("Revenue", scope=ANY, tag=None)

    # Verify report content from mocked data
    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.cash_flow[0].net == 30000.0


@pytest.mark.asyncio
async def test_deep_scan_unknown_liquidity_retains_net_worth_and_flows(mock_sql_repo):
    mock_sql_repo.get_net_worth.return_value["financial_structure"] = {
        "operational_net_worth": 1000000,
        "liquid_assets": None,
        "liquidity_coverage": {
            "state": "unavailable",
            "months": None,
            "liquid_assets": None,
            "average_monthly_expense": 20000,
            "reason": "missing_liquidity_data",
        },
        "debt_quality_score": 100,
        "mortgage_debt": 0,
        "other_debt": 0,
            "installment_commitments": 0,
        "diagnosis_tags": [],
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
    assert structure.liquidity_coverage.state.value == "unavailable"


@pytest.mark.asyncio
async def test_deep_scan_as_of_anchors_every_point_in_time_ledger_read(
    mock_sql_repo,
):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    analysis_date = date(2026, 7, 31)

    report = await agent.perform_deep_scan(as_of=analysis_date)

    primary_call = next(
        call
        for call in mock_sql_repo.get_monthly_cashflow.call_args_list
        if call.kwargs.get("tag") is None
    )
    assert primary_call.kwargs["window"].as_of == analysis_date
    mock_sql_repo.get_net_worth.assert_called_once_with(
        avg_monthly_expense=20_000.0,
        as_of=analysis_date,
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

    def monthly_cash_flow(*, window, tag):
        del window
        return primary if tag is None else by_tag[tag]

    mock_sql_repo.get_monthly_cashflow.side_effect = monthly_cash_flow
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
    assert [
        call.kwargs["tag"] for call in mock_sql_repo.get_monthly_cashflow.call_args_list
    ] == [None, "Fixed Expenses", "Daily Expenses"]


@pytest.mark.asyncio
async def test_deep_scan_propagates_canonical_ledger_failure(mock_sql_repo):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo

    mock_sql_repo.get_monthly_cashflow.side_effect = RuntimeError(
        "DB Connection Refused"
    )

    with pytest.raises(RuntimeError, match="DB Connection Refused"):
        await agent.perform_deep_scan()

    mock_sql_repo.get_monthly_cashflow.assert_called()


@pytest.mark.asyncio
async def test_deep_scan_tool_propagates_canonical_ledger_failure(mock_sql_repo):
    agent = _quant_agent()
    agent.sql_repo = mock_sql_repo
    mock_sql_repo.get_monthly_cashflow.side_effect = RuntimeError(
        "DB Connection Refused"
    )

    with pytest.raises(RuntimeError, match="DB Connection Refused"):
        await quant_deep_scan_impl(agent)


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
