"""
Quant Agent Data Models.
Strong typing for LLM-friendly context.

Architecture Note:
- These models are the "source of truth" for Quant data structures
- FastAPI uses these via response_model for automatic serialization
- Custom serializers handle numpy types for JSON compatibility
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from vestry.agents.quant.engines.models import (
    HistoricalDrawdownAnalysis,
    RunwayState,
    SpendingRiskAssessment,
)
from vestry.domain.financial_metrics import MetricAvailability
from vestry.domain.health import DataHealthReport


class BurnRate(BaseModel):
    """Monthly burn rate statistics."""

    mean: float = Field(..., description="Average monthly burn rate")
    median: float = Field(..., description="Median monthly burn rate")
    std: float = Field(..., description="Standard deviation")
    mad: float = Field(
        default=0.0, description="Median Absolute Deviation - robust outlier metric"
    )
    volatility: str = Field(
        default="Unknown", description="Volatility level: Low, High, Unknown"
    )


class SurvivalRunway(BaseModel):
    """Income-stable net-burn runway calculation."""

    months: float | None = Field(
        ...,
        description=(
            "Months until liquid assets deplete assuming income continues at the "
            "recent average. Null when the typed state is non-finite."
        ),
    )
    state: RunwayState = Field(
        default=RunwayState.FINITE,
        description="Typed reason the runway is finite, non-depleting, or unavailable",
    )
    horizon_months: int | None = Field(
        default=None,
        description="Proven lower bound when state is beyond_horizon",
    )
    status: str = Field(..., description="Status: Safe, Warning, Critical")
    recommendation: str = Field(
        default="", description="Actionable recommendation based on status"
    )


class CashFlowItem(BaseModel):
    """Single month cash flow entry."""

    period: str = Field(..., description="Period identifier (YYYY-MM)")
    income: float = Field(..., description="Total income for the period")
    expense: float = Field(..., description="Total expenses for the period")
    net: float = Field(..., description="Net cash flow (income - expense)")
    is_partial: bool = Field(
        default=False,
        description="True when the calendar month is incomplete at the analysis as-of date",
    )
    transaction_count: int = Field(
        default=0,
        ge=0,
        description="Posted income/expense transaction count in this period",
    )


class ExpenseOverviewDayCategory(BaseModel):
    """Per-category expense for a single day (overview breakdown)."""

    category_path: str = Field(
        ...,
        description="Ledger category path; used client-side for icon / label",
    )
    amount: float = Field(..., description="Amount in reporting currency that day")
    category_id: str | None = Field(
        default=None,
        description="Ledger category UUID when known; aligns breakdown with transaction rows",
    )
    icon_key: str | None = Field(
        default=None,
        description="Persisted Lucide icon name from Category row; matches transaction list",
    )


class ExpenseOverviewDayPoint(BaseModel):
    """One day in the rolling 30-day expense overview (ledger reporting currency)."""

    date: str = Field(..., description="ISO date YYYY-MM-DD")
    expense: float = Field(..., description="Expense on this calendar day")
    prior_period_expense: float = Field(
        ...,
        description="Expense on the day 30 calendar days earlier (prior rolling window)",
    )
    by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description="Breakdown by category for this day, largest amounts first",
    )
    prior_by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description="Category breakdown for the comparison calendar day (30 days earlier)",
    )


class ExpenseOverviewOneMonth(BaseModel):
    """Daily expense series for the overview 1M tab; computed in LedgerAnalyticsRepository."""

    days: list[ExpenseOverviewDayPoint] = Field(default_factory=list)
    daily_average_expense: float = Field(
        default=0.0,
        description="Mean daily expense across the 30-day window",
    )
    current_window_total_expense: float = Field(
        default=0.0,
        description="Sum of daily expenses in the current 30-day window",
    )
    prior_window_total_expense: float = Field(
        default=0.0,
        description="Sum of daily expenses in the immediately preceding 30-day window",
    )


class IncomeOverviewDayPoint(BaseModel):
    """One day in the rolling 30-day income overview (ledger reporting currency)."""

    date: str = Field(..., description="ISO date YYYY-MM-DD")
    income: float = Field(..., description="Income on this calendar day")
    prior_period_income: float = Field(
        ...,
        description="Income on the day 30 calendar days earlier (prior rolling window)",
    )
    by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description="Breakdown by category for this day, largest amounts first",
    )
    prior_by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description="Category breakdown for the comparison calendar day (30 days earlier)",
    )


class IncomeOverviewOneMonth(BaseModel):
    """Daily income series for the overview 1M tab (mirror of expense overview)."""

    days: list[IncomeOverviewDayPoint] = Field(default_factory=list)
    daily_average_income: float = Field(
        default=0.0,
        description="Mean daily income across the 30-day window",
    )
    current_window_total_income: float = Field(
        default=0.0,
        description="Sum of daily income in the current 30-day window",
    )
    prior_window_total_income: float = Field(
        default=0.0,
        description="Sum of daily income in the immediately preceding 30-day window",
    )


class ExpenseMtdMonthComparison(BaseModel):
    """Current calendar month-to-date expense vs same day-range in the previous month."""

    current_mtd_expense: float = Field(
        default=0.0,
        description="Sum of expenses from month-start through today (reporting currency)",
    )
    prior_mtd_expense: float = Field(
        default=0.0,
        description=(
            "Sum of expenses from prior month 1st through the matching calendar day "
            "(clamped to that month's length)"
        ),
    )


class IncomeMtdMonthComparison(BaseModel):
    """Current calendar month-to-date income vs same day-range in the previous month."""

    current_mtd_income: float = Field(
        default=0.0,
        description="Sum of income from month-start through today (reporting currency)",
    )
    prior_mtd_income: float = Field(
        default=0.0,
        description=(
            "Sum of income from prior month 1st through the matching calendar day "
            "(clamped to that month's length)"
        ),
    )


class ExpenseChartAverages(BaseModel):
    """Pre-computed mean expense for each overview chart tab (from Quant cash-flow / daily rollup)."""

    one_month_daily: float = Field(
        default=0.0,
        description="Mean of the 30 daily expense points (1M tab)",
    )
    three_month: float = Field(
        default=0.0,
        description="Mean monthly expense over the last 3 cash-flow months",
    )
    six_month: float = Field(
        default=0.0,
        description="Mean monthly expense over the last 6 cash-flow months",
    )
    one_year: float = Field(
        default=0.0,
        description="Mean monthly expense over the last 12 cash-flow months",
    )
    all_months: float = Field(
        default=0.0,
        description="Mean monthly expense across all months in the cash-flow series",
    )


class ShockCase(BaseModel):
    """Stress test simulation results."""

    baseline_income: float
    baseline_expense: float
    baseline_net: float
    shock_income: float
    shock_expense: float
    shock_net: float
    shock_burn: float
    income_drop_pct: float
    expense_increase_pct: float
    recovery_months: int | None = None  # Months to recover from shock scenario


class SimulationResult(BaseModel):
    """Discrete expense simulation output."""

    expense_original: float
    expense_currency: str
    reporting_currency: str
    fx_rate_used: float
    expense_reporting_amount: float
    expense_buffered_reporting_amount: float
    safety_margin_pct: float
    liquid_assets_pre: float | None
    liquid_assets_post: float | None
    emergency_coverage_pre_months: float | None
    emergency_coverage_post_months: float | None
    emergency_coverage_pre_state: RunwayState
    emergency_coverage_post_state: RunwayState
    net_burn_runway_pre_months: float | None = None
    net_burn_runway_post_months: float | None = None
    net_burn_runway_pre_state: RunwayState
    net_burn_runway_post_state: RunwayState
    recovery_months_to_restore_spend: float | None = None
    status: str  # Safe, Warning, Critical, Bankrupt


class AssetBreakdownItem(BaseModel):
    account_id: str | None = None
    is_liquid: bool | None = None
    name: str
    value: float
    allocation: float


class LiquidityCoverageMetric(BaseModel):
    """Availability-aware zero-income expense coverage."""

    state: MetricAvailability
    months: float | None
    liquid_assets: float | None
    average_monthly_expense: float | None
    reason: str | None = None


class FinancialStructure(BaseModel):
    """Financial structure analysis from ledger-derived metrics."""

    operational_net_worth: float
    liquidity_coverage: LiquidityCoverageMetric
    debt_quality_score: float  # 0-100, higher = more mortgage vs credit card debt
    mortgage_debt: float
    other_debt: float
    installment_commitments: float = Field(
        default=0.0,
        ge=0,
        description="Remaining installment commitments not yet posted into account balances",
    )
    liquid_assets: float | None
    diagnosis_tags: list[str]


class NetWorth(BaseModel):
    total_assets: float
    total_liabilities: float
    net_worth: float
    reporting_currency: str
    mom_change: float | None = None  # Month-over-month change percentage
    assets_breakdown: list[AssetBreakdownItem]
    financial_structure: FinancialStructure | None = None


class RebalancingTarget(BaseModel):
    asset_class: str
    current_allocation: float
    target_allocation: float
    drift: float
    action: str
    amount: float


class RebalancingResult(BaseModel):
    targets: list[RebalancingTarget]
    total_rebalance_amount: float


class MonteCarloResult(BaseModel):
    """Monte Carlo simulation results with numpy-safe serialization."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    iterations: int
    confidence_interval_95: tuple
    median_outcome: float
    success_rate: float
    simulated_paths: list

    @field_serializer("confidence_interval_95")
    def serialize_confidence_interval(self, v: tuple) -> tuple:
        """Convert numpy floats to Python floats for JSON serialization."""
        return tuple(float(x) if hasattr(x, "item") else x for x in v)

    @field_serializer("simulated_paths")
    def serialize_paths(self, v: list) -> list:
        """Convert numpy floats in paths to Python floats."""
        result = []
        for item in v:
            if isinstance(item, dict):
                result.append(
                    {
                        k: float(val) if hasattr(val, "item") else val
                        for k, val in item.items()
                    }
                )
            else:
                result.append(item)
        return result


