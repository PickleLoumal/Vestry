"""
Engine-specific data models for financial calculations.

These models represent the structured output from professional financial engines,
replacing hardcoded calculations with industry-standard metrics.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RunwayState(StrEnum):
    """Why a runway month value is present or absent."""

    FINITE = "finite"
    NOT_DEPLETING = "not_depleting"
    BEYOND_HORIZON = "beyond_horizon"
    DEPLETED = "depleted"
    UNAVAILABLE = "unavailable"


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
    """Deterministic runway projection with sensitivity bands."""

    model_config = ConfigDict(strict=True)

    base_scenario_months: float | None = Field(
        ..., description="Finite runway in the base scenario; null otherwise"
    )
    base_scenario_state: RunwayState = Field(
        RunwayState.FINITE,
        description="Typed depletion state for the base scenario",
    )
    projection_horizon_months: int | None = Field(
        None,
        description="Maximum simulated months when a state is beyond_horizon",
    )
    optimistic_scenario_months: float | None = Field(None, description="Runway in optimistic scenario")
    optimistic_scenario_state: RunwayState = Field(
        RunwayState.UNAVAILABLE,
        description="Typed depletion state for the optimistic scenario",
    )
    pessimistic_scenario_months: float | None = Field(None, description="Runway in pessimistic scenario")
    pessimistic_scenario_state: RunwayState = Field(
        RunwayState.UNAVAILABLE,
        description="Typed depletion state for the pessimistic scenario",
    )
    bankruptcy_probability: float = Field(..., ge=0, le=1, description="Probability of bankruptcy (0-1)")
    status: str = Field(..., description="Current status: SAFE, WARNING, CRITICAL, BANKRUPT")
    recommendation: str = Field("", description="Actionable recommendation based on status")
    monthly_paths: list[dict[str, Any]] = Field(
        default_factory=list, description="Monthly projection paths"
    )
    
    @property
    def months_until_zero(self) -> float | None:
        """Alias for base_scenario_months for backward compatibility."""
        return self.base_scenario_months


class LifeEventImpact(BaseModel):
    """Impact analysis of a life event on financial runway."""

    model_config = ConfigDict(strict=True)

    event_type: str = Field(..., description="Event type: job_loss, child_birth, retirement, income_shock, etc.")
    runway_before: float | None = Field(..., description="Finite runway before event")
    runway_before_state: RunwayState = Field(
        RunwayState.FINITE, description="Pre-event depletion state"
    )
    runway_after: float | None = Field(..., description="Finite runway after event")
    runway_after_state: RunwayState = Field(
        RunwayState.FINITE, description="Post-event depletion state"
    )
    impact_months: float | None = Field(
        ..., description="Finite runway change; null when either side is non-finite"
    )
    monthly_impact: float = Field(0.0, description="Monthly cash flow impact (negative = loss)")
    recovery_months: int = Field(0, description="Estimated months to recover")
    status_change: str | None = Field(None, description="Status change (e.g., 'SAFE -> WARNING')")


class MacroContext(BaseModel):
    """Macroeconomic context for financial modeling."""

    model_config = ConfigDict(strict=True)

    inflation_rate: float | None = Field(
        None, description="Current inflation rate as a decimal ratio (0.025 = 2.5%)"
    )
    risk_free_rate: float | None = Field(
        None, description="Treasury yield as a decimal ratio (0.045 = 4.5%)"
    )
    gdp_growth: float | None = Field(
        None, description="GDP growth as a decimal ratio (0.02 = 2%)"
    )
    fx_rates: dict[str, float] = Field(default_factory=dict, description="FX rates vs reporting currency")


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


class SpendingRiskAssessment(BaseModel):
    """
    Comprehensive risk assessment for spending decisions.
    
    Aggregates multiple risk dimensions using professional metrics from Riskfolio-Lib.
    This model provides the "Bull Case" and "Bear Case" data for Strategist synthesis.
    
    Architecture Note:
    - Calculated by CashFlowEngine.simulate_spending_with_risk()
    - Uses existing engine calculations (no new logic)
    - Strategist interprets these numbers into advice
    """
    
    model_config = ConfigDict(strict=True)
    
    # === Core Simulation Results ===
    expense_amount: float = Field(..., description="Expense amount in reporting currency")
    expense_currency: str = Field(..., description="Original expense currency")
    liquid_assets_pre: float = Field(..., description="Liquid assets before expense")
    liquid_assets_post: float = Field(..., description="Liquid assets after expense")
    emergency_coverage_pre_months: float | None = Field(
        ...,
        description=(
            "Zero-income emergency coverage before the candidate expense: liquid "
            "assets / average monthly expenses."
        ),
    )
    emergency_coverage_post_months: float | None = Field(
        ...,
        description=(
            "Zero-income emergency coverage after the candidate expense: post-spend "
            "liquid assets / average monthly expenses."
        ),
    )
    emergency_coverage_pre_state: RunwayState = Field(
        ..., description="Pre-spend zero-income coverage state"
    )
    emergency_coverage_post_state: RunwayState = Field(
        ..., description="Post-spend zero-income coverage state"
    )
    net_burn_runway_pre_months: float | None = Field(
        ...,
        description=(
            "Income-stable runway before the candidate expense: liquid assets / "
            "positive average monthly net burn. Null when assets do not deplete."
        ),
    )
    net_burn_runway_post_months: float | None = Field(
        ...,
        description=(
            "Income-stable runway after the candidate expense: post-spend liquid "
            "assets / positive average monthly net burn. Null when assets do not deplete."
        ),
    )
    net_burn_runway_pre_state: RunwayState = Field(
        ..., description="Pre-spend income-stable depletion state"
    )
    net_burn_runway_post_state: RunwayState = Field(
        ..., description="Post-spend income-stable depletion state"
    )
    recovery_months_to_restore_spend: float | None = Field(
        None,
        description=(
            "Months of positive average net flow required to restore the candidate "
            "spend amount. Null when average net flow is not positive."
        ),
    )
    status: str = Field(..., description="Status: Safe, Warning, Critical, Bankrupt")
    
    # === Concentration Risk (KEY INDICATOR) ===
    concentration_ratio: float = Field(
        ..., 
        ge=0, 
        le=1, 
        description="Expense as fraction of net worth (0-1). >0.2 = high risk"
    )
    concentration_risk_level: str = Field(
        ..., 
        description="Low (<10%), Medium (10-20%), High (20-50%), Extreme (>50%)"
    )
    
    # === Opportunity Cost (10-year projection) ===
    opportunity_cost_10yr: float = Field(
        ..., 
        description="Projected value if invested instead (10yr, 7% annual return)"
    )
    opportunity_cost_ratio: float = Field(
        ..., 
        description="Opportunity cost / expense amount ratio"
    )
    
    # === Liquidity Impact ===
    liquidity_coverage_pre: float | None = Field(
        ..., description="Finite months of expenses covered before; null otherwise"
    )
    liquidity_coverage_post: float | None = Field(
        ..., description="Finite months of expenses covered after; null otherwise"
    )
    emergency_fund_status: str = Field(
        ..., 
        description="Healthy (>6mo), Adequate (3-6mo), Low (<3mo), Critical (<1mo)"
    )
    
    # === Financial Health Context ===
    net_worth: float = Field(..., description="Current net worth")
    savings_rate_ratio: float | None = Field(
        None,
        description="Monthly savings divided by income as a ratio (0.2 means 20%)",
    )
    savings_rate_percent: float | None = Field(
        None,
        description="Monthly savings divided by income in percentage points",
    )
    debt_quality_score: float | None = Field(None, description="Debt quality score (0-100)")
    
    # === Monte Carlo Risk (if available) ===
    success_rate_pre: float | None = Field(None, description="60-month survival probability before")
    success_rate_post: float | None = Field(None, description="60-month survival probability after")
    success_rate_impact: float | None = Field(None, description="Change in success rate")
    
    # === Summary Flags for Strategist ===
    bull_factors: list[str] = Field(
        default_factory=list, 
        description="Reasons supporting the purchase"
    )
    bear_factors: list[str] = Field(
        default_factory=list, 
        description="Reasons against the purchase"
    )
    recommendation: str = Field(
        ..., 
        description="Overall recommendation: Approve, Caution, Reject"
    )
    
    # === LaTeX Formulas for Strategist ===
    formulas: dict[str, str] = Field(
        default_factory=dict,
        description="LaTeX formulas for key calculations (e.g., opportunity_cost, concentration_ratio)"
    )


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
