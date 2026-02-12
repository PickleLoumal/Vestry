import pytest
from unittest.mock import AsyncMock

from vestry.agents.quant.agent import QuantAgent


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
    return repo

@pytest.mark.asyncio
async def test_deep_scan_sql_mode(mock_sql_repo):
    """Test the happy path where SQL repo returns data successfully."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo

    report = await agent.perform_deep_scan(use_sql=True)
    
    # Verify SQL repo was called
    mock_sql_repo.get_net_worth.assert_called_once()
    mock_sql_repo.get_monthly_cashflow.assert_called_with(12)
    mock_sql_repo.get_category_breakdown.assert_any_call("Expense")
    
    # Verify report content from mocked data
    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.cash_flow[0].net == 30000.0

@pytest.mark.asyncio
async def test_deep_scan_sql_failure_raises(mock_sql_repo):
    """Test that agent raises when SQL fails (no legacy fallback)."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    
    # Simulate SQL failure
    mock_sql_repo.get_net_worth.side_effect = Exception("DB Connection Refused")
    
    with pytest.raises(RuntimeError) as exc_info:
        await agent.perform_deep_scan(use_sql=True)
    
    assert "SQL mode is required" in str(exc_info.value)
    mock_sql_repo.get_net_worth.assert_called_once()

