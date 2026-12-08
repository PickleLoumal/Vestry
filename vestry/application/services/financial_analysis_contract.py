"""Typed financial values and relations independent of model tool transport."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from vestry.application.services.financial_tool_contract import (
    FinancialAmount,
    FinancialPercent,
    MonthlyFinancialAmount,
    StrictFinancialModel,
)
from vestry.financial.models import (
    AssetBreakdownItem,
    FinancialStructure,
    NetWorthPosition,
)
from vestry.temporal_types import BusinessDate, Timestamp


class FinancialCashFlowWindow(StrictFinancialModel):
    mode: Literal["trailing_months", "complete_months", "custom"]
    months: int = Field(ge=1)
    as_of: BusinessDate
    start_date: BusinessDate
    end_date: BusinessDate
    periods: list[str]
    partial_periods: list[str]


class FinancialCashFlowSummary(StrictFinancialModel):
    income_total: FinancialAmount = Field(
        description="Sum of recorded income in the selected calendar window."
    )
    expense_total: FinancialAmount = Field(
        description="Sum of recorded expenses in the selected calendar window."
    )
    net_total: FinancialAmount = Field(
        description="Window income_total minus expense_total."
    )
    month_count: int = Field(
        ge=0,
        json_schema_extra={"unit": "month"},
        description=(
            "Calendar periods in the window, including periods with no recorded flows."
        ),
    )

    monthly_average: (
        dict[Literal["income", "expense", "net"], MonthlyFinancialAmount] | None
    ) = Field(
        default=None,
        description=(
            "Each window total divided by month_count, including zero-flow "
            "periods in the denominator."
        ),
    )


class FinancialPositionCoverage(StrictFinancialModel):
    availability: Literal["available", "unavailable"]
    reason: (
        Literal[
            "installment_history_incomplete",
            "account_history_incomplete",
            "no_covered_positions",
        ]
        | None
    )
    as_of: date = Field(strict=False)
    covered_from: date | None = Field(strict=False)
    missing_account_ids: list[str]
    missing_installment_ids: list[str]


class FinancialBalance(StrictFinancialModel):
    total_assets: FinancialAmount | None
    total_liabilities: FinancialAmount | None
    net_worth: FinancialAmount | None
    liquid_assets: FinancialAmount | None
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    assets_breakdown: list[AssetBreakdownItem] = Field(default_factory=list)
    positions: list[NetWorthPosition] = Field(default_factory=list)
    financial_structure: FinancialStructure | None = None
    coverage: FinancialPositionCoverage | None = None


class FinancialBreakdownFilters(StrictFinancialModel):
    transaction_type: Literal["expense", "income"]
    categories: list[str] | None = None
    exclude_categories: list[str] | None = None
    min_amount: FinancialAmount | None = None
    max_amount: FinancialAmount | None = None
    group_by: Literal["category", "day", "week", "month"] | None
    sort_by: Literal["amount", "name"]
    category_match: Literal["exact", "root"]
    category_view: Literal["root", "leaf", "full_path"]
    respect_ei_exclusion: bool


class MonthlyAccountBalance(StrictFinancialModel):
    date: BusinessDate
    balance: FinancialAmount | None
    change: FinancialAmount | None = Field(
        description="Balance less the preceding observed month close. Unavailable "
        "for the first point and across gaps in balance coverage."
    )


class FinancialCategoryAmount(StrictFinancialModel):
    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    amount: FinancialAmount
    percentage: FinancialPercent
    transaction_count: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    category_view: Literal["root", "leaf", "full_path"] | None = None


class FinancialTrendAmount(StrictFinancialModel):
    period: str
    amount: FinancialAmount
    percentage: FinancialPercent | None = None


class FinancialTransactionSample(StrictFinancialModel):
    date: BusinessDate
    description: str
    category: str
    amount: FinancialAmount
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class FinancialComparisonPeriod(StrictFinancialModel):
    start_date: BusinessDate
    end_date: BusinessDate
    amount: FinancialAmount


class FinancialCategoryComparison(StrictFinancialModel):
    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    category_view: Literal["root", "leaf", "full_path"]
    current_amount: FinancialAmount
    previous_amount: FinancialAmount
    change_amount: FinancialAmount
    change_pct: FinancialPercent | None
    current_percentage: FinancialPercent
    previous_percentage: FinancialPercent
    share_change_points: FinancialPercent
    trailing_average: FinancialAmount | None = None
    change_from_trailing_average: FinancialAmount | None = None
    change_from_trailing_average_pct: FinancialPercent | None = None
    trailing_periods: list[FinancialComparisonPeriod] = Field(default_factory=list)


class FinancialPeriodComparison(StrictFinancialModel):
    compare_to: str
    current_start_date: BusinessDate | None
    current_end_date: BusinessDate | None
    previous_start_date: BusinessDate | None
    previous_end_date: BusinessDate | None
    prev_total: FinancialAmount
    change_pct: FinancialPercent | None
    percentage_state: Literal["available", "unavailable"]
    percentage_unavailable_reason: Literal["zero_baseline"] | None
    change_amount: FinancialAmount
    categories: list[FinancialCategoryComparison] = Field(default_factory=list)
    alignment: Literal["calendar_month", "calendar_month_to_date"] | None = None
    trailing_months: int | None = Field(default=None, ge=1)
    trailing_average: FinancialAmount | None = None
    change_from_trailing_average: FinancialAmount | None = None
    change_from_trailing_average_pct: FinancialPercent | None = None
    current_period_state: Literal["partial", "complete"] | None = None
    trailing_periods: list[FinancialComparisonPeriod] = Field(default_factory=list)


class FinancialExpenseBreakdown(StrictFinancialModel):
    period: str
    start_date: BusinessDate | None
    end_date: BusinessDate | None
    total_expense: FinancialAmount
    source_transaction_count: int = Field(ge=0)
    matched_transaction_count: int = Field(ge=0)
    categories: list[FinancialCategoryAmount]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    filters: FinancialBreakdownFilters
    trend: list[FinancialTrendAmount] = Field(default_factory=list)
    comparison: FinancialPeriodComparison | None = None
    transactions: list[FinancialTransactionSample] = Field(default_factory=list)


class FinancialIncomeBreakdown(StrictFinancialModel):
    period: str
    start_date: BusinessDate | None
    end_date: BusinessDate | None
    total_income: FinancialAmount
    source_transaction_count: int = Field(ge=0)
    matched_transaction_count: int = Field(ge=0)
    sources: list[FinancialCategoryAmount]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    filters: FinancialBreakdownFilters
    trend: list[FinancialTrendAmount] = Field(default_factory=list)
    comparison: FinancialPeriodComparison | None = None
    transactions: list[FinancialTransactionSample] = Field(default_factory=list)


class FinancialMonthlyEstimate(StrictFinancialModel):
    source: Literal["user_estimate"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    confirmed_at: Timestamp
    income_stability: str
    income: MonthlyFinancialAmount
    expense: MonthlyFinancialAmount
    net: MonthlyFinancialAmount
