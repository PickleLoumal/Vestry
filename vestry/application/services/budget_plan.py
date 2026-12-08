"""Typed read contract and application facade for monthly budget plans."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from vestry.financial_types import ExactDecimal
from vestry.ledger.business_date import normalize_timezone_name
from vestry.ledger.currencies import normalize_currency_code
from vestry.temporal_types import BusinessDate


class BudgetPlanQueryScope(BaseModel):
    """Canonical identity of one budget-plan read."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    as_of: BusinessDate = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    timezone: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    category_grain: Literal["root_expense"]
    respect_budget_exclusion: bool
    assumed_total_amount: str | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    total_authority: Literal["caller_assumption"] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def validate_canonical_scope(self) -> BudgetPlanQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("budget query scope must identify its ledger")
        date.fromisoformat(self.as_of)
        if normalize_timezone_name(self.timezone) != self.timezone:
            raise ValueError("budget query scope timezone is not canonical")
        if normalize_currency_code(self.reporting_currency) != self.reporting_currency:
            raise ValueError("budget query scope currency is not canonical")
        if (self.assumed_total_amount is None) != (self.total_authority is None):
            raise ValueError(
                "budget query scope assumption amount and authority must be paired"
            )
        if self.assumed_total_amount is not None:
            amount = Decimal(self.assumed_total_amount)
            if (
                not amount.is_finite()
                or amount <= 0
                or _canonical_decimal_text(amount) != self.assumed_total_amount
            ):
                raise ValueError("budget query scope assumed total is not canonical")
        return self


class BudgetAllocationStatistics(BaseModel):
    """Complete-month spending distribution in the plan reporting currency."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    months: list[str]
    calculation: dict[str, Any] = Field(json_schema_extra={"x-vql-role": "provenance"})
    mean_amount: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency", "per_unit": "month"},
        description="Mean complete-month spending in the reporting currency.",
    )
    three_month_average_amount: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency", "per_unit": "month"},
        description="Mean spending over the latest three complete calendar months.",
    )
    standard_deviation_amount: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency", "per_unit": "month"},
        description="Population standard deviation of complete-month spending.",
    )
    coefficient_of_variation: float | None = Field(json_schema_extra={"unit": "ratio"})
    p50_amount: ExactDecimal | None = Field(
        default=None,
        json_schema_extra={"currency_field": "currency", "per_unit": "month"},
    )
    p75_amount: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency", "per_unit": "month"}
    )
    p90_amount: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency", "per_unit": "month"}
    )
    p95_amount: ExactDecimal = Field(
        json_schema_extra={"currency_field": "currency", "per_unit": "month"}
    )
    sample_month_count: int = Field(json_schema_extra={"unit": "month"})
    active_months: int = Field(json_schema_extra={"unit": "month"})
    zero_months: int = Field(json_schema_extra={"unit": "month"})


class BudgetForecastDay(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    day: int
    date: BusinessDate
    actual_spend: ExactDecimal | None
    actual_cumulative_spend: ExactDecimal | None
    forecast_spend: ExactDecimal | None
    forecast_cumulative_spend: ExactDecimal | None
    utilization_pct: float | None
    is_over_budget: bool


class BudgetForecast(BaseModel):
    """The same backend calculation contract for total, category and tag scopes."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    calculation: dict[str, Any] = Field(json_schema_extra={"x-vql-role": "provenance"})
    availability: Literal["available", "unavailable"]
    unavailable_reason: str | None
    period_state: Literal["current", "past", "future"]
    projection_method: Literal["actual", "historical", "current_rate", "mixed", "none"]
    pace_status: Literal["on_pace", "reserve", "deficit", "past", "future", "no_budget"]
    health: Literal[
        "on_track",
        "watch",
        "at_risk",
        "critical",
        "exhausted",
        "unknown",
        "complete",
        "no_budget",
    ]
    eta_status: Literal[
        "no_budget",
        "period_complete",
        "already_over_budget",
        "unavailable",
        "runs_out_before_month_end",
        "lasts_until_month_end",
    ]
    observed_day_count: int
    rate_sample_day_count: int
    commitments_available: bool
    daily_points: list[BudgetForecastDay]
    period_day_count: int
    has_budget: bool
    budget_exhausted: bool
    actual_ratio: float | None
    expected_ratio: float | None
    projected_ratio: float | None
    observed_daily_average: ExactDecimal | None
    today_spend: ExactDecimal | None
    today_budget_ratio: float | None
    overspend_amount: ExactDecimal | None
    headroom_ratio: float | None
    pace_ratio: float | None
    exhaustion_day: float | None
    exhaustion_date: BusinessDate | None
    historical_sample_count: int
    historical_window_months: int
    historical_risk_band: Literal["low", "watch", "high", "critical"] | None
    historical_unavailable_reason: str | None
    spent: ExactDecimal | None
    pending_amount: ExactDecimal | None
    committed_amount: ExactDecimal | None
    daily_rate: ExactDecimal | None
    even_daily_amount: ExactDecimal | None
    daily_budget_amount: ExactDecimal | None = Field(
        description=(
            "Remaining budget per day, including the cutoff day; zero after the period."
        )
    )
    remaining_daily_amount: ExactDecimal | None
    projected_month_end_amount: ExactDecimal | None
    projected_remaining_spend: ExactDecimal | None
    expected_amount: ExactDecimal | None
    reserve_amount: ExactDecimal | None
    deficit_amount: ExactDecimal | None
    remaining_budget_after_forecast: ExactDecimal | None
    historical_projected_p25_amount: ExactDecimal | None
    historical_projected_p50_amount: ExactDecimal | None
    historical_projected_p75_amount: ExactDecimal | None
    actual_pct: float | None = Field(json_schema_extra={"unit": "percent"})
    expected_pct: float | None = Field(json_schema_extra={"unit": "percent"})
    delta_pct: float | None = Field(json_schema_extra={"unit": "percent"})
    projected_utilization_pct: float | None = Field(
        json_schema_extra={"unit": "percent"}
    )
    historical_risk_pct: float | None = Field(json_schema_extra={"unit": "percent"})


