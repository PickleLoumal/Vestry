"""Typed financial boundary shared by normalized Quant-package tools."""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.agents.quant.engines.models import (
    HistoricalDrawdownAnalysis,
    MacroObservation,
    RunwayProjection,
    RunwayState,
    SpendingRiskAssessment,
)
from vestry.agents.quant.models import QuantReport
from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint


def _assert_finite_numbers(value: Any, *, path: str = "result") -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{path} contains a non-finite number")
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError(f"{path} contains a non-finite decimal")
    if isinstance(value, dict):
        for key, item in value.items():
            _assert_finite_numbers(item, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_finite_numbers(item, path=f"{path}.{index}")


class QuantToolQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str = Field(pattern=r"^ledger:.+")
    tool_name: str = Field(min_length=1)
    as_of: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    start_date: str | None = None
    end_date: str | None = None
    category_range: QuantCategoryRange | None = None
    exclude_from_ei: bool | None = None
    arguments: dict[str, Any]
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_fingerprint(self) -> QuantToolQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("quant query scope ledger identity mismatch")
        parsed_as_of = date.fromisoformat(self.as_of)
        parsed_start = date.fromisoformat(self.start_date) if self.start_date else None
        parsed_end = date.fromisoformat(self.end_date) if self.end_date else None
        if (
            parsed_start is not None
            and parsed_end is not None
            and parsed_start > parsed_end
        ):
            raise ValueError("quant query scope window is inverted")
        if parsed_end is not None and parsed_end > parsed_as_of:
            raise ValueError("quant query scope end_date exceeds as_of")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("quant query scope timezone is invalid") from exc
        expected = scope_fingerprint(self.model_dump(exclude={"scope_fingerprint"}))
        if self.scope_fingerprint != expected:
            raise ValueError("quant query scope fingerprint mismatch")
        return self


class QuantCategoryRange(BaseModel):
    """Canonical category inclusion range, independent from output grouping."""

    model_config = ConfigDict(strict=True, extra="forbid")

    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    match: Literal["exact", "root"]
    view: Literal["root", "leaf", "full_path"]

    @model_validator(mode="after")
    def validate_labels(self) -> QuantCategoryRange:
        for field_name in ("include", "exclude"):
            values = getattr(self, field_name)
            if any(not value.strip() for value in values):
                raise ValueError("quant category range labels must be non-empty")
            if len({value.casefold() for value in values}) != len(values):
                raise ValueError("quant category range labels must be unique")
        return self


class QuantToolResultEnvelope(BaseModel):
    """Strict common wire envelope for every normalized Quant result."""

    model_config = ConfigDict(strict=True, extra="forbid")

    availability: Literal["available", "partial", "empty", "unavailable"]
    query_scope: QuantToolQueryScope
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    summary_text: str = Field(min_length=1)
    summary: str | None = Field(default=None, min_length=1)
    reporting_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    health: QuantHealth | None = None
    claim_constraints: list[str] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    tool_name: str | None = None

    @model_validator(mode="after")
    def validate_scope_identity(self) -> QuantToolResultEnvelope:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("quant result scope fingerprint mismatch")
        if self.health is not None:
            expected_availability = {
                "healthy": "available",
                "partial": "partial",
                "empty": "empty",
                "unavailable": "unavailable",
            }[self.health.status]
            if self.availability != expected_availability:
                raise ValueError(
                    "quant result availability differs from typed health status"
                )
        expected_currency = self.query_scope.reporting_currency
        payload = self.model_dump(mode="python")

        def nested_currency(*path: str) -> str | None:
            value: Any = payload
            for key in path:
                if not isinstance(value, dict):
                    return None
                value = value.get(key)
            if not isinstance(value, str):
                return None
            normalized = value.strip().upper()
            return normalized if normalized else None

        currency_paths = (
            ("reporting_currency",),
            ("balance", "currency"),
            ("expense_breakdown", "currency"),
            ("income_breakdown", "currency"),
            ("budget_diagnostics", "currency"),
            ("report", "simulation", "reporting_currency"),
            ("report", "metrics", "net_worth", "reporting_currency"),
            ("report", "meta", "analysis_scope", "reporting_currency"),
        )
        mismatched = [
            ".".join(path)
            for path in currency_paths
            if (currency := nested_currency(*path)) is not None
            and currency != expected_currency
        ]
        if mismatched:
            raise ValueError(
                "quant result reporting currency differs from query scope at "
                + ", ".join(mismatched)
            )
        return self


DecimalString = Annotated[
    str,
    Field(pattern=r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$"),
]
FiniteNumber = int | float | Decimal | DecimalString


class _StrictQuantModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class QuantHealth(_StrictQuantModel):
    status: Literal["healthy", "partial", "empty", "unavailable"]
    available_sources: list[str] = Field(default_factory=list)
    failed_sources: list[str] = Field(default_factory=list)
    missing_data_types: list[str] = Field(default_factory=list)
    stale_data_warning: bool = False
    user_action_required: str | None = None
    error_details: dict[str, Any] = Field(default_factory=dict)


class QuantCashFlowRow(_StrictQuantModel):
    period: str = Field(pattern=r"^\d{4}-\d{2}$")
    income: FiniteNumber
    expense: FiniteNumber
    net: FiniteNumber
    is_partial: bool = False
    transaction_count: int = Field(default=0, ge=0)


class QuantCashFlowWindow(_StrictQuantModel):
    mode: Literal["trailing_months", "complete_months"]
    months: int = Field(ge=1)
    as_of: str
    start_date: str
    end_date: str
    periods: list[str]
    partial_periods: list[str]


class QuantCashFlowSummary(_StrictQuantModel):
    income_total: FiniteNumber
    expense_total: FiniteNumber
    net_total: FiniteNumber
    month_count: int = Field(ge=0)


class QuantLiquidityCoverage(_StrictQuantModel):
    state: Literal["available", "unavailable", "not_applicable"]
    months: FiniteNumber | None
    liquid_assets: FiniteNumber | None = None
    average_monthly_expense: FiniteNumber | None = None
    reason: str | None = None


class QuantFinancialStructure(_StrictQuantModel):
    liquid_assets: FiniteNumber | None
    liquidity_coverage: QuantLiquidityCoverage | None = None
    operational_net_worth: FiniteNumber | None = None
    debt_quality_score: FiniteNumber | None = None
    mortgage_debt: FiniteNumber | None = None
    other_debt: FiniteNumber | None = None
    installment_commitments: FiniteNumber = Field(default=0, ge=0)
    diagnosis_tags: list[str] = Field(default_factory=list)


class QuantAssetBreakdown(_StrictQuantModel):
    account_id: str | None = None
    is_liquid: bool | None = None
    name: str
    value: FiniteNumber
    allocation: FiniteNumber


class QuantBalance(_StrictQuantModel):
    total_assets: FiniteNumber | None
    total_liabilities: FiniteNumber | None
    net_worth: FiniteNumber | None
    liquid_assets: FiniteNumber | None
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    assets_breakdown: list[QuantAssetBreakdown] = Field(default_factory=list)
    financial_structure: QuantFinancialStructure | None = None


class QuantBreakdownFilters(_StrictQuantModel):
    categories: list[str] | None = None
    exclude_categories: list[str] | None = None
    min_amount: FiniteNumber | None = None
    max_amount: FiniteNumber | None = None
    group_by: Literal["category", "day", "week", "month"]
    sort_by: Literal["amount", "name"]
    category_match: Literal["exact", "root"]
    category_view: Literal["root", "leaf", "full_path"]
    exclude_from_ei: bool


class QuantCategoryAmount(_StrictQuantModel):
    category_id: str | None = None
    root_category_id: str | None = None
    name: str
    path: str
    amount: FiniteNumber
    percentage: FiniteNumber
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    category_view: Literal["root", "leaf", "full_path"] | None = None


class QuantTrendAmount(_StrictQuantModel):
    period: str
    amount: FiniteNumber
    percentage: FiniteNumber | None = None


class QuantTransactionSample(_StrictQuantModel):
    date: str
    description: str
    category: str
    amount: FiniteNumber
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class QuantComparisonPeriod(_StrictQuantModel):
    start_date: str
    end_date: str
    amount: FiniteNumber


class QuantCategoryComparison(_StrictQuantModel):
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


class QuantPeriodComparison(_StrictQuantModel):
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


class QuantExpenseBreakdown(_StrictQuantModel):
    period: str
    start_date: str | None
    end_date: str | None
    total_expense: FiniteNumber
    source_transaction_count: int = Field(default=0, ge=0)
    matched_transaction_count: int = Field(default=0, ge=0)
    categories: list[QuantCategoryAmount]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    filters: QuantBreakdownFilters
    trend: list[QuantTrendAmount] = Field(default_factory=list)
    comparison: QuantPeriodComparison | None = None
    transactions: list[QuantTransactionSample] = Field(default_factory=list)


class QuantIncomeBreakdown(_StrictQuantModel):
    period: str
    start_date: str | None
    end_date: str | None
    total_income: FiniteNumber
    source_transaction_count: int = Field(default=0, ge=0)
    matched_transaction_count: int = Field(default=0, ge=0)
    sources: list[QuantCategoryAmount]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    filters: QuantBreakdownFilters
    trend: list[QuantTrendAmount] = Field(default_factory=list)
    comparison: QuantPeriodComparison | None = None
    transactions: list[QuantTransactionSample] = Field(default_factory=list)


class QuantBudgetCategory(_StrictQuantModel):
    category_id: str | None = None
    category: str
    category_type: Literal["fixed_candidate", "sparse_observed", "variable_observed"]
    classification_basis: str
    requires_user_confirmation: bool
    monthly_amounts: dict[str, FiniteNumber]
    average: FiniteNumber
    median: FiniteNumber
    max: FiniteNumber
    standard_deviation: FiniteNumber
    variance: FiniteNumber
    p75: FiniteNumber
    p90: FiniteNumber
    p95: FiniteNumber
    reserve_hint: FiniteNumber
    active_months: int = Field(ge=0)
    zero_months: int = Field(ge=0)
    coefficient_of_variation: FiniteNumber
    anomaly_months: list[str]
    sparse: bool


class QuantBudgetCashFlowSummary(_StrictQuantModel):
    average_income: FiniteNumber
    average_expense: FiniteNumber
    average_net: FiniteNumber
    savings_rate_ratio: FiniteNumber | None
    savings_rate_percent: FiniteNumber | None
    fixed_candidate_share: FiniteNumber | None
    liquidity_coverage: QuantLiquidityCoverage | None


class QuantBudgetDiagnostics(_StrictQuantModel):
    period: str
    months: list[str]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    categories: list[QuantBudgetCategory]
    cash_flow: list[QuantCashFlowRow]
    cash_flow_window: QuantCashFlowWindow
    cash_flow_summary: QuantBudgetCashFlowSummary | None


class QuantDeepScanSummary(_StrictQuantModel):
    net_worth: FiniteNumber | None = None
    total_assets: FiniteNumber | None = None
    total_liabilities: FiniteNumber | None = None
    reporting_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    liquid_assets: FiniteNumber | None = None
    liquidity_coverage_months: FiniteNumber | None = None
    liquidity_coverage_state: str | None = None
    zero_income_emergency_coverage_months: FiniteNumber | None = None
    avg_burn: FiniteNumber | None = None
    volatility: str | None = None
    net_burn_runway_months: FiniteNumber | None = None
    net_burn_runway_state: str | None = None
    net_burn_runway_status: str | None = None
    savings_rate_percent: FiniteNumber | None = None
    shock_net: FiniteNumber | None = None
    recovery_months: FiniteNumber | None = None


class QuantAccountSnapshot(_StrictQuantModel):
    id: str
    name: str
    type: str
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    current_balance: FiniteNumber
    account_role: str
    include_net_worth: bool
    is_liquid: bool | None = None
    card_network: str
    last_activity_date: str | None = None


class QuantFormulaEvidenceInput(_StrictQuantModel):
    name: str
    value: str
    source: Literal["evidence"]
    evidence_alias: str
    unit: str
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    quantity_identity: dict[str, Any]


class QuantFormulaAnalysisHorizonInput(_StrictQuantModel):
    name: str
    value: str
    source: Literal["constant"]
    unit: Literal["day"]
    dimension: Literal["day"]
    provenance: Literal["analysis_horizon"]
    start_date: str
    end_date: str
    day_count: Literal["inclusive", "exclusive_start"]
    quantity_identity: dict[str, Any]


class QuantFormulaCalendarMonthHorizonInput(_StrictQuantModel):
    name: str
    value: str
    source: Literal["constant"]
    unit: Literal["month"]
    dimension: Literal["month"]
    provenance: Literal["analysis_horizon"]
    start_date: str
    end_date: str
    month_count: Literal["complete_calendar_months"]
    quantity_identity: dict[str, Any]


class QuantFormulaUnitConversionInput(_StrictQuantModel):
    name: str
    value: str
    source: Literal["constant"]
    unit: Literal["scalar", "month"]
    dimension: Literal["scalar", "month"]
    provenance: Literal["unit_conversion"]
    conversion: Literal["ratio_to_percentage", "months_per_year", "months_per_quarter"]
    quantity_identity: dict[str, Any]


QuantFormulaInput = (
    QuantFormulaEvidenceInput
    | QuantFormulaAnalysisHorizonInput
    | QuantFormulaCalendarMonthHorizonInput
    | QuantFormulaUnitConversionInput
)


class QuantFormulaResult(_StrictQuantModel):
    formula: str
    label: str | None = None
    ok: bool
    attribution_expression: str | None = None
    computed: str | None = None
    unit: str | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    per_unit: str | None = None
    measure: str | None = None
    derived_scope: dict[str, Any] | None = None
    inputs: list[QuantFormulaInput] = Field(default_factory=list)
    error_code: str | None = None
    error: str | None = None
    invalid_inputs: list[str] = Field(default_factory=list)
    actual_identity: dict[str, Any] | None = None
    expected_identity: dict[str, Any] | None = None
    available_corrections: list[str] = Field(default_factory=list)


class QuantDeepScanResult(QuantToolResultEnvelope):
    report: QuantReport
    summary: QuantDeepScanSummary


class QuantBalanceResult(QuantToolResultEnvelope):
    balance: QuantBalance


class QuantExpenseResult(QuantToolResultEnvelope):
    expense_breakdown: QuantExpenseBreakdown


class QuantIncomeResult(QuantToolResultEnvelope):
    income_breakdown: QuantIncomeBreakdown


class QuantCashFlowResult(QuantToolResultEnvelope):
    cash_flow: list[QuantCashFlowRow]
    cash_flow_summary: QuantCashFlowSummary
    cash_flow_window: QuantCashFlowWindow


class QuantBudgetDiagnosticsResult(QuantToolResultEnvelope):
    budget_diagnostics: QuantBudgetDiagnostics


class QuantSimulationState(_StrictQuantModel):
    expense_original: FiniteNumber
    expense_currency: str = Field(pattern=r"^[A-Z]{3}$")
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    fx_rate_used: FiniteNumber
    expense_reporting_amount: FiniteNumber
    expense_buffered_reporting_amount: FiniteNumber
    safety_margin_pct: FiniteNumber
    liquid_assets_pre: FiniteNumber | None
    liquid_assets_post: FiniteNumber | None
    emergency_coverage_pre_months: FiniteNumber | None
    emergency_coverage_post_months: FiniteNumber | None
    emergency_coverage_pre_state: RunwayState
    emergency_coverage_post_state: RunwayState
    net_burn_runway_pre_months: FiniteNumber | None
    net_burn_runway_post_months: FiniteNumber | None
    net_burn_runway_pre_state: RunwayState
    net_burn_runway_post_state: RunwayState
    recovery_months_to_restore_spend: FiniteNumber | None = None
    status: str


class QuantLiquidAssetsBreakdown(_StrictQuantModel):
    liquid_assets: FiniteNumber | None
    breakdown: list[QuantAssetBreakdown]


class QuantSimulationMetrics(_StrictQuantModel):
    liquid_assets_breakdown: QuantLiquidAssetsBreakdown | None = None
    avg_monthly_income: FiniteNumber | None = None
    avg_monthly_expense: FiniteNumber | None = None
    avg_monthly_net_flow: FiniteNumber | None = None
    error: str | None = None


class QuantSpendingReport(_StrictQuantModel):
    simulation: QuantSimulationState
    metrics: QuantSimulationMetrics
    risk_assessment: SpendingRiskAssessment | None = None


class QuantSimulationResult(QuantToolResultEnvelope):
    report: QuantSpendingReport


class QuantDrawdownResult(QuantToolResultEnvelope, HistoricalDrawdownAnalysis):
    pass


class QuantAccountSnapshotResult(QuantToolResultEnvelope):
    account: QuantAccountSnapshot | None = None


class QuantFormulaResults(QuantToolResultEnvelope):
    results: list[QuantFormulaResult]
    context_snapshot: dict[str, str]
    batch_status: Literal["success", "partial", "failed"]
    success_count: int = Field(ge=0)
    failure_count: int = Field(ge=0)
    error: Literal[True] | None = None
    error_code: Literal["formula_batch_failed"] | None = None
    retryable: bool | None = None

    @model_validator(mode="after")
    def validate_batch_lifecycle(self) -> QuantFormulaResults:
        actual_success = sum(result.ok for result in self.results)
        actual_failure = len(self.results) - actual_success
        if self.success_count != actual_success or self.failure_count != actual_failure:
            raise ValueError("formula batch counts differ from result rows")
        expected_status = (
            "failed"
            if actual_success == 0
            else "partial"
            if actual_failure
            else "success"
        )
        if self.batch_status != expected_status:
            raise ValueError("formula batch status differs from result rows")
        if expected_status == "failed":
            if self.error is not True or self.error_code != "formula_batch_failed":
                raise ValueError("failed formula batch requires a failure envelope")
            if self.retryable is None:
                raise ValueError("failed formula batch requires retry semantics")
        elif (
            self.error is not None
            or self.error_code is not None
            or self.retryable is not None
        ):
            raise ValueError("successful formula rows cannot use a failure envelope")
        return self


class QuantRunwayInputValue(_StrictQuantModel):
    value: FiniteNumber | None = Field(ge=0)
    source: Literal["explicit", "ledger", "onboarding_baseline", "derived"]


class QuantRunwayInputSnapshot(_StrictQuantModel):
    liquid_assets: QuantRunwayInputValue
    monthly_income: QuantRunwayInputValue | None = None
    monthly_expense: QuantRunwayInputValue | None = None
    monthly_net_burn: QuantRunwayInputValue


class QuantRunwayProjectionResult(QuantToolResultEnvelope, RunwayProjection):
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    health: QuantHealth
    input_source: Literal["ledger", "explicit", "mixed"]
    cash_flow_window: QuantCashFlowWindow | None = None
    baseline_source: Literal["user_estimate", "mixed_value", "real_history"] | None = (
        None
    )
    input_snapshot: QuantRunwayInputSnapshot

    @model_validator(mode="after")
    def validate_runway_health(self) -> QuantRunwayProjectionResult:
        if self.health.status == "healthy" and self.status == "UNAVAILABLE":
            raise ValueError("healthy runway projections cannot be unavailable")
        if self.health.status == "empty" and self.status != "UNAVAILABLE":
            raise ValueError("empty runway projections must be unavailable")
        if self.health.status not in {"healthy", "empty", "partial"}:
            raise ValueError(
                "runway projections support healthy, partial or empty states"
            )
        return self


class QuantRiskDrawdownResult(QuantToolResultEnvelope, HistoricalDrawdownAnalysis):
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    health: QuantHealth
    input_source: Literal["ledger", "explicit", "mixed"]

    @model_validator(mode="after")
    def validate_drawdown_method_health(self) -> QuantRiskDrawdownResult:
        if self.calculation_method == "benchmark_estimate":
            if self.health.status != "partial" or not self.source_issues:
                raise ValueError(
                    "benchmark drawdown estimates require partial health and "
                    "source issues"
                )
        elif self.health.status != "healthy":
            raise ValueError(
                "observed or no-position drawdown results require healthy status"
            )
        return self


class QuantPrepayVsInvestResult(QuantToolResultEnvelope):
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    health: QuantHealth
    prepay_npv: FiniteNumber
    invest_npv: FiniteNumber
    prepay_irr_percent: FiniteNumber
    invest_irr_percent: FiniteNumber
    recommendation: Literal["prepay", "invest"]
    net_benefit_invest_over_prepay: FiniteNumber
    investment_final_value: FiniteNumber
    calculation_method: Literal["npv_monthly_cash_flow"]
    assumption_source: Literal["explicit"]

    @model_validator(mode="after")
    def validate_valuation_health(self) -> QuantPrepayVsInvestResult:
        if self.health.status != "healthy":
            raise ValueError("deterministic valuation results must be healthy")
        net_benefit = Decimal(str(self.net_benefit_invest_over_prepay))
        expected_net_benefit = Decimal(str(self.invest_npv)) - Decimal(
            str(self.prepay_npv)
        )
        if abs(net_benefit - expected_net_benefit) > Decimal("0.01"):
            raise ValueError("valuation net benefit differs from the two NPVs")
        expected_recommendation = "invest" if net_benefit > 0 else "prepay"
        if self.recommendation != expected_recommendation:
            raise ValueError("valuation recommendation differs from signed net benefit")
        if Decimal(str(self.investment_final_value)) < 0:
            raise ValueError("investment final value cannot be negative")
        return self


class QuantMacroIndicatorsResult(QuantToolResultEnvelope):
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    health: QuantHealth
    observations: list[MacroObservation]
    source: Literal["openbb", "unavailable"]
    retrieved_at: str
    source_issues: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_provider_availability(self) -> QuantMacroIndicatorsResult:
        try:
            retrieved_at = datetime.fromisoformat(
                self.retrieved_at.replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise ValueError("macro retrieved_at must be an ISO timestamp") from exc
        if retrieved_at.tzinfo is None:
            raise ValueError("macro retrieved_at must include a timezone")

        metric_ids = [observation.metric_id for observation in self.observations]
        if len(metric_ids) != len(set(metric_ids)):
            raise ValueError("macro observations must contain unique metric ids")
        available_count = len(metric_ids)
        if self.source == "unavailable":
            if (
                available_count
                or self.health.status != "unavailable"
                or not self.source_issues
            ):
                raise ValueError(
                    "an unavailable macro provider requires a reason and cannot "
                    "publish values"
                )
        elif available_count == 3:
            if self.health.status != "healthy":
                raise ValueError("complete macro indicators require healthy status")
        elif available_count:
            if self.health.status != "partial" or not self.source_issues:
                raise ValueError(
                    "incomplete macro indicators require partial health and "
                    "source issues"
                )
        else:
            raise ValueError(
                "a named macro provider must publish at least one indicator"
            )
        return self


class QuantBurnObservation(_StrictQuantModel):
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    burn: FiniteNumber = Field(ge=0)
    transaction_count: int = Field(ge=0)


class QuantBurnStatsResult(QuantToolResultEnvelope):
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    health: QuantHealth
    input_source: Literal["ledger"]
    cash_flow_window: QuantCashFlowWindow
    observation_count: int = Field(ge=0)
    source_transaction_count: int = Field(ge=0)
    observations: list[QuantBurnObservation]
    mean: FiniteNumber
    median: FiniteNumber
    std: FiniteNumber
    mad: FiniteNumber
    volatility: Literal["Unknown", "Very High", "High", "Moderate", "Low"]

    @model_validator(mode="after")
    def validate_burn_source_health(self) -> QuantBurnStatsResult:
        if self.observation_count < 1:
            raise ValueError("burn statistics require at least one observation")
        if self.observation_count != len(self.observations):
            raise ValueError("burn observation count differs from source series")
        if self.source_transaction_count != sum(
            observation.transaction_count for observation in self.observations
        ):
            raise ValueError("burn transaction count differs from source series")
        expected_status = "empty" if self.source_transaction_count == 0 else "healthy"
        if self.health.status != expected_status:
            raise ValueError("ledger burn health differs from source activity")
        for name in ("mean", "median", "std", "mad"):
            if Decimal(str(getattr(self, name))) < 0:
                raise ValueError(f"burn statistic {name} cannot be negative")
        return self


_RESULT_MODELS: dict[str, type[QuantToolResultEnvelope]] = {
    "quant_deep_scan": QuantDeepScanResult,
    "quant_get_balance": QuantBalanceResult,
    "quant_get_expenses": QuantExpenseResult,
    "quant_get_income": QuantIncomeResult,
    "quant_get_cashflow": QuantCashFlowResult,
    "quant_get_budget_diagnostics": QuantBudgetDiagnosticsResult,
    "quant_simulate_spending": QuantSimulationResult,
    "quant_analyze_drawdown": QuantDrawdownResult,
    "quant_account_snapshot": QuantAccountSnapshotResult,
    "quant_eval_formula": QuantFormulaResults,
    "cashflow_project_runway": QuantRunwayProjectionResult,
    "risk_analyze_drawdown": QuantRiskDrawdownResult,
    "valuation_prepay_vs_invest": QuantPrepayVsInvestResult,
    "market_macro_indicators": QuantMacroIndicatorsResult,
    "scoring_burn_stats": QuantBurnStatsResult,
}

NORMALIZED_QUANT_TOOL_NAMES = frozenset(_RESULT_MODELS)


def validate_quant_tool_result(
    tool_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    _assert_finite_numbers(payload)
    result_model = _RESULT_MODELS.get(tool_name)
    if result_model is None:
        raise ValueError(f"unknown normalized Quant tool: {tool_name}")
    validated = result_model.model_validate(payload)
    if validated.query_scope.tool_name != tool_name:
        raise ValueError("quant result tool identity mismatch")
    health = payload.get("health")
    if isinstance(health, dict):
        raw_status = health.get("status")
        status = str(getattr(raw_status, "value", raw_status) or "").strip().lower()
        expected_availability = {
            "partial": "partial",
            "empty": "empty",
            "unavailable": "unavailable",
        }.get(status, "available")
        if validated.availability != expected_availability:
            raise ValueError("quant result availability differs from data health")
    return validated.model_dump(mode="json", exclude_unset=True)


def quant_tool_output_schema(tool_name: str | None = None) -> dict[str, Any]:
    result_model = _RESULT_MODELS.get(str(tool_name or ""))
    return (result_model or QuantToolResultEnvelope).model_json_schema()


def make_quant_query_scope(
    *,
    ledger_id: str,
    tool_name: str,
    as_of: str,
    timezone: str,
    reporting_currency: str,
    arguments: dict[str, Any],
    start_date: str | None = None,
    end_date: str | None = None,
    category_range: dict[str, Any] | None = None,
    exclude_from_ei: bool | None = None,
) -> dict[str, Any]:
    payload = canonical_scope_payload(
        {
            "ledger_id": ledger_id,
            "entity_scope": f"ledger:{ledger_id}",
            "tool_name": tool_name,
            "as_of": as_of,
            "timezone": timezone,
            "reporting_currency": reporting_currency.upper(),
            "start_date": start_date,
            "end_date": end_date,
            "category_range": category_range,
            "exclude_from_ei": exclude_from_ei,
            "arguments": arguments,
        }
    )
    payload["scope_fingerprint"] = scope_fingerprint(payload)
    return QuantToolQueryScope.model_validate(payload).model_dump(mode="json")


__all__ = [
    "NORMALIZED_QUANT_TOOL_NAMES",
    "QuantCategoryRange",
    "QuantToolQueryScope",
    "QuantToolResultEnvelope",
    "make_quant_query_scope",
    "quant_tool_output_schema",
    "validate_quant_tool_result",
]
