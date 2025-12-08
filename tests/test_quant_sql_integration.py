import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from vestry.agents.quant.agent import QuantAgent
from vestry.orchestrator.models import QuantDirectives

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
    
    directives = QuantDirectives(
        analysis_mode="deep_scan",
        time_window_months=12
    )
    
    # We mock out legacy hydration just in case, though it shouldn't be called
    with patch("vestry.agents.quant.agent.hydrate_ledger", new_callable=AsyncMock) as mock_hydrate:
        
        report = await agent.perform_deep_scan(use_sql=True)
        
        # Verify SQL repo was called
        mock_sql_repo.get_net_worth.assert_called_once()
        mock_sql_repo.get_monthly_cashflow.assert_called_with(12)
        mock_sql_repo.get_category_breakdown.assert_any_call("Expense")
        
        # Verify legacy path was NOT called
        mock_hydrate.assert_not_called()
        
        # Verify report content from mocked data
        # QuantReport.metrics.net_worth is the correct path
        assert report.metrics.net_worth.net_worth == 1000000.0
        assert len(report.metrics.cash_flow) == 1
        assert report.metrics.cash_flow[0].net == 30000.0

@pytest.mark.asyncio
async def test_deep_scan_sql_failure_fallback(mock_sql_repo):
    """Test that agent falls back to legacy mode if SQL fails."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    
    # Simulate SQL failure
    mock_sql_repo.get_net_worth.side_effect = Exception("DB Connection Refused")
    
    directives = QuantDirectives(
        analysis_mode="deep_scan",
        time_window_months=12
    )
    
    # Mock legacy hydration and query functions since we don't want to run actual logic
    with patch("vestry.agents.quant.agent.hydrate_ledger", new_callable=AsyncMock) as mock_hydrate, \
         patch("vestry.agents.quant.agent.query_expenses", return_value=[]) as mock_expenses, \
         patch("vestry.agents.quant.agent.query_income", return_value=[]) as mock_income, \
         patch("vestry.agents.quant.agent.monthly_cash_flow", return_value=[]) as mock_cf, \
         patch("vestry.agents.quant.agent.query_net_worth", return_value={"total_assets":0, "total_liabilities":0, "net_worth":0, "assets_breakdown":[]}) as mock_nw:
        
        mock_hydrate.return_value = ([], {}, 0)
        
        report = await agent.perform_deep_scan(use_sql=True)
        
        # Verify SQL repo WAS called (and failed)
        mock_sql_repo.get_net_worth.assert_called_once()
        
        # Verify fallback TO legacy path occurred
        mock_hydrate.assert_called_once()
        mock_nw.assert_called_once()

