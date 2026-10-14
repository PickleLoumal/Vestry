"""Typed financial boundary shared by normalized Quant-package tools."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import Field, model_validator

from vestry.agents.quant.models import (
    AssetBreakdownItem,
    FinancialStructure,
    QuantReport,
)
from vestry.application.services.financial_tool_contract import (
    FinancialToolResultEnvelope,
    FiniteNumber,
    StrictFinancialModel,
)
from vestry.application.services.ledger_read_contract import StatementPaymentStatus
from vestry.domain.financial_metrics import assert_finite_numbers


class QuantCashFlowRow(StrictFinancialModel):
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    income: FiniteNumber
    expense: FiniteNumber
    net: FiniteNumber
    is_partial: bool
    transaction_count: int = Field(ge=0)


class QuantCashFlowWindow(StrictFinancialModel):
    mode: Literal["trailing_months", "complete_months", "custom"]
    months: int = Field(ge=1)
    as_of: str
    start_date: str
    end_date: str
    periods: list[str]
    partial_periods: list[str]


class QuantCashFlowSummary(StrictFinancialModel):
    income_total: FiniteNumber
    expense_total: FiniteNumber
    net_total: FiniteNumber
    month_count: int = Field(ge=0)

    monthly_average: dict[Literal["income", "expense", "net"], FiniteNumber] | None = (
        None
    )


class QuantPositionCoverage(StrictFinancialModel):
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


class QuantBalance(StrictFinancialModel):
    total_assets: FiniteNumber | None
    total_liabilities: FiniteNumber | None
    net_worth: FiniteNumber | None
    liquid_assets: FiniteNumber | None
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    assets_breakdown: list[AssetBreakdownItem] = Field(default_factory=list)
    financial_structure: FinancialStructure | None = None
    coverage: QuantPositionCoverage | None = None


class QuantBreakdownFilters(StrictFinancialModel):
    categories: list[str] | None = None
    exclude_categories: list[str] | None = None
    min_amount: FiniteNumber | None = None
    max_amount: FiniteNumber | None = None
    group_by: Literal["category", "day", "week", "month"]
    sort_by: Literal["amount", "name"]
    category_match: Literal["exact", "root"]
    category_view: Literal["root", "leaf", "full_path"]
    respect_ei_exclusion: bool


class QuantCategoryAmount(StrictFinancialModel):
    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    amount: FiniteNumber
    percentage: FiniteNumber
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    category_view: Literal["root", "leaf", "full_path"] | None = None


class QuantTrendAmount(StrictFinancialModel):
    period: str
    amount: FiniteNumber
    percentage: FiniteNumber | None = None


class QuantTransactionSample(StrictFinancialModel):
    date: str
    description: str
    category: str
    amount: FiniteNumber
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class QuantComparisonPeriod(StrictFinancialModel):
    start_date: str
    end_date: str
    amount: FiniteNumber


class QuantCategoryComparison(StrictFinancialModel):
    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    category_view: Literal["root", "leaf", "full_path"]
    current_amount: FiniteNumber
    previous_amount: FiniteNumber
    change_amount: FiniteNumber
    change_pct: FiniteNumber | None
    current_percentage: FiniteNumber
    previous_percentage: FiniteNumber
    share_change_points: FiniteNumber
    trailing_average: FiniteNumber | None = None
    change_from_trailing_average: FiniteNumber | None = None
    change_from_trailing_average_pct: FiniteNumber | None = None
    trailing_periods: list[QuantComparisonPeriod] = Field(default_factory=list)


class QuantPeriodComparison(StrictFinancialModel):
    compare_to: str
    current_start_date: str | None
    current_end_date: str | None
    previous_start_date: str | None
    previous_end_date: str | None
    prev_total: FiniteNumber
    change_pct: FiniteNumber | None
    percentage_state: Literal["available", "unavailable"]
    percentage_unavailable_reason: Literal["zero_baseline"] | None
    change_amount: FiniteNumber
    categories: list[QuantCategoryComparison] = Field(default_factory=list)
    alignment: Literal["calendar_month", "calendar_month_to_date"] | None = None
    trailing_months: int | None = Field(default=None, ge=1)
    trailing_average: FiniteNumber | None = None
    change_from_trailing_average: FiniteNumber | None = None
    change_from_trailing_average_pct: FiniteNumber | None = None
    current_period_state: Literal["partial", "complete"] | None = None
    trailing_periods: list[QuantComparisonPeriod] = Field(default_factory=list)


class QuantExpenseBreakdown(StrictFinancialModel):
    period: str
    start_date: str | None
    end_date: str | None
    total_expense: FiniteNumber
    source_transaction_count: int = Field(ge=0)
    matched_transaction_count: int = Field(ge=0)
    categories: list[QuantCategoryAmount]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    filters: QuantBreakdownFilters
    trend: list[QuantTrendAmount] = Field(default_factory=list)
    comparison: QuantPeriodComparison | None = None
    transactions: list[QuantTransactionSample] = Field(default_factory=list)


class QuantIncomeBreakdown(StrictFinancialModel):
    period: str
    start_date: str | None
    end_date: str | None
    total_income: FiniteNumber
    source_transaction_count: int = Field(ge=0)
    matched_transaction_count: int = Field(ge=0)
    sources: list[QuantCategoryAmount]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    filters: QuantBreakdownFilters
    trend: list[QuantTrendAmount] = Field(default_factory=list)
    comparison: QuantPeriodComparison | None = None
    transactions: list[QuantTransactionSample] = Field(default_factory=list)


class QuantDeepScanMetricSummary(StrictFinancialModel):
    net_worth: FiniteNumber | None = None
    total_assets: FiniteNumber | None = None
    total_liabilities: FiniteNumber | None = None
    reporting_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    liquid_assets: FiniteNumber | None = None
    zero_income_emergency_coverage_months: FiniteNumber | None = None
    avg_burn: FiniteNumber | None = None
    net_burn_runway_months: FiniteNumber | None = None
    net_burn_runway_state: str | None = None
    monthly_net_burn: FiniteNumber | None = None
    savings_rate_percent: FiniteNumber | None = None


class QuantAccountSnapshot(StrictFinancialModel):
    id: str
    name: str
    type: str
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    current_balance: FiniteNumber
    statement_payment_status: StatementPaymentStatus | None = None
    installment_outstanding_amount: FiniteNumber | None = None
    account_role: str
    include_net_worth: bool
    card_network: str
    last_activity_date: str | None = None


class QuantDeepScanResult(FinancialToolResultEnvelope):
    report: QuantReport
    metric_summary: QuantDeepScanMetricSummary

    @model_validator(mode="after")
    def validate_report_currency(self) -> QuantDeepScanResult:
        expected = self.reporting_currency
        if (
            self.report.metrics.net_worth is not None
            and self.report.metrics.net_worth.reporting_currency != expected
        ):
            raise ValueError("quant deep-scan net-worth currency mismatch")
        analysis_scope = self.report.meta.get("analysis_scope")
        if isinstance(analysis_scope, dict):
            scope_currency = (
                str(analysis_scope.get("reporting_currency") or "").strip().upper()
            )
            if scope_currency and scope_currency != expected:
                raise ValueError("quant deep-scan analysis-scope currency mismatch")
        return self


class QuantBalanceResult(FinancialToolResultEnvelope):
    balance: QuantBalance

    @model_validator(mode="after")
    def validate_balance_currency(self) -> QuantBalanceResult:
        if self.balance.currency != self.reporting_currency:
            raise ValueError("quant balance currency mismatch")
        return self


class QuantExpenseResult(FinancialToolResultEnvelope):
    expense_breakdown: QuantExpenseBreakdown

    @model_validator(mode="after")
    def validate_expense_currency(self) -> QuantExpenseResult:
        if self.expense_breakdown.currency != self.reporting_currency:
            raise ValueError("quant expense currency mismatch")
        return self


class QuantIncomeResult(FinancialToolResultEnvelope):
    income_breakdown: QuantIncomeBreakdown

    @model_validator(mode="after")
    def validate_income_currency(self) -> QuantIncomeResult:
        if self.income_breakdown.currency != self.reporting_currency:
            raise ValueError("quant income currency mismatch")
        return self


class QuantMonthlyEstimate(StrictFinancialModel):
    source: Literal["user_estimate"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    confirmed_at: str
    income_stability: str
    income: FiniteNumber
    expense: FiniteNumber
    net: FiniteNumber


class QuantCashFlowResult(FinancialToolResultEnvelope):
    cash_flow: list[QuantCashFlowRow]
    cash_flow_summary: QuantCashFlowSummary
    cash_flow_window: QuantCashFlowWindow
    monthly_estimate: QuantMonthlyEstimate | None = None


class QuantAccountSnapshotResult(FinancialToolResultEnvelope):
    account: QuantAccountSnapshot | None = None


class QuantDeepScanMaterializedToolResult(QuantDeepScanResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["quant_deep_scan"]


class QuantBalanceMaterializedToolResult(QuantBalanceResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["quant_get_balance"]


class QuantExpenseMaterializedToolResult(QuantExpenseResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["quant_get_expenses"]


class QuantIncomeMaterializedToolResult(QuantIncomeResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["quant_get_income"]


class QuantCashFlowMaterializedToolResult(QuantCashFlowResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["quant_get_cashflow"]


class QuantAccountSnapshotMaterializedToolResult(QuantAccountSnapshotResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["quant_account_snapshot"]


_RESULT_MODELS: dict[str, type[FinancialToolResultEnvelope]] = {
    "quant_deep_scan": QuantDeepScanResult,
    "quant_get_balance": QuantBalanceResult,
    "quant_get_expenses": QuantExpenseResult,
    "quant_get_income": QuantIncomeResult,
    "quant_get_cashflow": QuantCashFlowResult,
    "quant_account_snapshot": QuantAccountSnapshotResult,
}

_MATERIALIZED_RESULT_MODELS: dict[str, type[FinancialToolResultEnvelope]] = {
    "quant_deep_scan": QuantDeepScanMaterializedToolResult,
    "quant_get_balance": QuantBalanceMaterializedToolResult,
    "quant_get_expenses": QuantExpenseMaterializedToolResult,
    "quant_get_income": QuantIncomeMaterializedToolResult,
    "quant_get_cashflow": QuantCashFlowMaterializedToolResult,
    "quant_account_snapshot": QuantAccountSnapshotMaterializedToolResult,
}

NORMALIZED_QUANT_TOOL_NAMES = frozenset(_RESULT_MODELS)


def validate_quant_tool_result(
    tool_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    assert_finite_numbers(payload, path="result")
    result_model = _RESULT_MODELS.get(tool_name)
    if result_model is None:
        raise ValueError(f"unknown normalized Quant tool: {tool_name}")
    validated = result_model.model_validate(payload)
    if validated.query_scope.tool_name != tool_name:
        raise ValueError("quant result tool identity mismatch")
    return validated.model_dump(mode="json", exclude_unset=True)


def quant_tool_output_schema(tool_name: str) -> dict[str, Any]:
    result_model = _RESULT_MODELS.get(tool_name)
    if result_model is None:
        raise ValueError(f"unknown normalized Quant tool: {tool_name}")
    return result_model.model_json_schema()


def quant_tool_materialized_output_schema(tool_name: str) -> dict[str, Any]:
    result_model = _MATERIALIZED_RESULT_MODELS.get(tool_name)
    if result_model is None:
        raise ValueError(f"unknown normalized Quant tool: {tool_name}")
    return result_model.model_json_schema()


def validate_quant_materialized_tool_result(
    tool_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    assert_finite_numbers(payload, path="result")
    result_model = _MATERIALIZED_RESULT_MODELS.get(tool_name)
    if result_model is None:
        raise ValueError(f"unknown normalized Quant tool: {tool_name}")
    validated = result_model.model_validate(payload)
    if validated.query_scope.tool_name != tool_name or validated.tool_name != tool_name:
        raise ValueError("quant materialized result tool identity mismatch")
    return validated.model_dump(mode="json", exclude_unset=True)


__all__ = [
    "NORMALIZED_QUANT_TOOL_NAMES",
    "QuantAccountSnapshotMaterializedToolResult",
    "QuantBalanceMaterializedToolResult",
    "QuantCashFlowMaterializedToolResult",
    "QuantDeepScanMaterializedToolResult",
    "QuantDeepScanMetricSummary",
    "QuantExpenseMaterializedToolResult",
    "QuantIncomeMaterializedToolResult",
    "quant_tool_materialized_output_schema",
    "quant_tool_output_schema",
    "validate_quant_materialized_tool_result",
    "validate_quant_tool_result",
]
