"""
Quant Agent Data Models.
Strong typing for LLM-friendly context.

Architecture Note:
- These models are the "source of truth" for Quant data structures
- FastAPI uses these via response_model for automatic serialization
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Final, Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.application.services.financial_tool_contract import FiniteNumber
from vestry.domain.financial_metrics import (
    RunwayMetric,
    assert_finite_numbers,
)
from vestry.ledger.account_classification import DebtClass, LiquidityClass
from vestry.ledger.currencies import quantize_currency_amount

DeepScanWindow = Literal[3, 6, 12]
VALID_DEEP_SCAN_WINDOWS: Final[tuple[DeepScanWindow, ...]] = cast(
    tuple[DeepScanWindow, ...],
    get_args(DeepScanWindow),
)
DEFAULT_DEEP_SCAN_WINDOW: Final[DeepScanWindow] = VALID_DEEP_SCAN_WINDOWS[0]


def validate_deep_scan_window(value: int) -> DeepScanWindow:
    """Return a supported complete-month Quant window or reject the request."""

    if type(value) is not int or value not in VALID_DEEP_SCAN_WINDOWS:
        supported = ", ".join(str(window) for window in VALID_DEEP_SCAN_WINDOWS)
        raise ValueError(f"cash_flow_months must be one of {supported}")
    return cast(DeepScanWindow, value)


class BurnRate(BaseModel):
    """Monthly burn rate statistics."""

    mean: float = Field(..., description="Average monthly burn rate")
    median: float = Field(..., description="Median monthly burn rate")
    std: float = Field(..., description="Standard deviation")
    mad: float = Field(
        ...,
        description="Median Absolute Deviation - robust outlier metric",
    )


class CashFlowItem(BaseModel):
    """Single month cash flow entry."""

    period: str = Field(..., description="Period identifier (YYYY-MM)")
    income: float = Field(..., description="Total income for the period")
    expense: float = Field(..., description="Total expenses for the period")
    net: float = Field(..., description="Net cash flow (income - expense)")
    is_partial: bool = Field(
        ...,
        description=(
            "True when the calendar month is incomplete at the analysis as-of date"
        ),
    )
    transaction_count: int = Field(
        ...,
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
        description=(
            "Ledger category UUID when known; aligns breakdown with transaction rows"
        ),
    )
    icon_key: str | None = Field(
        default=None,
        description=(
            "Persisted category icon key; matches transaction list"
        ),
    )


class ExpenseOverviewDayPoint(BaseModel):
    """One day in the rolling 30-day expense overview (ledger reporting currency)."""

    date: str = Field(..., description="ISO date YYYY-MM-DD")
    expense: float = Field(..., description="Expense on this calendar day")
    prior_period_expense: float = Field(
        ...,
        description=(
            "Expense on the day 30 calendar days earlier (prior rolling window)"
        ),
    )
    by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description="Breakdown by category for this day, largest amounts first",
    )
    prior_by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description=(
            "Category breakdown for the comparison calendar day (30 days earlier)"
        ),
    )


class ExpenseOverviewOneMonth(BaseModel):
    """Daily expense series for the overview 1M tab."""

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
        description=(
            "Category breakdown for the comparison calendar day (30 days earlier)"
        ),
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
    """Current month-to-date expense versus the prior month's same day range."""

    current_mtd_expense: float = Field(
        default=0.0,
        description=(
            "Sum of expenses from month-start through today in reporting currency"
        ),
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
    """Pre-computed mean expense for each overview chart tab."""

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


class AssetBreakdownItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str | None = None
    account_type: Literal["asset", "liability", "credit_card"] | None = None
    account_currency: str | None = None
    liquidity_class: LiquidityClass | None = None
    debt_class: DebtClass | None = None
    name: str
    value: FiniteNumber
    allocation: FiniteNumber


class LiquidityCoverageMetric(BaseModel):
    """Availability-aware zero-income expense coverage."""

    model_config = ConfigDict(strict=True, extra="forbid")

    state: Literal["available", "unavailable", "not_applicable"]
    months: FiniteNumber | None
    liquid_assets: FiniteNumber | None = None
    average_monthly_expense: FiniteNumber | None = None
    reason: str | None = None


class FinancialStructure(BaseModel):
    """Financial structure analysis from ledger-derived metrics."""

    model_config = ConfigDict(strict=True, extra="forbid")

    liquidity_coverage: LiquidityCoverageMetric | None = None
    mortgage_debt: FiniteNumber | None = None
    other_debt: FiniteNumber | None = None
    installment_commitments: FiniteNumber = Field(
        default=0,
        description=(
            "Remaining installment commitments not yet posted into account balances"
        ),
    )
    liquid_assets: FiniteNumber | None
    cash_assets: FiniteNumber | None = None

    @model_validator(mode="after")
    def validate_amounts(self) -> FinancialStructure:
        assert_finite_numbers(
            self.model_dump(mode="python"), path="financial_structure"
        )
        if Decimal(str(self.installment_commitments)) < 0:
            raise ValueError("installment commitments cannot be negative")
        return self

    def in_reporting_currency(self, currency: str) -> FinancialStructure:
        """Quantize posted amounts, preserving fractional monthly rates."""
        payload = self.model_dump(mode="python", exclude_unset=True)
        for name in (
            "mortgage_debt",
            "other_debt",
            "installment_commitments",
            "liquid_assets",
            "cash_assets",
        ):
            if payload.get(name) is not None:
                payload[name] = float(
                    quantize_currency_amount(Decimal(str(payload[name])), currency)
                )
        coverage = payload.get("liquidity_coverage")
        if coverage is not None:
            for name in ("liquid_assets",):
                if coverage.get(name) is not None:
                    coverage[name] = float(
                        quantize_currency_amount(Decimal(str(coverage[name])), currency)
                    )
        return type(self).model_validate(payload)


class NetWorth(BaseModel):
    total_assets: float
    total_liabilities: float
    net_worth: float
    reporting_currency: str
    assets_breakdown: list[AssetBreakdownItem]
    financial_structure: FinancialStructure | None = None


class CategorySummary(BaseModel):
    """One explicitly scoped category aggregation row."""

    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    amount: float
    currency: str
    category_view: Literal["root", "leaf", "full_path"]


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
        description="Actual liquid assets at each month endpoint, aligned to months[]",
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
    zero_income_coverage_series: list[float | None] = Field(
        default_factory=list,
        description=(
            "Months of cash coverage if income stops, using trailing average "
            "expense. None without a positive expense basis. Aligned to months[]"
        ),
    )
    survival_runway_series: list[float | None] = Field(
        default_factory=list,
        description=(
            "Canonical income-stable runway using trailing average income and "
            "expense. None when average net flow is non-negative. Aligned to months[]"
        ),
    )
    rows: list[CategoryMatrixRow] = Field(
        default_factory=list, description="Category rows with subtree rollups"
    )


class AccountActivityDayPoint(BaseModel):
    """One calendar day of account gross flow in reporting currency."""

    date: str = Field(..., description="ISO date YYYY-MM-DD")
    gross_flow_base: float = Field(
        ...,
        description=(
            "Total gross activity through the account that day in reporting currency"
        ),
    )
    transaction_count: int = Field(
        ...,
        ge=0,
        description="Distinct source transactions counted that day",
    )


class AccountActivitySeries(BaseModel):
    """Ledger-computed daily activity series for one account."""

    reporting_currency: str
    account_id: str
    days: list[AccountActivityDayPoint]
    period_total_gross: float
    today_vs_yesterday_delta: float
    half_over_half_trend_pct: float | None = None


class ResilienceFloor(BaseModel):
    """Liquidity floor derived from necessary expenses and known obligations."""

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
        default=30, description="Forward-looking obligation window"
    )
    as_of: str = Field(..., description="ISO date used as the floor calculation anchor")
    method: str = Field(..., description="Human-readable calculation method")


