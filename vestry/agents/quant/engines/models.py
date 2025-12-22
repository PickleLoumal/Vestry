"""
Engine-specific data models for financial calculations.

These models represent the structured output from professional financial engines,
replacing hardcoded calculations with industry-standard metrics.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DebtProfile(BaseModel):
    """Comprehensive debt analysis using DSCR and amortization."""

    model_config = ConfigDict(strict=True)

    monthly_mortgage_payment: float = Field(..., description="Monthly mortgage payment")
    total_debt_service: float = Field(..., description="Total monthly debt service (mortgage + other)")
    dscr: float = Field(..., description="Debt Service Coverage Ratio (Income / Debt Service)")
    quality_score: float = Field(..., ge=0, le=100, description="Debt quality score (0-100)")
    amortization_schedule: list[dict[str, Any]] = Field(
        default_factory=list, description="Full amortization schedule"
    )


class PortfolioRiskMetrics(BaseModel):
    """Portfolio risk metrics from Riskfolio-Lib."""

    model_config = ConfigDict(strict=True)

    cvar_95: float = Field(..., description="Conditional Value at Risk (95% confidence)")
    var_95: float | None = Field(None, description="Value at Risk (95% confidence)")
    max_drawdown: float = Field(..., description="Maximum drawdown")
    volatility: float = Field(..., description="Portfolio volatility (annualized)")
    sharpe_ratio: float | None = Field(None, description="Sharpe ratio")
    correlation_matrix: dict[str, dict[str, float]] | None = Field(
        None, description="Asset correlation matrix"
    )


class StressTestResult(BaseModel):
    """Stress test results for historical scenarios."""

    model_config = ConfigDict(strict=True)

    scenario: str = Field(..., description="Scenario name (e.g., '2008_gfc', '2020_covid')")
    portfolio_return: float = Field(..., description="Portfolio return during scenario")
    max_drawdown: float = Field(..., description="Maximum drawdown during scenario")
    recovery_months: int | None = Field(None, description="Months to recover to pre-crisis level")
    worst_month_return: float = Field(..., description="Worst single month return")


class RunwayProjection(BaseModel):
    """Multi-scenario runway projection from Cashflower."""

    model_config = ConfigDict(strict=True)

    base_scenario_months: float = Field(..., description="Runway in base scenario")
    optimistic_scenario_months: float | None = Field(None, description="Runway in optimistic scenario")
    pessimistic_scenario_months: float | None = Field(None, description="Runway in pessimistic scenario")
    bankruptcy_probability: float = Field(..., ge=0, le=1, description="Probability of bankruptcy (0-1)")
    status: str = Field(..., description="Current status: SAFE, WARNING, CRITICAL, BANKRUPT")
    recommendation: str = Field("", description="Actionable recommendation based on status")
    monthly_paths: list[dict[str, Any]] = Field(
        default_factory=list, description="Monthly projection paths"
    )
    
    @property
    def months_until_zero(self) -> float:
        """Alias for base_scenario_months for backward compatibility."""
        return self.base_scenario_months


class LifeEventImpact(BaseModel):
    """Impact analysis of a life event on financial runway."""

    model_config = ConfigDict(strict=True)

    event_type: str = Field(..., description="Event type: job_loss, child_birth, retirement, income_shock, etc.")
    runway_before: float = Field(..., description="Runway before event (months)")
    runway_after: float = Field(..., description="Runway after event (months)")
    impact_months: float = Field(..., description="Change in runway (negative = reduction)")
    monthly_impact: float = Field(0.0, description="Monthly cash flow impact (negative = loss)")
    recovery_months: int = Field(0, description="Estimated months to recover")
    status_change: str | None = Field(None, description="Status change (e.g., 'SAFE -> WARNING')")


class MacroContext(BaseModel):
    """Macroeconomic context for financial modeling."""

    model_config = ConfigDict(strict=True)

    inflation_rate: float | None = Field(None, description="Current inflation rate (CPI)")
    risk_free_rate: float | None = Field(None, description="Risk-free rate (Treasury yield)")
    gdp_growth: float | None = Field(None, description="GDP growth rate")
    fx_rates: dict[str, float] = Field(default_factory=dict, description="FX rates vs base currency")


class AllocationRecommendation(BaseModel):
    """Optimized asset allocation recommendation."""

    model_config = ConfigDict(strict=True)

    current_allocation: dict[str, float] = Field(..., description="Current asset allocation")
    recommended_allocation: dict[str, float] = Field(..., description="Recommended allocation")
    rebalancing_actions: list[dict[str, Any]] = Field(
        default_factory=list, description="Specific rebalancing actions"
    )
    expected_return: float | None = Field(None, description="Expected portfolio return")
    expected_risk: float | None = Field(None, description="Expected portfolio risk (volatility)")
    optimization_method: str = Field(..., description="Method used: risk_parity, min_cvar, max_sharpe")


class HistoricalDrawdownAnalysis(BaseModel):
    """
    Historical drawdown analysis using Riskfolio-Lib.
    
    This model contains RAW NUMERICAL DATA only.
    Human-readable advice generation is the responsibility of Strategist/Presenter layers.
    
    Quant provides: Numbers
    Strategist interprets: Meaning
    Presenter formats: "虽然你净资产200万，但在2020年这种行情下，你一个月会蒸发40万流动性"
    """

    model_config = ConfigDict(strict=True)

    # === Scenario Metadata ===
    scenario_id: str = Field(..., description="Scenario identifier (e.g., '2020_covid', '2008_gfc')")
    scenario_start_date: str = Field(..., description="Crisis start date (ISO format)")
    scenario_end_date: str = Field(..., description="Crisis end date (ISO format)")
    scenario_duration_months: int = Field(..., description="Duration of crisis in months")
    
    # === Current Portfolio State (input) ===
    current_net_worth: float = Field(..., description="Current net worth")
    current_liquid_assets: float = Field(..., description="Current liquid assets")
    portfolio_holdings: dict[str, float] = Field(
        default_factory=dict, description="Portfolio holdings (ticker -> weight, 0-1)"
    )
    
    # === Crisis Impact Metrics (the key numbers) ===
    # Peak-to-trough analysis
    portfolio_value_at_peak: float = Field(..., description="Portfolio value at pre-crisis peak")
    portfolio_value_at_trough: float = Field(..., description="Portfolio value at crisis bottom")
    peak_to_trough_loss_pct: float = Field(..., description="Peak-to-trough loss percentage (0-1, e.g., 0.35 = 35%)")
    peak_to_trough_loss_amount: float = Field(..., description="Peak-to-trough loss in absolute amount")
    
    # Worst single month
    worst_month_return_pct: float = Field(..., description="Worst month return percentage (negative, e.g., -0.20)")
    worst_month_loss_amount: float = Field(..., description="Worst month loss in absolute amount")
    
    # === Liquidity Impact (for "蒸发" calculation) ===
    liquid_assets_at_trough: float = Field(..., description="Remaining liquid assets at crisis bottom")
    liquidity_evaporated_amount: float = Field(..., description="Liquidity evaporated in absolute amount")
    liquidity_evaporated_pct: float = Field(..., description="Liquidity evaporated percentage (0-1)")
    
    # === Recovery Metrics ===
    months_to_recover: int | None = Field(None, description="Months to recover to pre-crisis level (None if not recovered)")
    recovered: bool = Field(False, description="Whether portfolio recovered to pre-crisis level")
    
    # === Riskfolio Risk Metrics ===
    max_drawdown: float = Field(..., description="Maximum drawdown from Riskfolio (0-1)")
    volatility_annualized: float = Field(..., description="Annualized volatility during crisis")
    cvar_95: float | None = Field(None, description="95% CVaR (Conditional Value at Risk)")
    var_95: float | None = Field(None, description="95% VaR (Value at Risk)")

