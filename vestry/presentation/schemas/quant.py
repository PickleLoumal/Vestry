"""
Quant metrics schemas.

Pydantic models for quantitative analysis results.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vestry.agents.quant.engines.models import RunwayState
from vestry.domain.financial_metrics import MetricAvailability


class AssetClass(BaseModel):
    """Asset class allocation."""

    model_config = ConfigDict(strict=True)

    account_id: str | None = None
    is_liquid: bool | None = None

    name: str = Field(..., description="Asset class name (e.g., 'Equities', 'Bonds')")
    value: float = Field(..., description="Total value in reporting currency")
    allocation: float = Field(
        ...,
        ge=0,
        le=1,
        description="Allocation percentage as decimal (0-1)",
    )


class LiquidityCoverageMetric(BaseModel):
    """Availability-aware zero-income expense coverage."""

    model_config = ConfigDict(strict=True)

    state: MetricAvailability
    months: float | None
    liquid_assets: float | None
    average_monthly_expense: float | None
    reason: str | None = None


class FinancialStructure(BaseModel):
    """Financial structure analysis from ledger-derived metrics."""

    model_config = ConfigDict(strict=True)

    operational_net_worth: float = Field(
        ..., description="Net worth excluding mortgage debt (operational capital)"
    )
    liquidity_coverage: LiquidityCoverageMetric
    debt_quality_score: float = Field(
        ...,
        ge=0,
        le=100,
        description="Debt quality score (0-100): higher = more mortgage vs credit card debt",
    )
    mortgage_debt: float = Field(..., description="Total mortgage debt amount")
    other_debt: float = Field(
        ..., description="Total non-mortgage debt (credit cards, loans)"
    )
    installment_commitments: float = Field(
        default=0.0,
        ge=0,
        description="Remaining installment commitments not yet posted into account balances",
    )
    liquid_assets: float | None = Field(
        ...,
        description="Explicitly liquid positive balances; null if any included asset is unclassified",
    )
    diagnosis_tags: list[str] = Field(
        default_factory=list,
        description="Descriptive financial tags (e.g., High_Liquidity, Mortgage_Dominant, Healthy_Leverage)",
    )


class NetWorth(BaseModel):
    """Net worth breakdown."""

    model_config = ConfigDict(strict=True)

    total_assets: float = Field(..., description="Total asset value")
    total_liabilities: float = Field(..., description="Total liability value")
    net_worth: float = Field(..., description="Net worth (assets - liabilities)")
    assets_breakdown: list[AssetClass] = Field(
        default_factory=list,
        description="Breakdown by asset class",
    )
    financial_structure: FinancialStructure | None = Field(
        default=None,
        description="Financial structure metrics derived from the ledger",
    )


class MonteCarloPath(BaseModel):
    """Single year projection from Monte Carlo simulation."""

    model_config = ConfigDict(strict=True)

    year: int = Field(..., description="Projection year")
    p10: float = Field(..., description="10th percentile outcome")
    p50: float = Field(..., description="50th percentile (median) outcome")
    p90: float = Field(..., description="90th percentile outcome")


class MonteCarloResult(BaseModel):
    """Monte Carlo simulation results."""

    model_config = ConfigDict(strict=True)

    iterations: int = Field(..., description="Number of simulation iterations")
    confidence_interval_95: tuple[float, float] = Field(
        ...,
        description="95% confidence interval (lower, upper)",
    )
    median_outcome: float = Field(..., description="Median projected outcome")
    success_rate: float = Field(
        ...,
        ge=0,
        le=100,
        description="Probability of achieving financial goals (0-100%)",
    )
    simulated_paths: list[MonteCarloPath] = Field(
        default_factory=list,
        description="Year-by-year projection paths",
    )


class RebalancingTarget(BaseModel):
    """Single asset class rebalancing recommendation."""

    model_config = ConfigDict(strict=True)

    asset_class: str = Field(..., description="Asset class name")
    current_allocation: float = Field(
        ...,
        ge=0,
        le=1,
        description="Current allocation (0-1)",
    )
    target_allocation: float = Field(
        ...,
        ge=0,
        le=1,
        description="Target allocation (0-1)",
    )
    drift: float = Field(..., description="Drift from target (current - target)")
    action: str = Field(
        ...,
        description="Recommended action: 'Buy', 'Sell', or 'Hold'",
        pattern=r"^(Buy|Sell|Hold)$",
    )
    amount: float = Field(..., description="Amount to buy/sell in reporting currency")


class Rebalancing(BaseModel):
    """Portfolio rebalancing recommendations."""

    model_config = ConfigDict(strict=True)

    targets: list[RebalancingTarget] = Field(
        default_factory=list,
        description="Rebalancing recommendations per asset class",
    )
    total_rebalance_amount: float = Field(
        ...,
        description="Total value to be rebalanced",
    )


class BurnRate(BaseModel):
    """Monthly burn rate metrics."""

    model_config = ConfigDict(strict=True)

    mean: float = Field(..., description="Average monthly burn rate")
    median: float = Field(default=0.0, description="Median monthly burn rate")
    std: float = Field(default=0.0, description="Standard deviation")
    mad: float = Field(default=0.0, description="Median Absolute Deviation")
    volatility: str = Field(
        default="Unknown",
        description="Volatility assessment: 'Low', 'Medium', 'High', 'Very High', or 'Unknown'",
    )


class SurvivalRunway(BaseModel):
    """Income-stable net-burn runway analysis."""

    model_config = ConfigDict(strict=True)

    months: float | None = Field(
        ...,
        description=(
            "Finite income-stable net-burn runway; null for non-finite states."
        ),
    )
    state: RunwayState = Field(..., description="Typed runway depletion state")
    horizon_months: int | None = Field(
        default=None, description="Proven lower bound for beyond_horizon"
    )
    status: str = Field(
        ...,
        description="Status: 'Safe', 'Warning', or 'Critical'",
    )
    recommendation: str = Field(
        default="",
        description="Actionable recommendation based on status",
    )
    monthly_burn: float = Field(
        default=0.0,
        description="Average monthly net burn used for income-stable runway calculation",
    )


class CashFlowItem(BaseModel):
    """Periodic cash flow data."""

    model_config = ConfigDict(strict=True)

    period: str = Field(..., description="Period identifier (e.g., '2024-01')")
    income: float = Field(..., description="Total income for period")
    expense: float = Field(..., description="Total expenses for period")
    net: float = Field(..., description="Net cash flow (income - expense)")
    is_partial: bool = Field(
        default=False, description="Whether this calendar month is incomplete"
    )
    transaction_count: int = Field(
        default=0,
        ge=0,
        description="Posted income/expense transaction count in this period",
    )


class ShockCase(BaseModel):
    """Stress test scenario results."""

    model_config = ConfigDict(strict=True)

    income_drop_pct: float = Field(..., description="Simulated income drop percentage")
    expense_increase_pct: float = Field(
        ...,
        description="Simulated expense increase percentage",
    )
    baseline_income: float = Field(..., description="Baseline income")
    baseline_expense: float = Field(..., description="Baseline expense")
    baseline_net: float = Field(..., description="Baseline net cash flow")
    shock_income: float = Field(..., description="Post-shock income")
    shock_expense: float = Field(..., description="Post-shock expense")
    shock_net: float = Field(..., description="Post-shock net cash flow")
    shock_burn: float = Field(..., description="Post-shock burn rate")
    recovery_months: int = Field(
        default=0, description="Months to recover from shock scenario"
    )


class ExpenseSpike(BaseModel):
    """Detected expense anomaly."""

    model_config = ConfigDict(strict=True)

    period: str = Field(..., description="Period with anomaly")
    expense: float = Field(..., description="Expense amount")
    zscore: float = Field(..., description="Z-score (standard deviations from mean)")


class DuplicateReviewGroup(BaseModel):
    """Non-overlapping transaction duplicate review unit."""

    model_config = ConfigDict(strict=True)

    group_id: str
    canonical_transaction_id: str
    member_transaction_ids: list[str]
    strongest_match_kind: str
    confidence_tier: Literal["high", "review_only"]
    confidence: float = Field(ge=0.0, le=1.0)
    disposition: Literal["manual_review", "suppressed_recurring_pattern"]
    representative_date: str
    representative_description: str
    representative_amount: float
    currency: str
    evidence_codes: list[str]


class Anomalies(BaseModel):
    """Detected anomalies in financial data."""

    model_config = ConfigDict(strict=True)

    monthly_expense_spikes: list[ExpenseSpike] = Field(
        default_factory=list,
        description="Months with unusually high expenses",
    )
    duplicate_review_groups: list[DuplicateReviewGroup] = Field(
        default_factory=list,
        description="Grouped duplicate candidates without pairwise over-counting",
    )


class ResilienceFloor(BaseModel):
    """Liquidity stress floor from necessary expenses and known obligations."""

    model_config = ConfigDict(strict=True)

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
        description=(
            "Minimum credit-card and installment service due in the next 30 days"
        ),
    )
    horizon_days: int = Field(
        default=30,
        description="Forward-looking obligation window",
    )
    as_of: str = Field(..., description="ISO date used as the floor calculation anchor")
    method: str = Field(..., description="Human-readable calculation method")


class CategorySummary(BaseModel):
    """One explicitly scoped category aggregation row."""

    model_config = ConfigDict(strict=True)

    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    amount: float
    currency: str
    category_view: Literal["root", "leaf", "full_path"]


class QuantMetrics(BaseModel):
    """Complete quantitative analysis metrics."""

    model_config = ConfigDict(strict=True)

    burn_rate: BurnRate = Field(..., description="Monthly burn rate analysis")
    survival_runway: SurvivalRunway = Field(
        ...,
        description="Income-stable net-burn runway",
    )
    cash_flow: list[CashFlowItem] = Field(
        default_factory=list,
        description="Historical cash flow data",
    )
    shock_case: ShockCase = Field(..., description="Stress test results")
    top_expenses: list[CategorySummary] = Field(
        default_factory=list,
        description="Top expense categories in the declared category view",
    )
    income_summary: list[CategorySummary] = Field(
        default_factory=list,
        description="Income sources in the declared category view",
    )
    anomalies: Anomalies = Field(..., description="Detected anomalies")
    net_worth: NetWorth | None = Field(
        default=None,
        description="Net worth breakdown (optional)",
    )
    monte_carlo: MonteCarloResult | None = Field(
        default=None,
        description="Monte Carlo simulation results (optional)",
    )
    rebalancing: Rebalancing | None = Field(
        default=None,
        description="Rebalancing recommendations (optional)",
    )
    # Historical drawdown analysis (professional risk modeling)
    historical_drawdown: dict | None = Field(
        default=None,
        description="Historical drawdown analysis for crisis scenarios (optional)",
    )
    # Additional metrics from Quant
    avg_monthly_income: float | None = Field(
        default=None,
        description="Average monthly income",
    )
    avg_monthly_expense: float | None = Field(
        default=None,
        description="Average monthly expense",
    )
    avg_monthly_net_flow: float | None = Field(
        default=None,
        description="Average monthly net cash flow",
    )
    resilience_floor: ResilienceFloor | None = Field(
        default=None,
        description="Safety floor / resilience floor calculation",
    )
    savings_rate_ratio: float | None = Field(
        default=None,
        description="Savings divided by income as a ratio",
    )
    savings_rate_percent: float | None = Field(
        default=None,
        description="Savings divided by income in percentage points",
    )


class QuantMeta(BaseModel):
    """Metadata about quantitative analysis."""

    model_config = ConfigDict(strict=True)

    transactions_analyzed: int = Field(
        ...,
        description="Number of transactions analyzed",
    )
    date_range: dict[str, str] | None = Field(
        default=None,
        description="Date range of analyzed data {'start': '...', 'end': '...'}",
    )


class QuantData(BaseModel):
    """Complete quantitative analysis response."""

    model_config = ConfigDict(strict=True)

    metrics: QuantMetrics = Field(..., description="All computed metrics")
    meta: QuantMeta = Field(..., description="Analysis metadata")


class QuantPositionResponse(BaseModel):
    """Net-worth and liquid-cash position at one business-date boundary."""

    model_config = ConfigDict(strict=True)

    as_of: date
    net_worth: float
    liquid_assets: float | None
    reporting_currency: str


class QuantOverviewMetricComparison(BaseModel):
    """Availability-aware comparison for one Overview period metric."""

    model_config = ConfigDict(strict=True)

    current: float | None
    baseline: float | None
    absolute_change: float | None
    percentage_change: float | None
    percentage_state: MetricAvailability
    percentage_unavailable_reason: (
        Literal["zero_baseline", "crosses_zero", "missing_position"] | None
    )
    basis: Literal["range_start", "prior_period"]


class QuantOverviewPositionPoint(BaseModel):
    """Actual end-of-day position used by the Overview stock chart."""

    model_config = ConfigDict(strict=True)

    date: date
    net_worth: float
    liquid_assets: float | None


class QuantOverviewFlowBucket(BaseModel):
    """Exact date-clipped flow bucket used by Overview flow charts."""

    model_config = ConfigDict(strict=True)

    start_date: date
    end_date: date
    income: float
    expense: float
    is_partial: bool


class QuantOverviewPeriodResponse(BaseModel):
    """Canonical period read consumed by every date-aware Overview surface."""

    model_config = ConfigDict(strict=True)

    start_date: date
    end_date: date
    previous_start_date: date
    previous_end_date: date
    reporting_currency: str
    position_granularity: Literal["day", "month"]
    flow_granularity: Literal["day", "month"]
    positions: list[QuantOverviewPositionPoint]
    flows: list[QuantOverviewFlowBucket]
    net_worth: QuantOverviewMetricComparison
    liquid_assets: QuantOverviewMetricComparison
    income: QuantOverviewMetricComparison
    expense: QuantOverviewMetricComparison


class QuantDeepScanRequest(BaseModel):
    """Request parameters for Quant deep scan."""

    model_config = ConfigDict(strict=True)

    limit: int = Field(
        default=500,
        ge=1,
        le=1000,
        description="Number of transactions per page to fetch",
    )
    max_pages: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of pages to fetch",
    )
    cash_flow_months: int = Field(
        default=3,
        ge=1,
        le=60,
        description="Number of months to analyze for cash flow",
    )
    shock_income_drop_pct: float = Field(
        default=0.2,
        ge=0,
        le=1,
        description="Income drop percentage for stress test (0-1)",
    )
    shock_expense_increase_pct: float = Field(
        default=0.15,
        ge=0,
        le=1,
        description="Expense increase percentage for stress test (0-1)",
    )
    fx_rates: dict[str, float] | None = Field(
        default=None,
        description="Custom FX rates (currency -> HKD rate)",
    )
    account_id: str | None = Field(
        default=None,
        description="When set, response metrics include account_activity (daily gross in reporting currency).",
    )
    account_activity_days: int = Field(
        default=30,
        ge=7,
        le=365,
        description="Calendar days of daily account_activity when account_id is set",
    )
    tag: str | None = Field(
        default=None,
        description=(
            "Optional exact canonical business tag filter; "
            "omit for all activity."
        ),
    )
    overview_anchor_date: str | None = Field(
        default=None,
        description=(
            "ISO YYYY-MM-DD end date for 1M overview daily windows. "
            "Defaults to today when omitted."
        ),
    )
    overview_range_start: str | None = Field(
        default=None,
        description=(
            "ISO YYYY-MM-DD start date for overview daily windows. When set with "
            "overview_anchor_date, days span [overview_range_start, overview_anchor_date] "
            "instead of the anchor's full calendar month (powers Overview 30d / custom ranges)."
        ),
    )
