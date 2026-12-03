"""
Financial reporting models.
Strong typing for LLM-friendly context.

Architecture Note:
- These models are the "source of truth" for financial data structures
- FastAPI uses these via response_model for automatic serialization
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Final, Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.application.services.financial_tool_contract import (
    CalendarMonths,
    FinancialAmount,
    FinancialPercent,
    FinancialRatio,
    MonthlyFinancialAmount,
    StrictFinancialModel,
)
from vestry.domain.financial_metrics import (
    NetWorthPositionKind,
    RunwayMetric,
    assert_finite_numbers,
)
from vestry.ledger.account_classification import AccountType, DebtClass
from vestry.ledger.currencies import quantize_currency_amount

ReportWindow = Literal[3, 6, 12]
VALID_REPORT_WINDOWS: Final[tuple[ReportWindow, ...]] = cast(
    tuple[ReportWindow, ...],
    get_args(ReportWindow),
)
DEFAULT_REPORT_WINDOW: Final[ReportWindow] = VALID_REPORT_WINDOWS[0]


def validate_report_window(value: int) -> ReportWindow:
    """Return a supported complete-month financial window or reject the request."""

    if type(value) is not int or value not in VALID_REPORT_WINDOWS:
        supported = ", ".join(str(window) for window in VALID_REPORT_WINDOWS)
        raise ValueError(f"cash_flow_months must be one of {supported}")
    return cast(ReportWindow, value)


class BurnRate(BaseModel):
    """Statistics of monthly max(expense - income, 0); surplus months are zero."""

    mean: float = Field(
        ...,
        description="Mean of monthly max(expense - income, 0)",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )
    median: float = Field(
        ...,
        description="Median of monthly max(expense - income, 0)",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )
    std: float = Field(
        ...,
        description="Sample standard deviation of monthly max(expense - income, 0)",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )
    mad: float = Field(
        ...,
        description="Median Absolute Deviation - robust outlier metric",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )


class CashFlowItem(StrictFinancialModel):
    """Single month cash flow entry."""

    period: str = Field(
        pattern=r"^\d{4}-\d{2}$", description="Period identifier (YYYY-MM)"
    )
    income: FinancialAmount = Field(description="Total income for the period")
    expense: FinancialAmount = Field(description="Total expenses for the period")
    net: FinancialAmount = Field(description="Net cash flow (income - expense)")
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
        json_schema_extra={"unit": "count", "measure": "posted_transactions"},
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
        description=("Persisted category icon key; matches transaction list"),
    )


class ExpenseOverviewDayPoint(BaseModel):
    """One expense day with the prior month's calendar-aligned comparison."""

    date: str = Field(..., description="ISO date YYYY-MM-DD")
    expense: float = Field(..., description="Expense on this calendar day")
    prior_period_expense: float = Field(
        ...,
        description=(
            "Expense on the same day-of-month in the prior month, clamped to its end"
        ),
    )
    by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description="Breakdown by category for this day, largest amounts first",
    )
    prior_by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description=("Category breakdown for the prior month's aligned calendar day"),
    )


class FlowPeriod(BaseModel):
    """Inclusive transaction-date bounds owned by the financial calculation."""

    start_date: date
    end_date: date


class FlowComparison(BaseModel):
    current_period: FlowPeriod
    prior_period: FlowPeriod


class ExpenseOverviewOneMonth(FlowComparison):
    """Daily expense series for the overview 1M tab."""

    days: list[ExpenseOverviewDayPoint] = Field(default_factory=list)
    daily_average_expense: float = Field(
        default=0.0,
        description="Current-period expense divided by its calendar-day count",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "day",
        },
    )
    current_window_total_expense: float = Field(
        default=0.0,
        description="Recorded expense in current_period's inclusive date bounds",
        json_schema_extra={"unit": "currency", "currency_field": "currency"},
    )
    prior_window_total_expense: float = Field(
        default=0.0,
        description="Recorded expense in prior_period's inclusive date bounds",
        json_schema_extra={"unit": "currency", "currency_field": "currency"},
    )


class IncomeOverviewDayPoint(BaseModel):
    """One income day with the prior month's calendar-aligned comparison."""

    date: str = Field(..., description="ISO date YYYY-MM-DD")
    income: float = Field(..., description="Income on this calendar day")
    prior_period_income: float = Field(
        ...,
        description=(
            "Income on the same day-of-month in the prior month, clamped to its end"
        ),
    )
    by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description="Breakdown by category for this day, largest amounts first",
    )
    prior_by_category: list[ExpenseOverviewDayCategory] = Field(
        default_factory=list,
        description=("Category breakdown for the prior month's aligned calendar day"),
    )


class IncomeOverviewOneMonth(FlowComparison):
    """Daily income series for the overview 1M tab (mirror of expense overview)."""

    days: list[IncomeOverviewDayPoint] = Field(default_factory=list)
    daily_average_income: float = Field(
        default=0.0,
        description="Current-period income divided by its calendar-day count",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "day",
        },
    )
    current_window_total_income: float = Field(
        default=0.0,
        description="Recorded income in current_period's inclusive date bounds",
        json_schema_extra={"unit": "currency", "currency_field": "currency"},
    )
    prior_window_total_income: float = Field(
        default=0.0,
        description="Recorded income in prior_period's inclusive date bounds",
        json_schema_extra={"unit": "currency", "currency_field": "currency"},
    )