class ExpenseSpike(BaseModel):
    period: str
    expense: float
    zscore: float


class DuplicateReviewGroup(BaseModel):
    group_id: str
    canonical_transaction_id: str
    member_transaction_ids: list[str]
    strongest_match_kind: Literal[
        "exact_external_id", "exact_fingerprint", "fuzzy"
    ]
    confidence_tier: Literal["high", "review_only"]
    confidence: float = Field(ge=0.0, le=1.0)
    disposition: Literal["manual_review", "suppressed_recurring_pattern"]
    representative_date: str
    representative_description: str
    representative_amount: float
    currency: str
    evidence_codes: list[str]


class AnomalyReport(BaseModel):
    monthly_expense_spikes: list[ExpenseSpike]
    duplicate_review_groups: list[DuplicateReviewGroup]


class CategorySummary(BaseModel):
    """One explicitly scoped category aggregation row."""

    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    amount: float
    currency: str
    category_view: Literal["root", "leaf", "full_path"]


class MonthlySnapshot(BaseModel):
    """Monthly net worth snapshot for trend visualization."""

    month: str  # Format: "Jan", "Feb", etc.
    net_worth: float


class CategoryMatrixCell(BaseModel):
    """A single category x month cell, in reporting currency."""

    period: str = Field(..., description="Period identifier (YYYY-MM)")
    income: float = Field(
        default=0.0, description="Income total for this category in the period"
    )
    expense: float = Field(
        default=0.0, description="Expense total for this category in the period"
    )
    expense_mom_pct: float | None = Field(
        default=None,
        description=(
            "Month-over-month expense change percentage vs previous month; null "
            "when the previous month has no comparable expense"
        ),
    )


