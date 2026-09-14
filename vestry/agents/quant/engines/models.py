"""
Engine-specific data models for financial calculations.

These models represent the structured output from professional financial engines,
replacing hardcoded calculations with industry-standard metrics.
"""

from __future__ import annotations

import math
from datetime import date
from enum import StrEnum
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    model_validator,
)
from pydantic_core import core_schema


class RunwayState(StrEnum):
    """Why a runway month value is present or absent.

    The JSON boundary uses these string values. Strict in-process models still
    accept the dumped value so a tool result can be serialized and revalidated
    without a second state vocabulary.
    """

    FINITE = "finite"
    NOT_DEPLETING = "not_depleting"
    BEYOND_HORIZON = "beyond_horizon"
    DEPLETED = "depleted"
    UNAVAILABLE = "unavailable"

    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        _source_type: Any,
        _handler: GetCoreSchemaHandler,
    ) -> core_schema.CoreSchema:
        return core_schema.enum_schema(
            cls,
            list(cls),
            sub_type="str",
            ref=f"{cls.__module__}.{cls.__qualname__}",
            strict=False,
        )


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

    model_config = ConfigDict(strict=True, allow_inf_nan=False)

    base_scenario_months: float | None = Field(
        ..., ge=0, description="Finite runway in the base scenario; null otherwise"
    )
    base_scenario_state: RunwayState = Field(
        RunwayState.FINITE,
        description="Typed depletion state for the base scenario",
    )
    projection_horizon_months: int | None = Field(
        None,
        ge=1,
        description="Maximum simulated months when a state is beyond_horizon",
    )
    optimistic_scenario_months: float | None = Field(
        None,
        ge=0,
        description="Runway in optimistic scenario",
    )
    optimistic_scenario_state: RunwayState = Field(
        RunwayState.UNAVAILABLE,
        description="Typed depletion state for the optimistic scenario",
    )
    pessimistic_scenario_months: float | None = Field(
        None,
        ge=0,
        description="Runway in pessimistic scenario",
    )
    pessimistic_scenario_state: RunwayState = Field(
        RunwayState.UNAVAILABLE,
        description="Typed depletion state for the pessimistic scenario",
    )
    status: Literal[
        "SAFE", "WARNING", "CRITICAL", "BANKRUPT", "UNAVAILABLE"
    ] = Field(
        ...,
        description="Current runway status",
    )
    recommendation: str = Field("", description="Actionable recommendation based on status")
    monthly_paths: list[dict[str, Any]] = Field(
        default_factory=list, description="Monthly projection paths"
    )

    @model_validator(mode="after")
    def validate_scenario_states(self) -> RunwayProjection:
        if self.status == "UNAVAILABLE":
            if any(
                state is not RunwayState.UNAVAILABLE
                for state in (
                    self.base_scenario_state,
                    self.optimistic_scenario_state,
                    self.pessimistic_scenario_state,
                )
            ):
                raise ValueError("unavailable runway requires unavailable states")
        for label, months, state in (
            ("base", self.base_scenario_months, self.base_scenario_state),
            (
                "optimistic",
                self.optimistic_scenario_months,
                self.optimistic_scenario_state,
            ),
            (
                "pessimistic",
                self.pessimistic_scenario_months,
                self.pessimistic_scenario_state,
            ),
        ):
            if state in {RunwayState.FINITE, RunwayState.DEPLETED}:
                if months is None:
                    raise ValueError(f"{label} runway state requires months")
            elif months is not None:
                raise ValueError(f"{label} non-finite runway cannot contain months")
            if (
                state is RunwayState.BEYOND_HORIZON
                and self.projection_horizon_months is None
            ):
                raise ValueError(
                    f"{label} beyond-horizon runway requires a projection horizon"
                )
        return self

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
    recovery_months: int | None = Field(0, description="Estimated months to recover")
    status_change: str | None = Field(None, description="Status change (e.g., 'SAFE -> WARNING')")