class ExpenseMtdMonthComparison(FlowComparison):
    """Current month-to-date expense versus the prior month's same day range."""

    current_mtd_expense: FinancialAmount = Field(
        default=0,
        description=(
            "Sum of expenses from month-start through today in reporting currency"
        ),
    )
    prior_mtd_expense: FinancialAmount = Field(
        default=0,
        description=(
            "Sum of expenses from prior month 1st through the matching calendar day "
            "(clamped to that month's length)"
        ),
    )


class IncomeMtdMonthComparison(FlowComparison):
    """Current calendar month-to-date income vs same day-range in the previous month."""

    current_mtd_income: FinancialAmount = Field(
        default=0,
        description="Sum of income from month-start through today (reporting currency)",
    )
    prior_mtd_income: FinancialAmount = Field(
        default=0,
        description=(
            "Sum of income from prior month 1st through the matching calendar day "
            "(clamped to that month's length)"
        ),
    )


class ExpenseChartAverages(BaseModel):
    """Pre-computed mean expense for each overview chart tab."""

    one_month_daily: float | None = Field(
        default=None,
        description="Mean of the current daily expense series; null without a series",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "day",
        },
    )
    three_month: float | None = Field(
        default=None,
        description=(
            "Mean monthly expense over the last 3 cash-flow months; "
            "null when fewer than 3 months are available"
        ),
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )
    six_month: float | None = Field(
        default=None,
        description=(
            "Mean monthly expense over the last 6 cash-flow months; "
            "null when fewer than 6 months are available"
        ),
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )
    one_year: float | None = Field(
        default=None,
        description=(
            "Mean monthly expense over the last 12 cash-flow months; "
            "null when fewer than 12 months are available"
        ),
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )
    all_months: float | None = Field(
        default=None,
        description=(
            "Mean monthly expense across all months in the cash-flow series; "
            "null when the series is empty"
        ),
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )


class NetWorthPosition(BaseModel):
    """One included balance-sheet contribution, before aggregation."""

    model_config = ConfigDict(extra="forbid", strict=True)

    position_id: str
    position_kind: NetWorthPositionKind = Field(
        description=(
            "Posted balance-sheet role: asset_balance, overdraft_liability, "
            "credit_balance_asset, card_debt, liability_balance or zero_balance. "
            "credit_balance_asset is a positive journal balance on a card or "
            "liability account; it is independent of historical statement dues "
            "and does not establish withdrawal access, interest or credit limit. "
            "installment_commitment is the separate remaining contractual "
            "liability, excluded from the posted account position."
        )
    )
    account_id: str
    installment_id: str | None
    name: str
    account_type: AccountType
    source_currency: str
    source_contribution: FinancialAmount = Field(
        description="Signed net-worth contribution in the source currency.",
        json_schema_extra={"currency_field": "source_currency"},
    )
    currency: str
    asset_amount: FinancialAmount = Field(
        description="This position's gross asset contribution in reporting currency."
    )
    liability_amount: FinancialAmount = Field(
        description=(
            "This position's gross liability contribution in reporting currency."
        )
    )
    net_worth_contribution: FinancialAmount = Field(
        description=(
            "asset_amount minus liability_amount for this position only. "
            "A credit card's displayed current balance also includes its separate "
            "installment positions."
        )
    )
    is_liquid: bool
    debt_class: DebtClass | None
    included_in_liquid_assets: bool


class AssetBreakdownItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    account_id: str | None = None
    account_type: AccountType | None = None
    account_currency: str | None = None
    is_liquid: bool = False
    debt_class: DebtClass | None = None
    name: str
    value: FinancialAmount
    allocation: FinancialRatio


class LiquidityCoverageMetric(BaseModel):
    """Availability-aware zero-income expense coverage."""

    model_config = ConfigDict(strict=True, extra="forbid")

    state: Literal["available", "unavailable", "not_applicable"]
    months: CalendarMonths | None
    liquid_assets: FinancialAmount | None = None
    average_monthly_expense: MonthlyFinancialAmount | None = None
    reason: str | None = None


class FinancialStructure(BaseModel):
    """Financial structure analysis from ledger-derived metrics."""

    model_config = ConfigDict(strict=True, extra="forbid")

    liquidity_coverage: LiquidityCoverageMetric | None = None
    mortgage_debt: FinancialAmount | None = None
    other_debt: FinancialAmount | None = Field(
        default=None,
        description=(
            "Total non-mortgage liabilities: posted account liabilities, including "
            "negative asset balances, plus remaining installment commitments. "
            "This is a cross-account total, not a bank-card balance or amount due."
        ),
    )
    installment_commitments: FinancialAmount = Field(
        default=0,
        description=(
            "Contractual remaining installment obligations, included in total "
            "liabilities as separate positions from posted account balances"
        ),
    )
    liquid_assets: FinancialAmount | None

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
        ):
            if payload.get(name) is not None:
                payload[name] = quantize_currency_amount(
                    Decimal(str(payload[name])), currency
                )
        # Coverage retains the exact operands of its ratio. Posted-money display
        # precision must not change a calculation input after evaluation.
        return type(self).model_validate(payload)