class CategoryMatrixRow(BaseModel):
    """One category row in the Accounts overview matrix (subtree rollup)."""

    category_id: str | None = Field(
        default=None, description="Category id; null for the Uncategorized bucket"
    )
    category_name: str = Field(..., description="Leaf/parent category display name")
    category_path: str = Field(..., description="Full path joined by ' / '")
    parent_id: str | None = Field(
        default=None, description="Parent category id for client-side tree building"
    )
    type: str = Field(..., description="income or expense (matrix section)")
    icon_key: str | None = Field(default=None, description="Optional icon key")
    depth: int = Field(
        default=0, ge=0, description="Depth in the category tree (0 = root)"
    )
    monthly: list[CategoryMatrixCell] = Field(
        default_factory=list, description="Cells aligned 1:1 with months[]"
    )


class CategoryMatrixResponse(BaseModel):
    """Category x month matrix for the Accounts overview page."""

    months: list[str] = Field(
        default_factory=list, description="Ordered month labels (YYYY-MM)"
    )
    currency: str = Field(..., description="Reporting currency")
    cash_series: list[float | None] = Field(
        default_factory=list,
        description="Approx. liquid cash at each month-end, aligned to months[]",
    )
    net_series: list[float] = Field(
        default_factory=list,
        description="Net flow (income - expense) per month, aligned to months[]",
    )
    burn_series: list[float] = Field(
        default_factory=list,
        description=(
            "Trailing-window avg net burn per month (mean of per-month "
            "max(expense - income, 0)), aligned to months[]"
        ),
    )
    expense_mom_pct_series: list[float | None] = Field(
        default_factory=list,
        description=(
            "Month-over-month total expense change percentage, aligned to months[]; "
            "None when the prior month has no comparable expense"
        ),
    )
    gross_runway_series: list[float | None] = Field(
        default_factory=list,
        description=(
            "Months of cash / trailing avg expense (liquidity coverage). "
            "None when there is no spend (never depletes). Aligned to months[]"
        ),
    )
    net_runway_series: list[float | None] = Field(
        default_factory=list,
        description=(
            "Months of cash / trailing avg net burn (survival-runway basis). "
            "None when net burn is zero (surplus). Aligned to months[]"
        ),
    )
    stable_runway_series: list[float | None] = Field(
        default_factory=list,
        description=(
            "Months of cash / average net burn after income offsets expenses. "
            "None when average net flow is non-negative. Aligned to months[]"
        ),
    )
    rows: list[CategoryMatrixRow] = Field(
        default_factory=list, description="Category rows with subtree rollups"
    )