class MacroObservation(BaseModel):
    """One dated provider observation with explicit metric and entity identity."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)

    metric_id: Literal["inflation_rate", "risk_free_rate", "gdp_growth"]
    value_ratio: float = Field(
        description="Provider-normalized decimal ratio (0.025 = 2.5%)"
    )
    unit: Literal["ratio"] = "ratio"
    entity_id: str = Field(min_length=1)
    observation_date: str = Field(min_length=1)
    provider: Literal["openbb"] = "openbb"
    source_key: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_observation_date(self) -> MacroObservation:
        date.fromisoformat(self.observation_date)
        return self


class MacroContext(BaseModel):
    """Dated macroeconomic observations from one provider retrieval."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)

    observations: list[MacroObservation] = Field(default_factory=list)
    source: Literal["openbb", "unavailable"] = "unavailable"
    retrieved_at: str | None = Field(
        None,
        description="UTC timestamp when the provider response was retrieved",
    )
    source_issues: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_observation_identity(self) -> MacroContext:
        metric_ids = [observation.metric_id for observation in self.observations]
        if len(metric_ids) != len(set(metric_ids)):
            raise ValueError("macro observations must contain unique metric ids")
        if self.source == "unavailable" and self.observations:
            raise ValueError("unavailable macro context cannot contain observations")
        if self.source == "openbb" and not self.observations:
            raise ValueError("OpenBB macro context requires at least one observation")
        return self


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
    """Historical drawdown analysis with explicit source methodology.

    The engine owns numerical scenario results. Interpretation and user-facing
    advice remain responsibilities of downstream presentation layers.
    """

    model_config = ConfigDict(strict=True, allow_inf_nan=False)

    # === Scenario Metadata ===
    scenario_id: str = Field(
        ...,
        description="Scenario identifier (for example, 2020_covid or 2008_gfc)",
    )
    scenario_start_date: str = Field(..., description="Crisis start date (ISO format)")
    scenario_end_date: str = Field(..., description="Crisis end date (ISO format)")
    scenario_duration_months: int = Field(
        ..., ge=0, description="Duration of crisis in months"
    )

    # === Current Portfolio State (input) ===
    current_net_worth: float = Field(..., ge=0, description="Current net worth")
    current_liquid_assets: float = Field(
        ..., ge=0, description="Current liquid assets"
    )
    portfolio_holdings: dict[str, float] = Field(
        default_factory=dict, description="Portfolio holdings (ticker -> weight, 0-1)"
    )

    # === Crisis Impact Metrics (the key numbers) ===
    # Peak-to-trough analysis
    portfolio_value_at_peak: float = Field(
        ..., ge=0, description="Portfolio value at pre-crisis peak"
    )
    portfolio_value_at_trough: float = Field(
        ..., ge=0, description="Portfolio value at crisis bottom"
    )
    peak_to_trough_loss_pct: float = Field(
        ...,
        ge=0,
        le=1,
        description="Peak-to-trough loss ratio (0.35 = 35%)",
    )
    peak_to_trough_loss_amount: float = Field(
        ..., ge=0, description="Peak-to-trough loss in absolute amount"
    )

    # Worst single month
    worst_month_return_pct: float = Field(
        ...,
        ge=-1,
        le=1,
        description="Worst month return ratio (for example, -0.20)",
    )
    worst_month_loss_amount: float = Field(
        ..., ge=0, description="Worst month loss in absolute amount"
    )

    # === Liquidity Impact (for "蒸发" calculation) ===
    liquid_assets_at_trough: float = Field(
        ..., ge=0, description="Remaining liquid assets at crisis bottom"
    )
    liquidity_evaporated_amount: float = Field(
        ..., ge=0, description="Liquidity evaporated in absolute amount"
    )
    liquidity_evaporated_pct: float = Field(
        ..., ge=0, le=1, description="Liquidity evaporated ratio"
    )

    # === Recovery Metrics ===
    months_to_recover: int | None = Field(
        None,
        ge=0,
        description="Months to recover to pre-crisis level (None if not recovered)",
    )
    recovered: bool = Field(
        False,
        description="Whether portfolio recovered to its pre-crisis level",
    )

    # === Riskfolio Risk Metrics ===
    max_drawdown: float = Field(
        ..., ge=0, le=1, description="Maximum drawdown ratio from Riskfolio"
    )
    volatility_annualized: float = Field(
        ..., ge=0, description="Annualized volatility ratio during crisis"
    )
    cvar_95: float | None = Field(
        None,
        description="95% Conditional Value at Risk",
    )
    var_95: float | None = Field(None, description="95% VaR (Value at Risk)")
    calculation_method: Literal[
        "historical_returns", "benchmark_estimate", "no_position"
    ] = Field(
        ...,
        description="Whether the result used observed returns or a bounded estimate",
    )
    source_issues: list[str] = Field(
        default_factory=list,
        description="Stable source limitations affecting result availability",
    )

    @model_validator(mode="after")
    def validate_drawdown_identity(self) -> HistoricalDrawdownAnalysis:
        start = date.fromisoformat(self.scenario_start_date)
        end = date.fromisoformat(self.scenario_end_date)
        if start > end:
            raise ValueError("drawdown scenario date range is inverted")
        total_weight = sum(self.portfolio_holdings.values())
        if any(weight < 0 for weight in self.portfolio_holdings.values()):
            raise ValueError("drawdown portfolio weights must be non-negative")
        if self.portfolio_holdings and not math.isclose(
            total_weight,
            1.0,
            rel_tol=0.0,
            abs_tol=1e-6,
        ):
            raise ValueError("drawdown portfolio weights must sum to 1")
        if self.calculation_method == "benchmark_estimate" and not self.source_issues:
            raise ValueError("benchmark estimates require a source issue")
        return self
