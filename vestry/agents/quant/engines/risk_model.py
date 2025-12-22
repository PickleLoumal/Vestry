"""
Risk Model Engine: Professional portfolio risk analysis using Riskfolio-Lib.

Replaces hardcoded allocation targets and simple volatility with:
- CVaR (Conditional Value at Risk)
- Maximum Drawdown
- Correlation matrix
- Risk parity optimization
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import numpy as np
import pandas as pd

try:
    import riskfolio as rp
except ImportError:
    rp = None  # Fallback mode

from vestry.agents.quant.engines.models import (
    AllocationRecommendation,
    HistoricalDrawdownAnalysis,
    PortfolioRiskMetrics,
    StressTestResult,
)

if TYPE_CHECKING:
    from vestry.agents.quant.engines.market_data import MarketDataEngine


class RiskModelEngine:
    """Professional risk modeling engine using Riskfolio-Lib."""

    def __init__(self, market_data: MarketDataEngine | None = None):
        """
        Initialize risk model engine.

        Args:
            market_data: Optional market data engine for historical data
        """
        self.market_data = market_data
        self._has_riskfolio = rp is not None

    def calculate_portfolio_risk(
        self, holdings: dict[str, float], historical_returns: pd.DataFrame
    ) -> PortfolioRiskMetrics:
        """
        Calculate comprehensive portfolio risk metrics.

        Args:
            holdings: Dictionary of ticker -> weight
            historical_returns: DataFrame with historical returns

        Returns:
            PortfolioRiskMetrics with CVaR, MaxDD, volatility, etc.
        """
        if historical_returns.empty or not holdings:
            return PortfolioRiskMetrics(
                cvar_95=0.0,
                max_drawdown=0.0,
                volatility=0.0,
            )

        if not self._has_riskfolio:
            # Fallback: Use scipy for basic calculations
            return self._calculate_risk_fallback(holdings, historical_returns)

        try:
            # Filter returns to only include assets in holdings
            tickers = list(holdings.keys())
            available_tickers = [t for t in tickers if t in historical_returns.columns]

            if not available_tickers:
                return PortfolioRiskMetrics(
                    cvar_95=0.0,
                    max_drawdown=0.0,
                    volatility=0.0,
                )

            returns_subset = historical_returns[available_tickers]
            weights_subset = {t: holdings[t] for t in available_tickers}

            # Normalize weights
            total_weight = sum(weights_subset.values())
            if total_weight == 0:
                return PortfolioRiskMetrics(
                    cvar_95=0.0,
                    max_drawdown=0.0,
                    volatility=0.0,
                )

            normalized_weights = {k: v / total_weight for k, v in weights_subset.items()}

            # Create Riskfolio portfolio - USE RISKFOLIO PROPERLY
            port = rp.Portfolio(returns=returns_subset)
            port.assets_stats(method_mu="hist", method_cov="hist")

            # Create weights DataFrame for Riskfolio
            weights_df = pd.DataFrame(
                {"weights": [normalized_weights[t] for t in available_tickers]},
                index=available_tickers,
            )

            # === USE RISKFOLIO'S PROFESSIONAL RISK METRICS ===
            # CVaR (Conditional Value at Risk) at 95% confidence
            # Riskfolio's rm parameter: CVaR = Conditional Value at Risk
            cvar_95 = rp.RiskFunctions.CVaR_Hist(
                returns_subset.values,
                weights_df["weights"].values,
                alpha=0.05,
            )

            # VaR (Value at Risk) at 95% confidence
            var_95 = rp.RiskFunctions.VaR_Hist(
                returns_subset.values,
                weights_df["weights"].values,
                alpha=0.05,
            )

            # Maximum Drawdown using Riskfolio's function
            # Calculate portfolio returns for drawdown
            weights_array = np.array([normalized_weights[t] for t in available_tickers])
            portfolio_returns = (returns_subset * weights_array).sum(axis=1)
            max_drawdown = rp.RiskFunctions.MDD_Abs(portfolio_returns.values)

            # Volatility (standard deviation) - annualized
            volatility = float(portfolio_returns.std() * np.sqrt(252))

            # Sharpe ratio (using default risk-free rate)
            rf_rate = 0.02  # Default risk-free rate
            mean_return = portfolio_returns.mean() * 252  # Annualized
            sharpe_ratio = (mean_return - rf_rate) / volatility if volatility > 0 else None

            # Calculate correlation matrix
            correlation_matrix = returns_subset.corr().to_dict()

            return PortfolioRiskMetrics(
                cvar_95=float(cvar_95),
                var_95=float(var_95),
                max_drawdown=float(max_drawdown),
                volatility=volatility,
                sharpe_ratio=sharpe_ratio,
                correlation_matrix=correlation_matrix,
            )
        except Exception:
            # Fallback on error
            return self._calculate_risk_fallback(holdings, historical_returns)

    def _calculate_risk_fallback(
        self, holdings: dict[str, float], historical_returns: pd.DataFrame
    ) -> PortfolioRiskMetrics:
        """Fallback risk calculation using scipy/numpy."""
        if historical_returns.empty:
            return PortfolioRiskMetrics(
                cvar_95=0.0,
                max_drawdown=0.0,
                volatility=0.0,
            )

        # Simple portfolio return calculation
        tickers = [t for t in holdings.keys() if t in historical_returns.columns]
        if not tickers:
            return PortfolioRiskMetrics(
                cvar_95=0.0,
                max_drawdown=0.0,
                volatility=0.0,
            )

        returns_subset = historical_returns[tickers]
        weights_array = np.array([holdings[t] for t in tickers])
        total_weight = weights_array.sum()
        if total_weight > 0:
            weights_array = weights_array / total_weight

        portfolio_returns = (returns_subset * weights_array).sum(axis=1)

        # Basic metrics
        cvar_95 = float(np.percentile(portfolio_returns, 5))
        cumulative = (1 + portfolio_returns).cumprod()
        running_max = cumulative.expanding().max()
        drawdown = (cumulative - running_max) / running_max
        max_drawdown = float(abs(drawdown.min()))
        volatility = float(portfolio_returns.std() * np.sqrt(252))

        return PortfolioRiskMetrics(
            cvar_95=cvar_95,
            max_drawdown=max_drawdown,
            volatility=volatility,
        )

    async def run_stress_test(
        self, holdings: dict[str, float], scenario: str
    ) -> StressTestResult:
        """
        Run stress test using historical crisis scenario.

        Args:
            holdings: Dictionary of ticker -> weight
            scenario: Scenario name ("2008_gfc", "2020_covid", "2022_rate_hike")

        Returns:
            StressTestResult with crisis period metrics
        """
        if not self.market_data:
            return StressTestResult(
                scenario=scenario,
                portfolio_return=0.0,
                max_drawdown=0.0,
                worst_month_return=0.0,
            )

        try:
            crisis_returns = await self.market_data.get_crisis_scenario(scenario)

            if crisis_returns.empty:
                return StressTestResult(
                    scenario=scenario,
                    portfolio_return=0.0,
                    max_drawdown=0.0,
                    worst_month_return=0.0,
                )

            # Calculate portfolio returns during crisis
            tickers = [t for t in holdings.keys() if t in crisis_returns.columns]
            if not tickers:
                return StressTestResult(
                    scenario=scenario,
                    portfolio_return=0.0,
                    max_drawdown=0.0,
                    worst_month_return=0.0,
                )

            returns_subset = crisis_returns[tickers]
            weights_array = np.array([holdings[t] for t in tickers])
            total_weight = weights_array.sum()
            if total_weight > 0:
                weights_array = weights_array / total_weight

            portfolio_returns = (returns_subset * weights_array).sum(axis=1)

            # Calculate metrics
            total_return = float((1 + portfolio_returns).prod() - 1)
            worst_month = float(portfolio_returns.min())

            cumulative = (1 + portfolio_returns).cumprod()
            running_max = cumulative.expanding().max()
            drawdown = (cumulative - running_max) / running_max
            max_dd = float(abs(drawdown.min()))

            # Recovery months (simplified: months to return to pre-crisis level)
            recovery_months = None
            if total_return < 0:
                # Find when cumulative returns cross back above 1.0
                recovery_idx = (cumulative >= 1.0).idxmax() if (cumulative >= 1.0).any() else None
                if recovery_idx is not None:
                    recovery_months = int(recovery_idx)

            return StressTestResult(
                scenario=scenario,
                portfolio_return=total_return,
                max_drawdown=max_dd,
                recovery_months=recovery_months,
                worst_month_return=worst_month,
            )
        except Exception:
            return StressTestResult(
                scenario=scenario,
                portfolio_return=0.0,
                max_drawdown=0.0,
                worst_month_return=0.0,
            )

    def optimize_allocation(
        self,
        holdings: dict[str, float],
        historical_returns: pd.DataFrame,
        objective: Literal["min_risk", "max_sharpe", "risk_parity"] = "risk_parity",
    ) -> AllocationRecommendation:
        """
        Optimize asset allocation using Riskfolio-Lib.

        Replaces hardcoded TARGET_ALLOCATION with data-driven optimization.

        Args:
            holdings: Current holdings (ticker -> weight)
            historical_returns: Historical returns DataFrame
            objective: Optimization objective

        Returns:
            AllocationRecommendation with optimized weights
        """
        if historical_returns.empty or not holdings:
            return AllocationRecommendation(
                current_allocation=holdings,
                recommended_allocation=holdings,
                optimization_method=objective,
            )

        if not self._has_riskfolio:
            # Fallback: Return current allocation
            return AllocationRecommendation(
                current_allocation=holdings,
                recommended_allocation=holdings,
                optimization_method="fallback",
            )

        try:
            # Filter to available assets
            tickers = [t for t in holdings.keys() if t in historical_returns.columns]
            if not tickers:
                return AllocationRecommendation(
                    current_allocation=holdings,
                    recommended_allocation=holdings,
                    optimization_method="fallback",
                )

            returns_subset = historical_returns[tickers]

            # Create portfolio
            port = rp.Portfolio(returns=returns_subset)
            port.assets_stats(method_mu="hist", method_cov="hist")

            # Get risk-free rate if available
            rf_rate = 0.02  # Default
            # Note: Risk-free rate lookup would require async, using default for now

            # Optimize based on objective
            # Riskfolio returns a pandas Series, not a DataFrame with 'weights' key
            if objective == "risk_parity":
                w = port.rp_optimization(model="Classic", rm="MV", rf=rf_rate, hist=True)
            elif objective == "min_risk":
                w = port.optimization(model="Classic", rm="MV", obj="MinRisk", rf=rf_rate, hist=True)
            elif objective == "max_sharpe":
                w = port.optimization(model="Classic", rm="MV", obj="Sharpe", rf=rf_rate, hist=True)
            else:
                w = port.rp_optimization(model="Classic", rm="MV", rf=rf_rate, hist=True)

            # Extract weights - Riskfolio returns DataFrame with single column 'weights'
            # Structure: DataFrame with index=tickers, columns=['weights']
            if isinstance(w, pd.DataFrame):
                # DataFrame with 'weights' column
                if "weights" in w.columns:
                    weights_series = w["weights"]
                else:
                    # Single column DataFrame
                    weights_series = w.iloc[:, 0]
                recommended_allocation = {
                    str(ticker): float(weights_series.get(ticker, 0))
                    for ticker in tickers
                    if ticker in weights_series.index
                }
            elif isinstance(w, pd.Series):
                recommended_allocation = {
                    str(ticker): float(w.get(ticker, 0))
                    for ticker in tickers
                    if ticker in w.index
                }
            else:
                # Fallback
                recommended_allocation = {ticker: holdings.get(ticker, 0) for ticker in tickers}

            # Calculate rebalancing actions
            current_normalized = {t: holdings.get(t, 0) / sum(holdings.values()) if sum(holdings.values()) > 0 else 0 for t in tickers}
            rebalancing_actions = []
            for ticker in tickers:
                current = current_normalized.get(ticker, 0)
                recommended = recommended_allocation.get(ticker, 0)
                drift = recommended - current

                if abs(drift) > 0.05:  # 5% threshold
                    action = "Buy" if drift > 0 else "Sell"
                    rebalancing_actions.append(
                        {
                            "ticker": ticker,
                            "current_weight": round(current, 4),
                            "target_weight": round(recommended, 4),
                            "drift": round(drift, 4),
                            "action": action,
                            "amount": abs(drift),
                        }
                    )

            # Calculate expected return and risk
            expected_return = None
            expected_risk = None
            if len(recommended_allocation) > 0:
                weights_array = np.array([recommended_allocation[t] for t in tickers])
                portfolio_returns = (returns_subset * weights_array).sum(axis=1)
                expected_return = float(portfolio_returns.mean() * 252)  # Annualized
                expected_risk = float(portfolio_returns.std() * np.sqrt(252))  # Annualized

            return AllocationRecommendation(
                current_allocation=current_normalized,
                recommended_allocation=recommended_allocation,
                rebalancing_actions=rebalancing_actions,
                expected_return=expected_return,
                expected_risk=expected_risk,
                optimization_method=objective,
            )
        except Exception:
            # Fallback on error
            return AllocationRecommendation(
                current_allocation=holdings,
                recommended_allocation=holdings,
                optimization_method="fallback",
            )

    async def analyze_historical_drawdown(
        self,
        portfolio_holdings: dict[str, float],
        current_net_worth: float,
        current_liquid_assets: float,
        scenario: str = "2020_covid",
    ) -> HistoricalDrawdownAnalysis:
        """
        Analyze historical drawdown using Riskfolio-Lib.
        
        Calculates how much the user's portfolio would have lost during
        historical crisis scenarios. Returns RAW NUMBERS only - interpretation
        and advice generation is the responsibility of Strategist/Presenter.
        
        Args:
            portfolio_holdings: Dictionary of ticker -> weight (0-1)
            current_net_worth: Current total net worth
            current_liquid_assets: Current liquid assets
            scenario: Historical scenario ID ("2020_covid", "2008_gfc", "2022_rate_hike")
            
        Returns:
            HistoricalDrawdownAnalysis with crisis impact metrics
        """
        # Scenario metadata
        scenario_metadata = {
            "2020_covid": {
                "start_date": "2020-02-19",
                "end_date": "2020-03-23",
                "duration_months": 1,
            },
            "2008_gfc": {
                "start_date": "2008-09-15",
                "end_date": "2009-03-09",
                "duration_months": 6,
            },
            "2022_rate_hike": {
                "start_date": "2022-01-03",
                "end_date": "2022-10-12",
                "duration_months": 9,
            },
        }
        
        metadata = scenario_metadata.get(scenario, scenario_metadata["2020_covid"])
        
        # Empty portfolio fallback
        if not portfolio_holdings or current_net_worth == 0:
            return HistoricalDrawdownAnalysis(
                scenario_id=scenario,
                scenario_start_date=metadata["start_date"],
                scenario_end_date=metadata["end_date"],
                scenario_duration_months=metadata["duration_months"],
                current_net_worth=current_net_worth,
                current_liquid_assets=current_liquid_assets,
                portfolio_holdings=portfolio_holdings,
                portfolio_value_at_peak=current_net_worth,
                portfolio_value_at_trough=current_net_worth,
                peak_to_trough_loss_pct=0.0,
                peak_to_trough_loss_amount=0.0,
                worst_month_return_pct=0.0,
                worst_month_loss_amount=0.0,
                liquid_assets_at_trough=current_liquid_assets,
                liquidity_evaporated_amount=0.0,
                liquidity_evaporated_pct=0.0,
                months_to_recover=None,
                recovered=True,
                max_drawdown=0.0,
                volatility_annualized=0.0,
            )
        
        try:
            # Get crisis period returns from MarketDataEngine
            # Pass user's tickers to get actual portfolio performance
            user_tickers = list(portfolio_holdings.keys())
            if self.market_data:
                crisis_returns = await self.market_data.get_crisis_scenario(
                    scenario, tickers=user_tickers
                )
            else:
                crisis_returns = pd.DataFrame()
            
            if crisis_returns.empty:
                # Use fallback drawdown estimates based on scenario
                return self._estimate_drawdown_fallback(
                    portfolio_holdings,
                    current_net_worth,
                    current_liquid_assets,
                    scenario,
                    metadata,
                )
            
            # Filter to available tickers
            tickers = [t for t in portfolio_holdings.keys() if t in crisis_returns.columns]
            if not tickers:
                return self._estimate_drawdown_fallback(
                    portfolio_holdings,
                    current_net_worth,
                    current_liquid_assets,
                    scenario,
                    metadata,
                )
            
            returns_subset = crisis_returns[tickers]
            
            # Normalize weights
            weights_subset = {t: portfolio_holdings[t] for t in tickers}
            total_weight = sum(weights_subset.values())
            if total_weight == 0:
                total_weight = 1.0
            normalized_weights = {k: v / total_weight for k, v in weights_subset.items()}
            weights_array = np.array([normalized_weights[t] for t in tickers])
            
            # Calculate portfolio returns during crisis
            portfolio_returns = (returns_subset * weights_array).sum(axis=1)
            
            # Calculate cumulative returns (wealth path)
            cumulative_returns = (1 + portfolio_returns).cumprod()
            
            # Peak and trough
            peak_value = cumulative_returns.expanding().max()
            trough_idx = (cumulative_returns / peak_value).idxmin()
            trough_value = cumulative_returns.loc[trough_idx] if trough_idx else cumulative_returns.min()
            
            # Peak-to-trough metrics
            peak_to_trough_pct = float(1 - trough_value)  # e.g., 0.35 = 35% loss
            peak_to_trough_amount = current_net_worth * peak_to_trough_pct
            
            # Worst month
            worst_month_return = float(portfolio_returns.min())
            worst_month_loss_amount = current_net_worth * abs(worst_month_return)
            
            # Liquidity impact (assuming liquid assets move with portfolio)
            liquid_at_trough = current_liquid_assets * (1 - peak_to_trough_pct)
            liquidity_evaporated = current_liquid_assets - liquid_at_trough
            liquidity_evaporated_pct = peak_to_trough_pct  # Same as portfolio
            
            # Recovery analysis
            recovered = bool(cumulative_returns.iloc[-1] >= 1.0) if len(cumulative_returns) > 0 else False
            months_to_recover = None
            if not recovered:
                # Find when it recovered (if at all)
                recovery_idx = cumulative_returns[cumulative_returns >= 1.0].first_valid_index()
                if recovery_idx is not None:
                    months_to_recover = int((recovery_idx - cumulative_returns.index[0]).days / 30)
                    recovered = True
            
            # Riskfolio risk metrics
            max_drawdown = 0.0
            volatility = 0.0
            cvar_95 = None
            var_95 = None
            
            if self._has_riskfolio:
                try:
                    # Calculate using Riskfolio functions
                    max_drawdown = float(rp.RiskFunctions.MDD_Abs(portfolio_returns.values))
                    cvar_95 = float(rp.RiskFunctions.CVaR_Hist(
                        returns_subset.values, weights_array, alpha=0.05
                    ))
                    var_95 = float(rp.RiskFunctions.VaR_Hist(
                        returns_subset.values, weights_array, alpha=0.05
                    ))
                except Exception:
                    # Fallback calculation
                    drawdown = (cumulative_returns - peak_value) / peak_value
                    max_drawdown = float(abs(drawdown.min()))
                    cvar_95 = float(np.percentile(portfolio_returns, 5))
            else:
                # Numpy fallback
                drawdown = (cumulative_returns - peak_value) / peak_value
                max_drawdown = float(abs(drawdown.min()))
                cvar_95 = float(np.percentile(portfolio_returns, 5))
            
            volatility = float(portfolio_returns.std() * np.sqrt(252))
            
            return HistoricalDrawdownAnalysis(
                scenario_id=scenario,
                scenario_start_date=metadata["start_date"],
                scenario_end_date=metadata["end_date"],
                scenario_duration_months=metadata["duration_months"],
                current_net_worth=current_net_worth,
                current_liquid_assets=current_liquid_assets,
                portfolio_holdings=normalized_weights,
                portfolio_value_at_peak=current_net_worth,
                portfolio_value_at_trough=current_net_worth * (1 - peak_to_trough_pct),
                peak_to_trough_loss_pct=peak_to_trough_pct,
                peak_to_trough_loss_amount=peak_to_trough_amount,
                worst_month_return_pct=worst_month_return,
                worst_month_loss_amount=worst_month_loss_amount,
                liquid_assets_at_trough=liquid_at_trough,
                liquidity_evaporated_amount=liquidity_evaporated,
                liquidity_evaporated_pct=liquidity_evaporated_pct,
                months_to_recover=months_to_recover,
                recovered=recovered,
                max_drawdown=max_drawdown,
                volatility_annualized=volatility,
                cvar_95=cvar_95,
                var_95=var_95,
            )
            
        except Exception:
            # Fallback on any error
            return self._estimate_drawdown_fallback(
                portfolio_holdings,
                current_net_worth,
                current_liquid_assets,
                scenario,
                metadata,
            )
    
    def _estimate_drawdown_fallback(
        self,
        portfolio_holdings: dict[str, float],
        current_net_worth: float,
        current_liquid_assets: float,
        scenario: str,
        metadata: dict,
    ) -> HistoricalDrawdownAnalysis:
        """
        Fallback drawdown estimation when market data is unavailable.
        
        Uses historical benchmark drawdowns for common asset classes.
        """
        # Historical worst drawdowns by scenario
        scenario_drawdowns = {
            "2020_covid": {
                "SPY": 0.34,  # S&P 500: -34%
                "QQQ": 0.30,  # Nasdaq: -30%
                "BTC-USD": 0.50,  # Bitcoin: -50%
                "default": 0.30,
            },
            "2008_gfc": {
                "SPY": 0.57,  # S&P 500: -57%
                "QQQ": 0.54,  # Nasdaq: -54%
                "BTC-USD": 0.0,  # Didn't exist
                "default": 0.50,
            },
            "2022_rate_hike": {
                "SPY": 0.25,  # S&P 500: -25%
                "QQQ": 0.35,  # Nasdaq: -35%
                "BTC-USD": 0.77,  # Bitcoin: -77%
                "default": 0.25,
            },
        }
        
        drawdowns = scenario_drawdowns.get(scenario, scenario_drawdowns["2020_covid"])
        default_dd = drawdowns.get("default", 0.30)
        
        # Calculate weighted average drawdown
        total_weight = sum(portfolio_holdings.values()) or 1.0
        weighted_drawdown = 0.0
        
        for ticker, weight in portfolio_holdings.items():
            # Normalize weight
            norm_weight = weight / total_weight
            # Get ticker-specific drawdown or default
            ticker_dd = drawdowns.get(ticker, default_dd)
            weighted_drawdown += norm_weight * ticker_dd
        
        if weighted_drawdown == 0:
            weighted_drawdown = default_dd
        
        # Calculate metrics
        peak_to_trough_amount = current_net_worth * weighted_drawdown
        worst_month_pct = weighted_drawdown * 0.6  # Assume 60% happened in worst month
        worst_month_amount = current_net_worth * worst_month_pct
        liquid_at_trough = current_liquid_assets * (1 - weighted_drawdown)
        liquidity_evaporated = current_liquid_assets - liquid_at_trough
        
        return HistoricalDrawdownAnalysis(
            scenario_id=scenario,
            scenario_start_date=metadata["start_date"],
            scenario_end_date=metadata["end_date"],
            scenario_duration_months=metadata["duration_months"],
            current_net_worth=current_net_worth,
            current_liquid_assets=current_liquid_assets,
            portfolio_holdings=portfolio_holdings,
            portfolio_value_at_peak=current_net_worth,
            portfolio_value_at_trough=current_net_worth * (1 - weighted_drawdown),
            peak_to_trough_loss_pct=weighted_drawdown,
            peak_to_trough_loss_amount=peak_to_trough_amount,
            worst_month_return_pct=-worst_month_pct,
            worst_month_loss_amount=worst_month_amount,
            liquid_assets_at_trough=liquid_at_trough,
            liquidity_evaporated_amount=liquidity_evaporated,
            liquidity_evaporated_pct=weighted_drawdown,
            months_to_recover=None,  # Unknown without actual data
            recovered=False,
            max_drawdown=weighted_drawdown,
            volatility_annualized=0.30,  # Estimated crisis volatility
        )