class AccountActivityDayPoint(BaseModel):
    """One calendar day of gross flow through a single ledger account (reporting currency)."""

    date: str = Field(..., description="ISO date YYYY-MM-DD")
    gross_flow_base: float = Field(
        ...,
        description="Total gross activity through the account that day in reporting currency",
    )
    transaction_count: int = Field(
        ...,
        ge=0,
        description="Distinct journal entries or legacy transactions counted that day",
    )


class AccountActivitySeries(BaseModel):
    """Daily activity series for account detail; computed in LedgerAnalyticsRepository / Quant SQL path."""

    reporting_currency: str
    account_id: str
    days: list[AccountActivityDayPoint]
    period_total_gross: float
    today_vs_yesterday_delta: float
    half_over_half_trend_pct: float | None = None


class ResilienceFloor(BaseModel):
    """Liquidity stress floor derived from necessary expenses and known near-term obligations."""

    value: float = Field(..., description="Safety floor value in reporting currency")
    currency: str = Field(..., description="Ledger reporting currency")
    necessary_monthly_expense: float = Field(
        ...,
        description="Average monthly necessary expense in reporting currency",
    )
    target_months: float = Field(
        ...,
        description="Target number of months to keep covered",
    )
    upcoming_deterministic_payments_30d: float = Field(
        ...,
        description="Known subscription payments due in the next 30 days",
    )
    minimum_debt_service_30d: float = Field(
        ...,
        description="Minimum credit-card and installment service due in the next 30 days",
    )
    horizon_days: int = Field(
        default=30, description="Forward-looking obligation window"
    )
    as_of: str = Field(..., description="ISO date used as the floor calculation anchor")
    method: str = Field(..., description="Human-readable calculation method")


