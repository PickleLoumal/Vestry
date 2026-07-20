import pytest
from unittest.mock import AsyncMock

from vestry.agents.quant.agent import QuantAgent
from vestry.ledger.repositories.fx import MissingFxRatesError


@pytest.fixture
def mock_sql_repo():
    repo = AsyncMock()
    # Setup default returns
    repo.get_net_worth.return_value = {
        "total_assets": 1000000.0,
        "total_liabilities": 0.0,
        "net_worth": 1000000.0,
        "assets_breakdown": []
    }
    repo.get_monthly_cashflow.return_value = [
        {"period": "2024-01", "income": 50000.0, "expense": 20000.0, "net": 30000.0}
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
    repo._owner_user_id = None
    return repo

@pytest.mark.asyncio
async def test_deep_scan_sql_mode(mock_sql_repo):
    """Test the happy path where SQL repo returns data successfully."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo

    report = await agent.perform_deep_scan(use_sql=True)
    
    # Verify SQL repo was called
    mock_sql_repo.get_net_worth.assert_called_once()
    mock_sql_repo.get_monthly_cashflow.assert_any_call(3, tag=None)
    mock_sql_repo.get_category_breakdown.assert_any_call("Expense", tag=None)
    mock_sql_repo.get_category_breakdown.assert_any_call("Revenue", tag=None)
    
    # Verify report content from mocked data
    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.cash_flow[0].net == 30000.0

@pytest.mark.asyncio
async def test_deep_scan_sql_failure_raises(mock_sql_repo):
    """On SQL failure the agent returns an error report (no API fallback)."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo

    mock_sql_repo.get_monthly_cashflow.side_effect = Exception("DB Connection Refused")

    report = await agent.perform_deep_scan(use_sql=True)

    assert report.metrics.survival_runway.status == "error"
    assert "DB Connection Refused" in report.metrics.survival_runway.recommendation
    mock_sql_repo.get_monthly_cashflow.assert_called()


@pytest.mark.asyncio
async def test_deep_scan_keeps_core_metrics_when_resilience_floor_fx_is_missing(
    mock_sql_repo,
    monkeypatch,
):
    """An optional resilience-floor failure must not blank the Overview report."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    monkeypatch.setattr(
        "vestry.onboarding.baseline_resolver.FinancialBaselineResolver.resolve",
        AsyncMock(return_value=None),
    )
    mock_sql_repo.get_resilience_floor_inputs.side_effect = MissingFxRatesError(
        [{"from": "USD", "to": "HKD"}]
    )

    report = await agent.perform_deep_scan(use_sql=True)

    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.resilience_floor is None

