"""
Integration Test: Historical Drawdown Analysis Full Chain.

Tests the complete flow:
QuantAgent → RiskModelEngine → MarketDataEngine → HistoricalDrawdownAnalysis

This test verifies that the entire pipeline correctly:
1. Extracts portfolio holdings from ledger data
2. Fetches historical crisis data
3. Calculates drawdown metrics using Riskfolio-Lib
4. Returns structured numerical data (no advice text)
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd
import pytest

from vestry.agents.quant.agent import QuantAgent
from vestry.agents.quant.engines.models import HistoricalDrawdownAnalysis


class TestHistoricalDrawdownFullChain:
    """Test complete historical drawdown analysis pipeline."""

    def test_background_fallback_uses_the_canonical_scenario_window(self):
        agent = QuantAgent()

        result = agent._historical_drawdown_fallback(
            {"SPY": 1.0},
            current_net_worth=200_000.0,
            current_liquid_assets=100_000.0,
        )

        assert result.scenario_start_date == "2020-02-01"
        assert result.scenario_end_date == "2020-04-30"
        assert result.scenario_duration_months == 3
        assert result.calculation_method == "benchmark_estimate"

    @pytest.fixture
    def mock_net_worth_data(self):
        """Mock net worth data from ledger."""
        return {
            "total_assets": 2000000.0,  # 200万资产
            "total_liabilities": 500000.0,  # 50万负债
            "net_worth": 1500000.0,  # 150万净资产
            "assets_breakdown": [
                {
                    "name": "Assets:Brokerage:IBKR AAPL",
                    "value": 500000.0,  # 50万 AAPL股票
                    "allocation": 0.25,
                },
                {
                    "name": "Assets:Brokerage:IBKR TSLA",
                    "value": 300000.0,  # 30万 TSLA股票
                    "allocation": 0.15,
                },
                {
                    "name": "Assets:Brokerage:IBKR SPY",
                    "value": 400000.0,  # 40万 SPY ETF
                    "allocation": 0.20,
                },
                {
                    "name": "Assets:Crypto:BTC-USD",
                    "value": 200000.0,  # 20万 比特币
                    "allocation": 0.10,
                },
                {
                    "name": "Assets:Bank:HSBC",
                    "value": 600000.0,  # 60万现金 (应该被排除)
                    "allocation": 0.30,
                },
            ],
            "financial_structure": {
                "liquid_assets": 1000000.0,  # 100万流动性资产
                "operational_net_worth": 1500000.0,
                "liquidity_coverage": {
                    "state": "available",
                    "months": 12.0,
                },
                "debt_quality_score": 85.0,
            },
        }

    @pytest.fixture
    def mock_crisis_returns_2020_covid(self):
        """
        Mock historical returns during 2020 COVID crisis.
        
        Simulates:
        - Feb 19, 2020: Peak (index = 1.0)
        - Mar 23, 2020: Trough (index = 0.66, -34% drawdown)
        - Worst single day: -12% (Mar 16, 2020)
        """
        dates = pd.date_range("2020-02-19", "2020-03-23", freq="D")
        
        # Create realistic crisis pattern
        np.random.seed(42)  # For reproducibility
        
        # Simulate crash: gradual decline with volatility
        trend = np.linspace(0, -0.34, len(dates))  # Linear decline to -34%
        noise = np.random.normal(0, 0.02, len(dates))  # Daily volatility
        
        # Add worst day spike (Mar 16)
        worst_day_idx = len(dates) // 2
        trend[worst_day_idx] = -0.12  # -12% worst day
        
        # Portfolio returns (weighted average of holdings)
        portfolio_returns = pd.Series(trend + noise, index=dates)
        
        # Individual asset returns (correlated but different)
        returns_data = {
            "AAPL": portfolio_returns * 1.1,  # AAPL slightly worse
            "TSLA": portfolio_returns * 1.3,  # TSLA much worse (volatile)
            "SPY": portfolio_returns * 0.9,  # SPY slightly better
            "BTC-USD": portfolio_returns * 1.5,  # BTC much worse
        }
        
        return pd.DataFrame(returns_data)

    @pytest.fixture
    def mock_crisis_returns_2008_gfc(self):
        """
        Mock historical returns during 2008 GFC.
        
        Simulates:
        - Sep 15, 2008: Lehman collapse
        - Mar 9, 2009: Bottom (-57% drawdown)
        """
        dates = pd.date_range("2008-09-15", "2009-03-09", freq="D")
        
        np.random.seed(2008)
        
        # Longer, deeper crisis
        trend = np.linspace(0, -0.57, len(dates))
        noise = np.random.normal(0, 0.03, len(dates))
        
        portfolio_returns = pd.Series(trend + noise, index=dates)
        
        returns_data = {
            "AAPL": portfolio_returns * 0.8,  # Tech stocks hit hard
            "TSLA": portfolio_returns * 1.2,  # TSLA didn't exist, but if it did...
            "SPY": portfolio_returns,  # Market proxy
            "BTC-USD": pd.Series([0.0] * len(dates), index=dates),  # Didn't exist
        }
        
        return pd.DataFrame(returns_data)

    @pytest.mark.asyncio
    async def test_full_chain_2020_covid(
        self, mock_net_worth_data, mock_crisis_returns_2020_covid
    ):
        """
        Test complete pipeline for 2020 COVID scenario.
        
        Expected result:
        - Portfolio holdings extracted: AAPL, TSLA, SPY, BTC-USD
        - Crisis returns fetched for these tickers
        - Drawdown calculated: ~35% peak-to-trough
        - Worst month loss: ~40万 (based on worst day)
        - Liquidity evaporated: ~35万 (35% of 100万 liquid assets)
        """
        # Setup QuantAgent with mocked dependencies
        agent = QuantAgent()
        
        # Mock SQL repository
        with patch.object(agent.sql_repo, "connect", new_callable=AsyncMock):
            with patch.object(
                agent.sql_repo,
                "get_monthly_cashflow",
                new_callable=AsyncMock,
                return_value=[{"expense": 50000.0} for _ in range(12)],
            ):
                with patch.object(
                    agent.sql_repo,
                    "get_net_worth",
                    new_callable=AsyncMock,
                    return_value=mock_net_worth_data,
                ):
                    # Mock MarketDataEngine to return crisis data
                    with patch.object(
                        agent.market_data_engine,
                        "get_crisis_scenario",
                        new_callable=AsyncMock,
                        return_value=mock_crisis_returns_2020_covid,
                    ):
                        # Execute analysis
                        result = await agent.analyze_historical_drawdown(
                            scenario="2020_covid", use_sql=True
                        )
        
        # Verify result structure
        assert isinstance(result, HistoricalDrawdownAnalysis)
        assert result.scenario_id == "2020_covid"
        assert result.scenario_start_date == "2020-02-01"
        assert result.scenario_end_date == "2020-04-30"
        assert result.scenario_duration_months == 3
        
        # Verify current state
        assert result.current_net_worth == 1500000.0
        assert result.current_liquid_assets == 1000000.0
        
        # Verify portfolio holdings extracted correctly
        assert len(result.portfolio_holdings) > 0
        # Should have extracted AAPL, TSLA, SPY, BTC-USD (not cash)
        assert "AAPL" in result.portfolio_holdings or "SPY" in result.portfolio_holdings
        
        # Verify crisis impact metrics
        assert result.peak_to_trough_loss_pct > 0  # Should have loss
        assert result.peak_to_trough_loss_pct < 1.0  # But not 100%
        assert result.peak_to_trough_loss_amount > 0
        assert result.worst_month_return_pct < 0  # Negative return
        assert result.worst_month_loss_amount > 0
        
        # Verify liquidity impact
        assert result.liquid_assets_at_trough < result.current_liquid_assets
        assert result.liquidity_evaporated_amount > 0
        assert result.liquidity_evaporated_pct > 0
        
        # Verify Riskfolio metrics
        assert result.max_drawdown > 0
        assert result.volatility_annualized > 0
        
        # Verify no advice text (Quant layer responsibility)
        assert not hasattr(result, "verifiable_advice_zh")
        assert not hasattr(result, "verifiable_advice_en")
        
        print("\n" + "=" * 70)
        print("✅ 2020 COVID Crisis Analysis Results")
        print("=" * 70)
        print(f"📊 Current Net Worth: {result.current_net_worth:,.0f}")
        print(f"💧 Current Liquid Assets: {result.current_liquid_assets:,.0f}")
        print(f"📉 Peak-to-Trough Loss: {result.peak_to_trough_loss_pct*100:.1f}% ({result.peak_to_trough_loss_amount:,.0f})")
        print(f"📉 Worst Month Return: {result.worst_month_return_pct*100:.1f}%")
        print(f"💸 Worst Month Loss: {result.worst_month_loss_amount:,.0f}")
        print(f"💧 Liquidity Evaporated: {result.liquidity_evaporated_pct*100:.1f}% ({result.liquidity_evaporated_amount:,.0f})")
        print(f"📊 Max Drawdown (Riskfolio): {result.max_drawdown*100:.1f}%")
        print(f"📊 Volatility: {result.volatility_annualized*100:.1f}%")
        if result.cvar_95:
            print(f"📊 CVaR 95%: {result.cvar_95*100:.1f}%")
        print("=" * 70)

    @pytest.mark.asyncio
    async def test_full_chain_2008_gfc(
        self, mock_net_worth_data, mock_crisis_returns_2008_gfc
    ):
        """
        Test complete pipeline for 2008 GFC scenario.
        
        Expected: Deeper, longer crisis with ~57% drawdown.
        """
        agent = QuantAgent()
        
        with patch.object(agent.sql_repo, "connect", new_callable=AsyncMock):
            with patch.object(
                agent.sql_repo,
                "get_monthly_cashflow",
                new_callable=AsyncMock,
                return_value=[{"expense": 50000.0} for _ in range(12)],
            ):
                with patch.object(
                    agent.sql_repo,
                    "get_net_worth",
                    new_callable=AsyncMock,
                    return_value=mock_net_worth_data,
                ):
                    with patch.object(
                        agent.market_data_engine,
                        "get_crisis_scenario",
                        new_callable=AsyncMock,
                        return_value=mock_crisis_returns_2008_gfc,
                    ):
                        result = await agent.analyze_historical_drawdown(
                            scenario="2008_gfc", use_sql=True
                        )
        
        assert isinstance(result, HistoricalDrawdownAnalysis)
        assert result.scenario_id == "2008_gfc"
        assert result.scenario_start_date == "2008-09-01"
        assert result.scenario_end_date == "2009-03-31"
        assert result.scenario_duration_months == 7
        
        # 2008 GFC should be worse than 2020 COVID
        assert result.peak_to_trough_loss_pct > 0.3  # At least 30% loss
        
        print("\n" + "=" * 70)
        print("✅ 2008 GFC Crisis Analysis Results")
        print("=" * 70)
        print(f"📉 Peak-to-Trough Loss: {result.peak_to_trough_loss_pct*100:.1f}%")
        print(f"💸 Worst Month Loss: {result.worst_month_loss_amount:,.0f}")
        print(f"💧 Liquidity Evaporated: {result.liquidity_evaporated_amount:,.0f}")
        print("=" * 70)

    @pytest.mark.asyncio
    async def test_empty_portfolio_fallback(self):
        """Test behavior when user has no investment portfolio."""
        agent = QuantAgent()
        
        empty_net_worth = {
            "total_assets": 100000.0,  # Only cash
            "total_liabilities": 0.0,
            "net_worth": 100000.0,
            "assets_breakdown": [
                {"name": "Assets:Bank:HSBC", "value": 100000.0, "allocation": 1.0}
            ],
            "financial_structure": {
                "liquid_assets": 100000.0,
                "operational_net_worth": 100000.0,
                "liquidity_coverage": {
                    "state": "available",
                    "months": 12.0,
                },
                "debt_quality_score": 100.0,
            },
        }
        
        with patch.object(agent.sql_repo, "connect", new_callable=AsyncMock):
            with patch.object(
                agent.sql_repo,
                "get_monthly_cashflow",
                new_callable=AsyncMock,
                return_value=[{"expense": 5000.0} for _ in range(12)],
            ):
                with patch.object(
                    agent.sql_repo,
                    "get_net_worth",
                    new_callable=AsyncMock,
                    return_value=empty_net_worth,
                ):
                    result = await agent.analyze_historical_drawdown(
                        scenario="2020_covid", use_sql=True
                    )
        
        # Should return valid analysis with zero losses (no investments)
        assert isinstance(result, HistoricalDrawdownAnalysis)
        assert result.peak_to_trough_loss_pct == 0.0
        assert result.liquidity_evaporated_amount == 0.0
        
        print("\n" + "=" * 70)
        print("✅ Empty Portfolio Test (Cash Only)")
        print("=" * 70)
        print("📊 Result: No losses (no investments to lose)")
        print("=" * 70)

    @pytest.mark.asyncio
    async def test_portfolio_holdings_extraction(self, mock_net_worth_data):
        """Test that portfolio holdings are correctly extracted from net worth."""
        agent = QuantAgent()
        
        holdings = agent._extract_portfolio_holdings_from_net_worth(mock_net_worth_data)
        
        # Should extract investment accounts, not cash
        assert len(holdings) > 0
        assert "AAPL" in holdings or "SPY" in holdings
        assert "HSBC" not in holdings  # Cash account excluded
        
        # Weights should sum to ~1.0
        total_weight = sum(holdings.values())
        assert abs(total_weight - 1.0) < 0.01
        
        print("\n" + "=" * 70)
        print("✅ Portfolio Holdings Extraction Test")
        print("=" * 70)
        for ticker, weight in holdings.items():
            print(f"  {ticker}: {weight*100:.1f}%")
        print("=" * 70)

    @pytest.mark.asyncio
    async def test_error_handling_sql_failure(self):
        """SQL failures must not be mislabeled as a valid zero-loss analysis."""
        agent = QuantAgent()

        # Simulate SQL connection failure
        with patch.object(
            agent.sql_repo, "connect", new_callable=AsyncMock, side_effect=Exception("SQL Error")
        ):
            with pytest.raises(
                RuntimeError,
                match="historical drawdown analysis is unavailable",
            ):
                await agent.analyze_historical_drawdown(
                    scenario="2020_covid",
                    use_sql=True,
                )

    @pytest.mark.asyncio
    async def test_error_handling_market_data_unavailable(self, mock_net_worth_data):
        """Test fallback when market data is unavailable."""
        agent = QuantAgent()
        
        with patch.object(agent.sql_repo, "connect", new_callable=AsyncMock):
            with patch.object(
                agent.sql_repo,
                "get_monthly_cashflow",
                new_callable=AsyncMock,
                return_value=[{"expense": 50000.0} for _ in range(12)],
            ):
                with patch.object(
                    agent.sql_repo,
                    "get_net_worth",
                    new_callable=AsyncMock,
                    return_value=mock_net_worth_data,
                ):
                    # Market data returns empty DataFrame
                    with patch.object(
                        agent.market_data_engine,
                        "get_crisis_scenario",
                        new_callable=AsyncMock,
                        return_value=pd.DataFrame(),  # Empty
                    ):
                        result = await agent.analyze_historical_drawdown(
                            scenario="2020_covid", use_sql=True
                        )
        
        # Should use fallback estimation
        assert isinstance(result, HistoricalDrawdownAnalysis)
        assert result.peak_to_trough_loss_pct > 0  # Fallback should estimate some loss
        
        print("\n" + "=" * 70)
        print("✅ Fallback Test (Market Data Unavailable)")
        print("=" * 70)
        print(f"📊 Result: Fallback estimation used, loss: {result.peak_to_trough_loss_pct*100:.1f}%")
        print("=" * 70)


class TestHistoricalDrawdownDataStructure:
    """Test that HistoricalDrawdownAnalysis contains only numerical data."""

    def test_model_has_no_advice_fields(self):
        """Verify model does NOT contain advice/interpretation fields."""
        model_fields = HistoricalDrawdownAnalysis.model_fields.keys()
        
        # Should NOT have these fields (they belong to Strategist/Presenter)
        forbidden_fields = [
            "verifiable_advice",
            "advice",
            "recommendation",
            "interpretation",
            "message",
        ]
        
        for field in forbidden_fields:
            assert field not in model_fields, f"Field '{field}' should not be in Quant layer model"
        
        # Should have these numerical fields
        required_fields = [
            "peak_to_trough_loss_pct",
            "worst_month_loss_amount",
            "liquidity_evaporated_amount",
            "max_drawdown",
        ]
        
        for field in required_fields:
            assert field in model_fields, f"Field '{field}' should be in model"
        
        print("\n" + "=" * 70)
        print("✅ Model Structure Validation")
        print("=" * 70)
        print("📊 Model contains only numerical data (no advice text)")
        print("=" * 70)


if __name__ == "__main__":
    """
    Run this test script directly:
    
    python -m pytest tests/test_historical_drawdown_integration.py -v -s
    """
    pytest.main([__file__, "-v", "-s"])