class QuantMetrics(BaseModel):
    """Aggregated Quant metrics for deep scan."""

    burn_rate: BurnRate
    survival_runway: SurvivalRunway
    cash_flow: list[CashFlowItem]
    shock_case: ShockCase
    top_expenses: list[CategorySummary]
    income_summary: list[CategorySummary]

    # New typed fields
    net_worth: NetWorth | None = None
    rebalancing: RebalancingResult | None = None
    monte_carlo: MonteCarloResult | None = None
    anomalies: AnomalyReport | None = None
    historical_drawdown: HistoricalDrawdownAnalysis | None = None

    # Legacy/Optional fields
    liquid_assets_breakdown: dict[str, Any] | None = None
    avg_monthly_income: float | None = None
    avg_monthly_expense: float | None = None
    avg_monthly_net_flow: float | None = None
    resilience_floor: ResilienceFloor | None = None

    # Derived metrics (calculated in Quant, not in frontend)
    savings_rate_ratio: float | None = Field(
        default=None,
        description="Savings divided by income as a ratio (0.2 means 20%)",
    )
    savings_rate_percent: float | None = Field(
        default=None,
        description="Savings divided by income in percentage points (20.0 means 20%)",
    )

    # Historical data for trend visualization
    monthly_snapshots: list[MonthlySnapshot] | None = None

    # Per-account daily gross (optional; when /quant/deepscan includes account_id)
    account_activity: AccountActivitySeries | None = None

    # Overview expense chart (1M daily from ledger SQL; multi-month means from cash_flow)
    expense_overview_1m: ExpenseOverviewOneMonth | None = None
    income_overview_1m: IncomeOverviewOneMonth | None = None
    expense_chart_averages: ExpenseChartAverages | None = None
    expense_mtd_month: ExpenseMtdMonthComparison | None = None
    income_mtd_month: IncomeMtdMonthComparison | None = None


class QuantReport(BaseModel):
    """
    Complete Quant Analysis Report.

    This is the canonical response model for /quant/deepscan endpoint.
    FastAPI uses this via response_model for automatic JSON serialization.
    """

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        ser_json_inf_nan="constants",  # Serialize Inf/NaN as JSON constants
    )

    focus: str = "Financial Health"
    metrics: QuantMetrics
    meta: dict[str, Any] = Field(
        default_factory=dict, description="Metadata (timestamp, tx_count, etc.)"
    )
    issues: list[str] = Field(
        default_factory=list, description="Data integrity warnings"
    )


class SpendingSimulationReport(BaseModel):
    """
    Report for discrete spending simulation.
    Used by ChatAnalysisService.

    v2.0: Now includes comprehensive risk_assessment from CashFlowEngine.
    """

    simulation: SimulationResult
    metrics: dict[str, Any]  # Legacy field for backward compatibility
    risk_assessment: SpendingRiskAssessment | None = None  # v2.0: Full risk analysis


# =============================================================================
# SDUI v2: Combined Result with Health Report
# =============================================================================


class QuantResultWithHealth(BaseModel):
    """
    Combined Quant result with data health metadata.

    This is the new return type for Quant.execute() in SDUI v2 architecture.
    Enables graceful degradation based on health status instead of exceptions.

    Usage:
        result = await quant.execute_with_health(directives)
        if result.health.is_critical():
            return presenter.render_system_error(result.health)
        elif result.health.needs_onboarding():
            return presenter.render_onboarding(result.health)
        else:
            # Normal flow with optional warning
            ...
    """

    report: QuantReport | SpendingSimulationReport
    """The actual analysis report (may be partial or empty)."""

    health: DataHealthReport
    """Health metadata for Pipeline routing decisions."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