class QuantFlowMetrics(BaseModel):
    """Canonical flow facts without unrelated balance or resilience analysis."""

    model_config = ConfigDict(allow_inf_nan=False)

    cash_flow: list[CashFlowItem]
    avg_monthly_expense: FiniteNumber
    expense_mtd_month: ExpenseMtdMonthComparison | None
    income_mtd_month: IncomeMtdMonthComparison | None


class QuantFlowSummary(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    reporting_currency: str
    as_of: str
    cash_flow_months: DeepScanWindow
    metrics: QuantFlowMetrics

    @model_validator(mode="after")
    def validate_finite_numbers(self) -> QuantFlowSummary:
        assert_finite_numbers(self.model_dump(mode="python"), path="quant_flow_summary")
        return self


class QuantMetrics(BaseModel):
    """Canonical financial metrics returned by the deep-scan read."""

    burn_rate: BurnRate
    survival_runway: RunwayMetric
    cash_flow: list[CashFlowItem]
    top_expenses: list[CategorySummary]
    income_summary: list[CategorySummary]
    net_worth: NetWorth | None = None
    avg_monthly_income: FiniteNumber | None = None
    avg_monthly_expense: FiniteNumber | None = None
    avg_monthly_net_flow: FiniteNumber | None = None
    resilience_floor: ResilienceFloor | None = None
    savings_rate_ratio: float | None = Field(
        default=None,
        description="Savings divided by income as a ratio (0.2 means 20%).",
    )
    savings_rate_percent: float | None = Field(
        default=None,
        description="Savings divided by income as a percentage (20 means 20%).",
    )
    account_activity: AccountActivitySeries | None = None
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
        allow_inf_nan=False,
    )

    focus: str = "Financial Health"
    metrics: QuantMetrics
    meta: dict[str, Any] = Field(
        default_factory=dict, description="Metadata (timestamp, tx_count, etc.)"
    )
    issues: list[str] = Field(
        default_factory=list, description="Data integrity warnings"
    )

    @model_validator(mode="after")
    def validate_finite_numbers(self) -> QuantReport:
        assert_finite_numbers(
            self.model_dump(mode="python"),
            path="quant_report",
        )
        return self
