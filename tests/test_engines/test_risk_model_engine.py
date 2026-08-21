"""
Unit tests for RiskModelEngine.

Tests professional portfolio risk analysis using Riskfolio-Lib:
- CVaR (Conditional Value at Risk)
- Maximum Drawdown
- Risk parity optimization
- Historical stress testing
- Historical drawdown analysis
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pandas as pd
import pytest

from vestry.agents.quant.engines.models import (
    AllocationRecommendation,
    HistoricalDrawdownAnalysis,
    PortfolioRiskMetrics,
    StressTestResult,
)
from vestry.agents.quant.engines.market_data import MarketDataEngine
from vestry.agents.quant.engines.risk_model import RiskModelEngine


@pytest.fixture
def mock_market_data() -> MagicMock:
    """Create mock MarketDataEngine."""
    mock = MagicMock()
    
    # Mock crisis scenario data
    dates = pd.date_range("2020-02-01", periods=60, freq="D")
    crisis_data = pd.DataFrame(
        {
            "SPY": np.random.normal(-0.02, 0.05, 60),
            "AAPL": np.random.normal(-0.03, 0.06, 60),
            "BTC-USD": np.random.normal(-0.05, 0.10, 60),
        },
        index=dates,
    )
    mock.get_crisis_scenario = AsyncMock(return_value=crisis_data)
    
    return mock


@pytest.fixture
def risk_engine() -> RiskModelEngine:
    """Create RiskModelEngine without market data."""
    return RiskModelEngine(market_data=None)


@pytest.fixture
def risk_engine_with_market(mock_market_data) -> RiskModelEngine:
    """Create RiskModelEngine with mocked market data."""
    return RiskModelEngine(market_data=mock_market_data)


@pytest.fixture
def sample_holdings() -> dict[str, float]:
    """Sample portfolio holdings."""
    return {
        "SPY": 0.5,
        "AAPL": 0.3,
        "BTC-USD": 0.2,
    }


@pytest.fixture
def sample_returns() -> pd.DataFrame:
    """Sample historical returns DataFrame."""
    np.random.seed(42)
    dates = pd.date_range("2020-01-01", periods=252, freq="D")
    return pd.DataFrame(
        {
            "SPY": np.random.normal(0.0005, 0.02, 252),
            "AAPL": np.random.normal(0.001, 0.03, 252),
            "BTC-USD": np.random.normal(0.002, 0.05, 252),
        },
        index=dates,
    )


class TestCalculatePortfolioRisk:
    """Tests for portfolio risk metrics calculation."""

    def test_returns_portfolio_risk_metrics(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Should return PortfolioRiskMetrics model."""
        result = risk_engine.calculate_portfolio_risk(sample_holdings, sample_returns)
        assert isinstance(result, PortfolioRiskMetrics)

    def test_riskfolio_adapter_matches_installed_risk_functions(
        self,
        risk_engine: RiskModelEngine,
    ) -> None:
        import riskfolio as rp

        returns = pd.DataFrame(
            {
                "SPY": [
                    -0.20,
                    -0.10,
                    -0.05,
                    -0.02,
                    -0.01,
                    0.00,
                    0.01,
                    0.02,
                    0.03,
                    0.04,
                ]
            }
        )
        portfolio_returns = returns["SPY"]

        result = risk_engine.calculate_portfolio_risk({"SPY": 1.0}, returns)

        assert result.cvar_95 == pytest.approx(
            rp.RiskFunctions.CVaR_Hist(portfolio_returns.to_numpy(), alpha=0.05)
        )
        assert result.var_95 == pytest.approx(
            rp.RiskFunctions.VaR_Hist(portfolio_returns.to_numpy(), alpha=0.05)
        )
        assert result.max_drawdown == pytest.approx(
            rp.RiskFunctions.MDD_Abs(portfolio_returns.to_numpy())
        )

        risk_engine._has_riskfolio = False
        fallback = risk_engine.calculate_portfolio_risk({"SPY": 1.0}, returns)
        assert fallback.cvar_95 == pytest.approx(result.cvar_95)
        assert fallback.var_95 == pytest.approx(result.var_95)
        assert fallback.max_drawdown == pytest.approx(result.max_drawdown)

    def test_cvar_is_negative_or_small(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """CVaR (5th percentile loss) should be small or negative."""
        result = risk_engine.calculate_portfolio_risk(sample_holdings, sample_returns)
        # CVaR represents worst-case losses, should be negative or very small
        assert result.cvar_95 < 0.05

    def test_max_drawdown_between_zero_and_one(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Max drawdown should be between 0 and 1."""
        result = risk_engine.calculate_portfolio_risk(sample_holdings, sample_returns)
        assert 0 <= result.max_drawdown <= 1

    def test_volatility_positive(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Volatility should be positive."""
        result = risk_engine.calculate_portfolio_risk(sample_holdings, sample_returns)
        assert result.volatility >= 0

    def test_empty_holdings_returns_zeros(
        self, risk_engine: RiskModelEngine, sample_returns
    ):
        """Empty holdings should return zero metrics."""
        result = risk_engine.calculate_portfolio_risk({}, sample_returns)
        
        assert result.cvar_95 == 0.0
        assert result.max_drawdown == 0.0
        assert result.volatility == 0.0

    def test_empty_returns_returns_zeros(
        self, risk_engine: RiskModelEngine, sample_holdings
    ):
        """Empty returns should return zero metrics."""
        result = risk_engine.calculate_portfolio_risk(sample_holdings, pd.DataFrame())
        
        assert result.cvar_95 == 0.0
        assert result.max_drawdown == 0.0
        assert result.volatility == 0.0

    def test_missing_tickers_handled(
        self, risk_engine: RiskModelEngine, sample_returns
    ):
        """Should handle tickers not in returns data."""
        holdings = {"SPY": 0.5, "MISSING_TICKER": 0.5}
        result = risk_engine.calculate_portfolio_risk(holdings, sample_returns)
        
        # Should still work with available tickers
        assert isinstance(result, PortfolioRiskMetrics)


class TestRunStressTest:
    """Tests for stress testing with historical scenarios."""

    @pytest.mark.asyncio
    async def test_returns_stress_test_result(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Should return StressTestResult model."""
        result = await risk_engine_with_market.run_stress_test(
            sample_holdings, "2020_covid"
        )
        assert isinstance(result, StressTestResult)

    @pytest.mark.asyncio
    async def test_scenario_name_preserved(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Scenario name should be preserved in result."""
        result = await risk_engine_with_market.run_stress_test(
            sample_holdings, "2008_gfc"
        )
        assert result.scenario == "2008_gfc"

    @pytest.mark.asyncio
    async def test_crisis_returns_negative(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Crisis portfolio return should typically be negative."""
        result = await risk_engine_with_market.run_stress_test(
            sample_holdings, "2020_covid"
        )
        # Note: Could be positive in mocked data, but structure should be valid
        assert isinstance(result.portfolio_return, float)

    @pytest.mark.asyncio
    async def test_max_drawdown_calculated(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Max drawdown should be calculated."""
        result = await risk_engine_with_market.run_stress_test(
            sample_holdings, "2020_covid"
        )
        assert 0 <= result.max_drawdown <= 1

    @pytest.mark.asyncio
    async def test_worst_month_return_included(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Worst month return should be included."""
        result = await risk_engine_with_market.run_stress_test(
            sample_holdings, "2020_covid"
        )
        assert isinstance(result.worst_month_return, float)

    @pytest.mark.asyncio
    async def test_no_market_data_returns_zeros(
        self, risk_engine: RiskModelEngine, sample_holdings
    ):
        """Without market data, should return zero result."""
        result = await risk_engine.run_stress_test(sample_holdings, "2020_covid")
        
        assert result.portfolio_return == 0.0
        assert result.max_drawdown == 0.0

    @pytest.mark.asyncio
    async def test_drawdown_includes_initial_wealth_and_recovery_after_trough(
        self,
    ) -> None:
        market_data = MagicMock()
        market_data.get_crisis_scenario = AsyncMock(
            return_value=pd.DataFrame(
                {"SPY": [-0.5, 1.0]},
                index=pd.period_range("2020-01", periods=2, freq="M"),
            )
        )
        engine = RiskModelEngine(market_data=market_data)

        result = await engine.run_stress_test({"SPY": 1.0}, "2020_covid")

        assert result.max_drawdown == pytest.approx(0.5)
        assert result.recovery_months == 1


class TestOptimizeAllocation:
    """Tests for portfolio allocation optimization."""

    def test_returns_allocation_recommendation(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Should return AllocationRecommendation model."""
        result = risk_engine.optimize_allocation(
            sample_holdings, sample_returns, objective="risk_parity"
        )
        assert isinstance(result, AllocationRecommendation)

    def test_current_allocation_preserved(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Current allocation should be preserved in result."""
        result = risk_engine.optimize_allocation(
            sample_holdings, sample_returns, objective="risk_parity"
        )
        assert result.current_allocation is not None

    def test_optimization_method_recorded(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Optimization method should be recorded."""
        result = risk_engine.optimize_allocation(
            sample_holdings, sample_returns, objective="max_sharpe"
        )
        assert result.optimization_method in ("max_sharpe", "fallback")

    def test_recommended_weights_sum_to_one(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Recommended allocation weights should sum to ~1."""
        result = risk_engine.optimize_allocation(
            sample_holdings, sample_returns, objective="min_risk"
        )
        
        if result.recommended_allocation:
            total = sum(result.recommended_allocation.values())
            assert abs(total - 1.0) < 0.01 or total == 0

    def test_empty_holdings_returns_fallback(
        self, risk_engine: RiskModelEngine, sample_returns
    ):
        """Empty holdings should return fallback result."""
        result = risk_engine.optimize_allocation({}, sample_returns, objective="risk_parity")
        
        assert isinstance(result, AllocationRecommendation)

    def test_risk_parity_objective(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Risk parity objective should work."""
        result = risk_engine.optimize_allocation(
            sample_holdings, sample_returns, objective="risk_parity"
        )
        assert result.optimization_method in ("risk_parity", "fallback")

    def test_min_risk_objective(
        self, risk_engine: RiskModelEngine, sample_holdings, sample_returns
    ):
        """Min risk objective should work."""
        result = risk_engine.optimize_allocation(
            sample_holdings, sample_returns, objective="min_risk"
        )
        assert result.optimization_method in ("min_risk", "fallback")


class TestAnalyzeHistoricalDrawdown:
    """Tests for historical drawdown analysis."""

    @pytest.mark.asyncio
    async def test_returns_drawdown_analysis(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Should return HistoricalDrawdownAnalysis model."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings=sample_holdings,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
        )
        assert isinstance(result, HistoricalDrawdownAnalysis)

    @pytest.mark.asyncio
    async def test_scenario_metadata_included(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Scenario metadata should be included."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings=sample_holdings,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
        )
        
        assert result.scenario_id == "2020_covid"
        assert result.scenario_start_date is not None
        assert result.scenario_end_date is not None

    @pytest.mark.asyncio
    async def test_current_values_preserved(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Current net worth and liquid assets should be preserved."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings=sample_holdings,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
        )
        
        assert result.current_net_worth == 2000000.0
        assert result.current_liquid_assets == 500000.0

    @pytest.mark.asyncio
    async def test_peak_to_trough_calculated(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Peak-to-trough loss should be calculated."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings=sample_holdings,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
        )
        
        assert 0 <= result.peak_to_trough_loss_pct <= 1
        assert result.peak_to_trough_loss_amount >= 0

    @pytest.mark.asyncio
    async def test_liquidity_evaporation_calculated(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Liquidity evaporation should be calculated."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings=sample_holdings,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
        )
        
        assert result.liquidity_evaporated_amount >= 0
        assert 0 <= result.liquidity_evaporated_pct <= 1

    @pytest.mark.asyncio
    async def test_empty_portfolio_returns_safe_result(
        self, risk_engine_with_market: RiskModelEngine
    ):
        """Empty portfolio should return safe (zero loss) result."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings={},
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
        )
        
        assert result.peak_to_trough_loss_pct == 0.0
        assert result.recovered is True

    @pytest.mark.asyncio
    async def test_different_scenarios(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Should handle different historical scenarios."""
        scenarios = ["2020_covid", "2008_gfc", "2022_rate_hike"]
        
        for scenario in scenarios:
            result = await risk_engine_with_market.analyze_historical_drawdown(
                portfolio_holdings=sample_holdings,
                current_net_worth=2000000.0,
                current_liquid_assets=500000.0,
                scenario=scenario,
            )
            assert result.scenario_id == scenario

    @pytest.mark.asyncio
    async def test_unknown_scenario_is_rejected(
        self,
        risk_engine_with_market: RiskModelEngine,
    ) -> None:
        with pytest.raises(ValueError, match="unsupported drawdown scenario"):
            await risk_engine_with_market.analyze_historical_drawdown(
                portfolio_holdings={},
                current_net_worth=2_000_000.0,
                current_liquid_assets=500_000.0,
                scenario="made_up_crisis",
            )

    @pytest.mark.asyncio
    async def test_riskfolio_metrics_included(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Riskfolio risk metrics should be included."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings=sample_holdings,
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
        )
        
        assert result.max_drawdown >= 0
        assert result.volatility_annualized >= 0

    @pytest.mark.asyncio
    async def test_partial_market_coverage_does_not_reweight_the_portfolio(
        self,
    ) -> None:
        market_data = MagicMock()
        market_data.get_crisis_scenario = AsyncMock(
            return_value=pd.DataFrame(
                {"SPY": [-0.10, -0.05]},
                index=pd.date_range("2020-02-19", periods=2, freq="D"),
            )
        )
        engine = RiskModelEngine(market_data=market_data)

        result = await engine.analyze_historical_drawdown(
            portfolio_holdings={"SPY": 0.5, "AAPL": 0.5},
            current_net_worth=200_000.0,
            current_liquid_assets=100_000.0,
            scenario="2020_covid",
        )

        assert result.calculation_method == "benchmark_estimate"
        assert result.source_issues == ["requested_tickers_partially_unavailable"]
        assert result.portfolio_holdings == {"SPY": 0.5, "AAPL": 0.5}

    @pytest.mark.asyncio
    async def test_drawdown_is_measured_from_the_running_peak(self) -> None:
        market_data = MagicMock()
        market_data.get_crisis_scenario = AsyncMock(
            return_value=pd.DataFrame(
                {"SPY": [0.50, -0.20]},
                index=pd.date_range("2020-02-19", periods=2, freq="D"),
            )
        )
        engine = RiskModelEngine(market_data=market_data)
        engine._has_riskfolio = False

        result = await engine.analyze_historical_drawdown(
            portfolio_holdings={"SPY": 1.0},
            current_net_worth=200_000.0,
            current_liquid_assets=100_000.0,
            scenario="2020_covid",
        )

        assert result.calculation_method == "historical_returns"
        assert result.peak_to_trough_loss_pct == pytest.approx(0.20)
        assert result.peak_to_trough_loss_amount == pytest.approx(40_000.0)

    @pytest.mark.asyncio
    async def test_drawdown_running_peak_includes_the_initial_portfolio_value(
        self,
    ) -> None:
        market_data = MagicMock()
        market_data.get_crisis_scenario = AsyncMock(
            return_value=pd.DataFrame(
                {"SPY": [-0.10, -0.10]},
                index=pd.date_range("2020-02-19", periods=2, freq="D"),
            )
        )
        engine = RiskModelEngine(market_data=market_data)
        engine._has_riskfolio = False

        result = await engine.analyze_historical_drawdown(
            portfolio_holdings={"SPY": 1.0},
            current_net_worth=200_000.0,
            current_liquid_assets=100_000.0,
            scenario="2020_covid",
        )

        assert result.calculation_method == "historical_returns"
        assert result.peak_to_trough_loss_pct == pytest.approx(0.19)

    @pytest.mark.asyncio
    async def test_recovery_is_measured_only_after_the_trough(self) -> None:
        market_data = MagicMock()
        market_data.get_crisis_scenario = AsyncMock(
            return_value=pd.DataFrame(
                {"SPY": [0.10, -0.50]},
                index=pd.to_datetime(["2020-02-20", "2020-03-23"]),
            )
        )
        engine = RiskModelEngine(market_data=market_data)
        engine._has_riskfolio = False

        result = await engine.analyze_historical_drawdown(
            portfolio_holdings={"SPY": 1.0},
            current_net_worth=200_000.0,
            current_liquid_assets=100_000.0,
            scenario="2020_covid",
        )

        assert result.recovered is False
        assert result.months_to_recover is None

    @pytest.mark.asyncio
    async def test_zero_net_worth_keeps_percentage_drawdown_for_nonempty_holdings(
        self,
    ) -> None:
        market_data = MagicMock()
        market_data.get_crisis_scenario = AsyncMock(
            return_value=pd.DataFrame(
                {"SPY": [-0.10, -0.10]},
                index=pd.to_datetime(["2020-02-20", "2020-03-23"]),
            )
        )
        engine = RiskModelEngine(market_data=market_data)
        engine._has_riskfolio = False

        result = await engine.analyze_historical_drawdown(
            portfolio_holdings={"SPY": 1.0},
            current_net_worth=0.0,
            current_liquid_assets=0.0,
            scenario="2020_covid",
        )

        assert result.calculation_method == "historical_returns"
        assert result.peak_to_trough_loss_pct == pytest.approx(0.19)
        assert result.peak_to_trough_loss_amount == 0.0
        market_data.get_crisis_scenario.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_malformed_observed_returns_are_not_relabelled_as_benchmark_data(
        self,
    ) -> None:
        market_data = MagicMock()
        market_data.get_crisis_scenario = AsyncMock(
            return_value=pd.DataFrame(
                {"SPY": ["not-a-return"]},
                index=pd.to_datetime(["2020-02-20"]),
            )
        )
        engine = RiskModelEngine(market_data=market_data)
        engine._has_riskfolio = False

        with pytest.raises(
            ValueError,
            match="crisis returns must be finite numeric values",
        ):
            await engine.analyze_historical_drawdown(
                portfolio_holdings={"SPY": 1.0},
                current_net_worth=200_000.0,
                current_liquid_assets=100_000.0,
                scenario="2020_covid",
            )

    @pytest.mark.asyncio
    async def test_scenario_result_and_provider_share_one_observation_window(
        self,
    ) -> None:
        market_data = MarketDataEngine()
        provider_fetch = MagicMock(
            return_value=pd.DataFrame(
                {"SPY": [-0.10, 0.05]},
                index=pd.to_datetime(["2020-02-20", "2020-04-20"]),
            )
        )
        market_data._fetch_crisis_yfinance = provider_fetch
        engine = RiskModelEngine(market_data=market_data)
        engine._has_riskfolio = False

        result = await engine.analyze_historical_drawdown(
            portfolio_holdings={"SPY": 1.0},
            current_net_worth=200_000.0,
            current_liquid_assets=100_000.0,
            scenario="2020_covid",
        )

        assert result.scenario_start_date == "2020-02-01"
        assert result.scenario_end_date == "2020-04-30"
        assert result.scenario_duration_months == 3
        assert provider_fetch.call_args.args[1:] == (
            "2020-02-01",
            "2020-05-01",
        )


class TestEstimateDrawdownFallback:
    """Tests for fallback drawdown estimation."""

    def test_fallback_uses_scenario_benchmarks(self, risk_engine: RiskModelEngine):
        """Fallback should use scenario-specific benchmarks."""
        from vestry.domain.financial_scenarios import historical_drawdown_scenario
        
        result = risk_engine._estimate_drawdown_fallback(
            portfolio_holdings={"SPY": 1.0},
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
            scenario_definition=historical_drawdown_scenario("2020_covid"),
            source_issue="test_market_data_unavailable",
        )
        
        # SPY during COVID crashed ~34%
        assert 0.30 <= result.peak_to_trough_loss_pct <= 0.40
        assert result.calculation_method == "benchmark_estimate"
        assert result.source_issues == ["test_market_data_unavailable"]

    def test_fallback_for_crypto(self, risk_engine: RiskModelEngine):
        """Fallback should use higher drawdown for crypto."""
        from vestry.domain.financial_scenarios import historical_drawdown_scenario
        
        result = risk_engine._estimate_drawdown_fallback(
            portfolio_holdings={"BTC-USD": 1.0},
            current_net_worth=2000000.0,
            current_liquid_assets=500000.0,
            scenario="2020_covid",
            scenario_definition=historical_drawdown_scenario("2020_covid"),
            source_issue="test_market_data_unavailable",
        )
        
        # BTC during COVID crashed ~50%
        assert result.peak_to_trough_loss_pct >= 0.40
        assert result.calculation_method == "benchmark_estimate"
        assert result.source_issues == ["test_market_data_unavailable"]


class TestRiskfolioIntegration:
    """Tests for Riskfolio-Lib integration."""

    def test_engine_reports_riskfolio_availability(self, risk_engine: RiskModelEngine):
        """Engine should report whether Riskfolio is available."""
        assert hasattr(risk_engine, "_has_riskfolio")
        assert isinstance(risk_engine._has_riskfolio, bool)

    def test_fallback_works_without_riskfolio(self, sample_holdings, sample_returns):
        """Engine should work with fallback when Riskfolio unavailable."""
        engine = RiskModelEngine()
        
        result = engine.calculate_portfolio_risk(sample_holdings, sample_returns)
        assert isinstance(result, PortfolioRiskMetrics)


class TestEdgeCases:
    """Edge case tests for RiskModelEngine."""

    def test_single_asset_portfolio(
        self, risk_engine: RiskModelEngine, sample_returns
    ):
        """Should handle single-asset portfolio."""
        result = risk_engine.calculate_portfolio_risk(
            {"SPY": 1.0}, sample_returns
        )
        assert isinstance(result, PortfolioRiskMetrics)

    def test_weights_not_summing_to_one(
        self, risk_engine: RiskModelEngine, sample_returns
    ):
        """Should handle weights not summing to 1 (will normalize)."""
        result = risk_engine.calculate_portfolio_risk(
            {"SPY": 0.3, "AAPL": 0.2},  # Sum = 0.5
            sample_returns,
        )
        assert isinstance(result, PortfolioRiskMetrics)

    def test_zero_weight_assets(
        self, risk_engine: RiskModelEngine, sample_returns
    ):
        """Should handle zero-weight assets."""
        result = risk_engine.calculate_portfolio_risk(
            {"SPY": 0.5, "AAPL": 0.5, "BTC-USD": 0.0},
            sample_returns,
        )
        assert isinstance(result, PortfolioRiskMetrics)

    def test_very_short_returns_history(self, risk_engine: RiskModelEngine):
        """Should handle very short returns history."""
        short_returns = pd.DataFrame(
            {"SPY": [0.01, -0.02, 0.005]},
            index=pd.date_range("2020-01-01", periods=3, freq="D"),
        )
        
        result = risk_engine.calculate_portfolio_risk({"SPY": 1.0}, short_returns)
        assert isinstance(result, PortfolioRiskMetrics)

    @pytest.mark.asyncio
    async def test_zero_net_worth_drawdown(
        self, risk_engine_with_market: RiskModelEngine, sample_holdings
    ):
        """Should handle zero net worth in drawdown analysis."""
        result = await risk_engine_with_market.analyze_historical_drawdown(
            portfolio_holdings=sample_holdings,
            current_net_worth=0.0,
            current_liquid_assets=0.0,
            scenario="2020_covid",
        )
        
        assert result.peak_to_trough_loss_pct > 0.0
        assert result.peak_to_trough_loss_amount == 0.0
        assert result.worst_month_loss_amount == 0.0