ReportingCurrencyAmount = Annotated[
    FinancialAmount, Field(json_schema_extra={"currency_field": "reporting_currency"})
]


class NetWorth(BaseModel):
    total_assets: ReportingCurrencyAmount
    total_liabilities: ReportingCurrencyAmount
    net_worth: ReportingCurrencyAmount
    reporting_currency: str
    assets_breakdown: list[AssetBreakdownItem]
    positions: list[NetWorthPosition] = Field(default_factory=list)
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

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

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

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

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

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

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

    value: float = Field(
        ...,
        description="Safety floor value in reporting currency",
        json_schema_extra={"unit": "currency", "currency_field": "currency"},
    )
    currency: str = Field(..., description="Ledger reporting currency")
    necessary_monthly_expense: float = Field(
        ...,
        description="Average monthly necessary expense in reporting currency",
        json_schema_extra={
            "unit": "currency",
            "currency_field": "currency",
            "per_unit": "month",
        },
    )
    target_months: float = Field(
        ...,
        description="Target number of months to keep covered",
        json_schema_extra={"unit": "month"},
    )
    upcoming_deterministic_payments_30d: float = Field(
        ...,
        description="Known subscription payments due in the next 30 days",
        json_schema_extra={"unit": "currency", "currency_field": "currency"},
    )
    minimum_debt_service_30d: float = Field(
        ...,
        description=(
            "Minimum credit-card and installment service due in the next 30 days"
        ),
        json_schema_extra={"unit": "currency", "currency_field": "currency"},
    )
    horizon_days: int = Field(
        default=30,
        description="Forward-looking obligation window",
        json_schema_extra={"unit": "day"},
    )
    as_of: str = Field(..., description="ISO date used as the floor calculation anchor")
    method: str = Field(..., description="Human-readable calculation method")


class FinancialFlowMetrics(BaseModel):
    """Canonical flow facts without unrelated balance or resilience analysis."""

    model_config = ConfigDict(allow_inf_nan=False)

    cash_flow: list[CashFlowItem]
    avg_monthly_expense: MonthlyFinancialAmount
    expense_mtd_month: ExpenseMtdMonthComparison | None
    income_mtd_month: IncomeMtdMonthComparison | None


class FinancialFlowSummary(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    reporting_currency: str
    as_of: str
    cash_flow_months: ReportWindow
    metrics: FinancialFlowMetrics

    @model_validator(mode="after")
    def validate_finite_numbers(self) -> FinancialFlowSummary:
        assert_finite_numbers(
            self.model_dump(mode="python"), path="financial_flow_summary"
        )
        return self


class FinancialHealthMetrics(BaseModel):
    """Canonical financial metrics returned by the financial report read."""

    burn_rate: BurnRate
    survival_runway: RunwayMetric
    cash_flow: list[CashFlowItem]
    net_worth: NetWorth | None = None
    avg_monthly_income: MonthlyFinancialAmount | None = None
    avg_monthly_expense: MonthlyFinancialAmount | None = None
    avg_monthly_net_flow: MonthlyFinancialAmount | None = None
    resilience_floor: ResilienceFloor | None = None
    savings_rate_ratio: FinancialRatio | None = Field(
        default=None,
        description="Savings divided by income as a ratio (0.2 means 20%).",
    )
    savings_rate_percent: FinancialPercent | None = Field(
        default=None,
        description="Savings divided by income as a percentage (20 means 20%).",
    )


class DashboardMetrics(FinancialHealthMetrics):
    top_expenses: list[CategorySummary]
    income_summary: list[CategorySummary]
    account_activity: AccountActivitySeries | None = None
    expense_overview_1m: ExpenseOverviewOneMonth | None = None
    income_overview_1m: IncomeOverviewOneMonth | None = None
    expense_chart_averages: ExpenseChartAverages | None = None
    expense_mtd_month: ExpenseMtdMonthComparison | None = None
    income_mtd_month: IncomeMtdMonthComparison | None = None


class FinancialReport(BaseModel):
    """
    Complete Financial Analysis Report.

    This is the canonical response model for /financial/report endpoint.
    FastAPI uses this via response_model for automatic JSON serialization.
    """

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        allow_inf_nan=False,
    )

    focus: str = "Financial Health"
    metrics: DashboardMetrics
    meta: dict[str, Any] = Field(
        default_factory=dict, description="Metadata (timestamp, tx_count, etc.)"
    )
    issues: list[str] = Field(
        default_factory=list, description="Data integrity warnings"
    )

    @model_validator(mode="after")
    def validate_finite_numbers(self) -> FinancialReport:
        assert_finite_numbers(
            self.model_dump(mode="python"),
            path="financial_report",
        )
        return self