class BudgetPlanSubcategorySpend(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str
    category_name: str
    spent: ExactDecimal
    share_pct: float | None


class BudgetPlanCategoryItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str
    category_name: str
    allocated_amount: ExactDecimal
    spent: ExactDecimal
    remaining: ExactDecimal
    utilization_pct: float | None = Field(
        description=(
            "Actual budget utilization: spent / allocated budget * 100; "
            "monetary usage, not elapsed calendar time."
        )
    )
    overspend_amount: ExactDecimal
    overspend_pct: float | None
    allocation_pct: float
    period_daily_budget_amount: ExactDecimal
    daily_budget_amount: ExactDecimal
    forecast: BudgetForecast

    allocation_stats: BudgetAllocationStatistics | None = None
    subcategories: list[BudgetPlanSubcategorySpend] = Field(default_factory=list)


class BudgetPlanLeafAllocation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str
    parent_category_id: str
    name: str
    amount: ExactDecimal


class BudgetPlanTagItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    tag: str
    allocated_amount: ExactDecimal
    spent: ExactDecimal
    remaining: ExactDecimal
    utilization_pct: float | None = Field(
        description=(
            "Actual budget utilization: spent / allocated budget * 100; "
            "monetary usage, not elapsed calendar time."
        )
    )
    overspend_amount: ExactDecimal
    overspend_pct: float | None
    allocation_pct: float
    period_daily_budget_amount: ExactDecimal
    daily_budget_amount: ExactDecimal
    forecast: BudgetForecast

    allocation_stats: BudgetAllocationStatistics | None = None


class BudgetPlanDefinitionCategory(BaseModel):
    """One authored category allocation, without execution-time metrics."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str = Field(min_length=1)
    category_name: str = Field(min_length=1)
    allocated_amount: ExactDecimal


class BudgetPlanDefinitionTag(BaseModel):
    """One authored budget-tag allocation, without execution-time metrics."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    tag: str = Field(min_length=1)
    allocated_amount: ExactDecimal


class _BudgetPlanIdentity(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    issues: list[str] = Field(default_factory=list)
    query_scope: BudgetPlanQueryScope
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    ledger_id: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")

    @model_validator(mode="after")
    def validate_scope_identity(self) -> _BudgetPlanIdentity:
        if self.ledger_id != self.query_scope.ledger_id:
            raise ValueError("budget result ledger identity mismatch")
        if self.timezone != self.query_scope.timezone:
            raise ValueError("budget result timezone mismatch")
        if self.month != self.query_scope.month:
            raise ValueError("budget result month mismatch")
        return self


class BudgetPlanAvailable(_BudgetPlanIdentity):
    """A real effective plan whose financial facts may be consumed."""

    availability: Literal["available"]
    unavailable_reason: None = None
    source_revision: str = Field(min_length=1)
    source_type: Literal["override", "template", "assumed"]
    effective_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    total_amount: ExactDecimal
    period_month_count: Literal[1] = Field(
        default=1,
        description=(
            "Duration of this calendar-month budget. Divide a period amount "
            "by this duration to obtain a monthly rate."
        ),
        json_schema_extra={"unit": "month"},
    )
    currency: str
    allocated_amount: ExactDecimal
    tag_allocated_amount: ExactDecimal
    tag_unallocated_amount: ExactDecimal
    tag_unallocated_pct: float
    unallocated_amount: ExactDecimal
    spent: ExactDecimal
    remaining: ExactDecimal
    utilization_pct: float | None = Field(
        description=(
            "Actual budget utilization: spent / allocated budget * 100; "
            "monetary usage, not elapsed calendar time."
        )
    )
    period_start: BusinessDate
    period_end: BusinessDate
    as_of_date: BusinessDate
    period_day_count: int = Field(
        description="Total calendar days in the budget period."
    )
    elapsed_day_count: int = Field(
        description="Calendar days elapsed in the budget period as of as_of_date."
    )
    remaining_day_count: int
    period_daily_budget_amount: ExactDecimal
    daily_budget_amount: ExactDecimal
    forecast: BudgetForecast
    other_spending_forecast: BudgetForecast
    categories: list[BudgetPlanCategoryItem]
    leaf_allocations: list[BudgetPlanLeafAllocation] = Field(default_factory=list)
    tags: list[BudgetPlanTagItem]

    @model_validator(mode="after")
    def validate_result_scope(self) -> BudgetPlanAvailable:
        if self.currency != self.query_scope.reporting_currency:
            raise ValueError("budget result currency differs from query scope")
        if self.as_of_date != self.query_scope.as_of:
            raise ValueError("budget result as_of differs from query scope")
        period_start = date.fromisoformat(self.period_start)
        period_end = date.fromisoformat(self.period_end)
        if period_start > period_end:
            raise ValueError("budget result period is inverted")
        return self


class BudgetPlanUnavailable(_BudgetPlanIdentity):
    """No effective plan; deliberately contains no financial quantities."""

    availability: Literal["unavailable"]
    unavailable_reason: Literal["no_effective_plan"]
    source_revision: None = None
    source_type: Literal["empty"]
    effective_month: None = None


BudgetPlanReadResult = Annotated[
    BudgetPlanAvailable | BudgetPlanUnavailable,
    Field(discriminator="availability"),
]
_BUDGET_PLAN_RESULT_ADAPTER = TypeAdapter(BudgetPlanReadResult)


class BudgetPlanDefinitionAvailable(_BudgetPlanIdentity):
    """Stable authored plan definition used by reads and replacement proposals."""

    availability: Literal["available"]
    unavailable_reason: None = None
    source_revision: str = Field(min_length=1)
    source_type: Literal["override", "template"]
    effective_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    total_amount: ExactDecimal
    period_month_count: Literal[1] = Field(
        default=1,
        description=(
            "Duration of this calendar-month budget. Divide a period amount "
            "by this duration to obtain a monthly rate."
        ),
        json_schema_extra={"unit": "month"},
    )
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    allocated_amount: ExactDecimal
    tag_allocated_amount: ExactDecimal
    unallocated_amount: ExactDecimal
    categories: list[BudgetPlanDefinitionCategory]
    leaf_allocations: list[BudgetPlanLeafAllocation] = Field(default_factory=list)
    tags: list[BudgetPlanDefinitionTag]

    @model_validator(mode="after")
    def validate_definition_currency(self) -> BudgetPlanDefinitionAvailable:
        if self.currency != self.query_scope.reporting_currency:
            raise ValueError("budget definition currency differs from query scope")
        return self


BudgetPlanDefinitionResult = Annotated[
    BudgetPlanDefinitionAvailable | BudgetPlanUnavailable,
    Field(discriminator="availability"),
]
_BUDGET_PLAN_DEFINITION_ADAPTER = TypeAdapter(BudgetPlanDefinitionResult)


class BudgetHistoryQueryScope(BaseModel):
    """Canonical identity of one batch monthly budget-history read."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str
    start_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    end_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    as_of: BusinessDate = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    timezone: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    category_grain: Literal["all_expense"]
    respect_budget_exclusion: bool
    fallback_total_amount: str
    fallback_total_authority: Literal["caller_assumption"]
    range_semantics: Literal["complete_months_and_current_mtd"]

    @model_validator(mode="after")
    def validate_canonical_scope(self) -> BudgetHistoryQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("budget history scope must identify its ledger")
        date.fromisoformat(self.as_of)
        if self.start_month > self.end_month:
            raise ValueError("budget history query scope range is inverted")
        if normalize_timezone_name(self.timezone) != self.timezone:
            raise ValueError("budget history query scope timezone is not canonical")
        if normalize_currency_code(self.reporting_currency) != self.reporting_currency:
            raise ValueError("budget history query scope currency is not canonical")
        amount = Decimal(self.fallback_total_amount)
        if (
            not amount.is_finite()
            or amount <= 0
            or _canonical_decimal_text(amount) != self.fallback_total_amount
        ):
            raise ValueError("budget history fallback total is not canonical")
        return self


class BudgetHistoryCategorySpending(BaseModel):
    """Posted root-category spending, including descendants, in reporting currency."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str = Field(min_length=1)
    spent: float
    comparable_spent: float


class BudgetHistoryPoint(BaseModel):
    """Lightweight monthly spend and budget identity."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    spent: ExactDecimal
    comparable_spent: ExactDecimal | None = Field(
        default=None,
        description=(
            "Posted spending through the as-of day of month, capped at month end, "
            "in reporting currency."
        ),
    )
    comparable_as_of_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Inclusive local-date cutoff for comparable_spent.",
    )
    categories: list[BudgetHistoryCategorySpending] | None = Field(
        default=None,
        description=(
            "Root-category amounts from the same posted-flow snapshot. "
            "An empty list confirms zero category spending."
        ),
    )
    total_amount: ExactDecimal
    utilization_pct: float | None = Field(
        description=(
            "Actual budget utilization: spent / allocated budget * 100; "
            "monetary usage, not elapsed calendar time."
        )
    )
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    source_type: Literal["override", "template", "assumed"]
    source_revision: str = Field(min_length=1)
    period_state: Literal["current", "complete"]


class BudgetHistoryReadResult(BaseModel):
    """Typed response for a bounded batch of monthly history points."""

    model_config = ConfigDict(strict=True, extra="forbid")

    query_scope: BudgetHistoryQueryScope
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    ledger_id: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    start_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    end_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    as_of_date: BusinessDate = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    points: list[BudgetHistoryPoint]

    @model_validator(mode="after")
    def validate_scope_identity(self) -> BudgetHistoryReadResult:
        if self.ledger_id != self.query_scope.ledger_id:
            raise ValueError("budget history ledger identity mismatch")
        if self.timezone != self.query_scope.timezone:
            raise ValueError("budget history timezone mismatch")
        if self.start_month != self.query_scope.start_month:
            raise ValueError("budget history start month mismatch")
        if self.end_month != self.query_scope.end_month:
            raise ValueError("budget history end month mismatch")
        if self.as_of_date != self.query_scope.as_of:
            raise ValueError("budget history as_of mismatch")
        return self


_BUDGET_HISTORY_RESULT_ADAPTER = TypeAdapter(BudgetHistoryReadResult)


class BudgetPlanReadRepository(Protocol):
    async def get_forecast(
        self, *, as_of_date: date, account_id: str | None = None
    ) -> dict[str, Any]: ...

    async def get_plan(
        self,
        *,
        month: str,
        as_of_date: date,
        assume_total: Decimal | None = None,
    ) -> dict[str, Any]: ...

    async def get_history(
        self,
        *,
        start_month: date,
        end_month: date,
        as_of_date: date,
        assume_total: Decimal,
    ) -> dict[str, Any]: ...

    async def get_definition(
        self, *, month: str, as_of_date: date
    ) -> dict[str, Any]: ...


class BudgetPlanService:
    """Validate one contract for REST, Chat, and other read consumers."""

    def __init__(self, repository: BudgetPlanReadRepository) -> None:
        self._repository = repository

    async def get_forecast(
        self, *, as_of_date: date, account_id: str | None = None
    ) -> SpendingForecastReadResult:
        return SpendingForecastReadResult.model_validate(
            await self._repository.get_forecast(
                as_of_date=as_of_date, account_id=account_id
            )
        )

    async def get_definition(
        self, *, month: str, as_of_date: date
    ) -> BudgetPlanDefinitionResult:
        payload = await self._repository.get_definition(
            month=month, as_of_date=as_of_date
        )
        return self.validate_definition(payload)

    @staticmethod
    def validate_definition(payload: Any) -> BudgetPlanDefinitionResult:
        return _BUDGET_PLAN_DEFINITION_ADAPTER.validate_python(payload)

    async def get_plan(
        self,
        *,
        month: str,
        as_of_date: date,
        assume_total: Decimal | None = None,
    ) -> BudgetPlanReadResult:
        assume_total = self.validate_assume_total(assume_total, required=False)
        payload = await self._repository.get_plan(
            month=month,
            as_of_date=as_of_date,
            assume_total=assume_total,
        )
        return self.validate(payload)

    @staticmethod
    def validate(payload: Any) -> BudgetPlanReadResult:
        return _BUDGET_PLAN_RESULT_ADAPTER.validate_python(payload)

    async def get_history(
        self,
        *,
        start_month: date,
        end_month: date,
        as_of_date: date,
        assume_total: Decimal,
    ) -> BudgetHistoryReadResult:
        validated_total = self.validate_assume_total(assume_total, required=True)
        assert validated_total is not None
        payload = await self._repository.get_history(
            start_month=start_month,
            end_month=end_month,
            as_of_date=as_of_date,
            assume_total=validated_total,
        )
        return _BUDGET_HISTORY_RESULT_ADAPTER.validate_python(payload)

    @staticmethod
    def validate_assume_total(
        value: Decimal | None,
        *,
        required: bool,
    ) -> Decimal | None:
        if value is None:
            if required:
                raise ValueError("assume_total is required")
            return None
        if not isinstance(value, Decimal):
            raise TypeError("assume_total must be a Decimal")
        if not value.is_finite() or value <= 0:
            raise ValueError("assume_total must be finite and positive")
        return value


def _canonical_decimal_text(value: Decimal) -> str:
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


__all__ = [
    "BudgetHistoryPoint",
    "BudgetHistoryQueryScope",
    "BudgetHistoryReadResult",
    "BudgetPlanAvailable",
    "BudgetPlanDefinitionAvailable",
    "BudgetPlanDefinitionResult",
    "BudgetPlanReadResult",
    "BudgetPlanService",
    "BudgetPlanUnavailable",
]


class SpendingForecastPoint(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    month: str
    period_state: Literal["complete", "current", "future"]
    actual_spend: ExactDecimal | None
    forecast_total_spend: ExactDecimal | None
    forecast_remaining_spend: ExactDecimal | None
    comparable_spend: ExactDecimal | None
    comparable_as_of_date: BusinessDate | None
    projection_method: Literal["actual", "historical", "current_rate", "mixed", "none"]
    availability: Literal["available", "unavailable"]
    unavailable_reason: str | None
    calculation: dict[str, Any] | None = Field(
        json_schema_extra={"x-vql-role": "provenance"}
    )


class SpendingForecastSeries(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    scope: Literal["total", "category", "tag", "other"]
    identity: str | None
    name: str
    average_spend: ExactDecimal | None
    current_spend: ExactDecimal | None
    projected_month_end_amount: ExactDecimal | None
    points: list[SpendingForecastPoint]


class SpendingForecastReadResult(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    query_scope: dict[str, Any]
    scope_fingerprint: str
    ledger_id: str
    account_id: str | None
    as_of_date: BusinessDate
    current_month: str
    timezone: str
    currency: str
    series: list[SpendingForecastSeries]


class SpendingForecastRecord(SpendingForecastPoint):
    scope: Literal["total", "category", "tag", "other"]
    identity: str
    name: str
    currency: str
