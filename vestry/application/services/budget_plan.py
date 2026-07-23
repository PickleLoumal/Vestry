"""Typed read contract and application facade for monthly budget plans."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.business_date import normalize_timezone_name
from vestry.ledger.currencies import normalize_currency_code


class BudgetPlanQueryScope(BaseModel):
    """Canonical identity of one budget-plan read."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    as_of: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    timezone: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    category_grain: Literal["root_expense"]
    respect_budget_exclusion: bool

    @model_validator(mode="after")
    def validate_canonical_scope(self) -> BudgetPlanQueryScope:
        date.fromisoformat(self.as_of)
        if normalize_timezone_name(self.timezone) != self.timezone:
            raise ValueError("budget query scope timezone is not canonical")
        if normalize_currency_code(self.reporting_currency) != self.reporting_currency:
            raise ValueError("budget query scope currency is not canonical")
        return self


class BudgetPlanCategoryItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str
    category_name: str
    allocated_amount: float
    spent: float
    remaining: float
    utilization_pct: float
    allocation_pct: float
    period_daily_budget_amount: float
    daily_budget_amount: float


class BudgetPlanLeafAllocation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str
    parent_category_id: str
    name: str
    amount: float


class BudgetPlanTagItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    tag: str
    allocated_amount: float
    spent: float
    remaining: float
    utilization_pct: float
    allocation_pct: float
    period_daily_budget_amount: float
    daily_budget_amount: float


class BudgetPlanDefinitionCategory(BaseModel):
    """One authored category allocation, without execution-time metrics."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    category_id: str = Field(min_length=1)
    category_name: str = Field(min_length=1)
    allocated_amount: float


class BudgetPlanDefinitionTag(BaseModel):
    """One authored budget-tag allocation, without execution-time metrics."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    tag: str = Field(min_length=1)
    allocated_amount: float


class BudgetPlanPace(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    status: Literal["on_pace", "reserve", "deficit", "past", "future", "no_budget"]
    expected_amount: float
    expected_pct: float
    actual_pct: float
    delta_pct: float
    reserve_amount: float
    deficit_amount: float
    expected_basis: Literal["planned", "historical_blend"]
    historical_blend_weight: float
    projected_month_end_amount: float | None = None
    projected_remaining_spend: float
    headroom_ratio: float | None = None
    eta_date: str | None = None
    eta_status: str
    eta_basis: Literal["actual", "historical", "current_rate", "none"]
    projection_method: Literal["historical", "current_rate"]
    historical_risk_pct: float | None = None
    historical_risk_band: Literal["low", "watch", "high", "critical"] | None = None
    historical_sample_count: int
    historical_expected_sample_count: int
    historical_expected_required_sample_count: int
    historical_required_sample_count: int
    historical_effective_sample_count: float
    historical_window_months: int
    historical_projected_p25_amount: float | None = None
    historical_projected_p50_amount: float | None = None
    historical_projected_p75_amount: float | None = None
    historical_eta_date: str | None = None
    historical_unavailable_reason: str | None = None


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
        expected = scope_fingerprint(self.query_scope.model_dump(mode="json"))
        if self.scope_fingerprint != expected:
            raise ValueError("budget result scope fingerprint mismatch")
        return self


class BudgetPlanAvailable(_BudgetPlanIdentity):
    """A real effective plan whose financial facts may be consumed."""

    availability: Literal["available"]
    unavailable_reason: None = None
    source_revision: str = Field(min_length=1)
    source_type: Literal["override", "template"]
    effective_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    total_amount: float
    currency: str
    allocated_amount: float
    tag_allocated_amount: float
    unallocated_amount: float
    spent: float
    remaining: float
    utilization_pct: float
    period_start: str
    period_end: str
    as_of_date: str
    period_day_count: int
    elapsed_day_count: int
    remaining_day_count: int
    period_daily_budget_amount: float
    daily_budget_amount: float
    pace: BudgetPlanPace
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
    total_amount: float
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    allocated_amount: float
    tag_allocated_amount: float
    unallocated_amount: float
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


class _BudgetPlanDefinitionAvailableToolResult(BudgetPlanDefinitionAvailable):
    model_config = ConfigDict(strict=True, extra="allow", allow_inf_nan=False)

    summary_text: str = Field(min_length=1)
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["budget_get_plan"]


class _BudgetPlanDefinitionUnavailableToolResult(BudgetPlanUnavailable):
    model_config = ConfigDict(strict=True, extra="allow", allow_inf_nan=False)

    summary_text: str = Field(min_length=1)
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["budget_get_plan"]


BudgetPlanToolResult = Annotated[
    _BudgetPlanDefinitionAvailableToolResult
    | _BudgetPlanDefinitionUnavailableToolResult,
    Field(discriminator="availability"),
]
_BUDGET_PLAN_TOOL_RESULT_ADAPTER = TypeAdapter(BudgetPlanToolResult)


class _BudgetExecutionAvailableToolResult(BudgetPlanAvailable):
    model_config = ConfigDict(strict=True, extra="allow", allow_inf_nan=False)

    summary_text: str = Field(min_length=1)
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["budget_analyze_execution"]


class _BudgetExecutionUnavailableToolResult(BudgetPlanUnavailable):
    model_config = ConfigDict(strict=True, extra="allow", allow_inf_nan=False)

    summary_text: str = Field(min_length=1)
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["budget_analyze_execution"]


BudgetExecutionToolResult = Annotated[
    _BudgetExecutionAvailableToolResult | _BudgetExecutionUnavailableToolResult,
    Field(discriminator="availability"),
]
_BUDGET_EXECUTION_TOOL_RESULT_ADAPTER = TypeAdapter(BudgetExecutionToolResult)


class BudgetPlanReadRepository(Protocol):
    async def get_plan(
        self,
        *,
        month: str,
        as_of_date: date,
    ) -> dict[str, Any]: ...


class BudgetPlanService:
    """Validate one contract for REST, Chat, and other read consumers."""

    def __init__(self, repository: BudgetPlanReadRepository) -> None:
        self._repository = repository

    async def get_plan(self, *, month: str, as_of_date: date) -> BudgetPlanReadResult:
        payload = await self._repository.get_plan(month=month, as_of_date=as_of_date)
        return self.validate(payload)

    @staticmethod
    def validate(payload: Any) -> BudgetPlanReadResult:
        return _BUDGET_PLAN_RESULT_ADAPTER.validate_python(payload)


def budget_plan_output_schema() -> dict[str, Any]:
    return _BUDGET_PLAN_TOOL_RESULT_ADAPTER.json_schema()


def validate_budget_tool_output(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TypeError("budget tool result must be an object")
    return _BUDGET_PLAN_TOOL_RESULT_ADAPTER.validate_python(payload).model_dump(
        mode="json"
    )


def budget_execution_output_schema() -> dict[str, Any]:
    return _BUDGET_EXECUTION_TOOL_RESULT_ADAPTER.json_schema()


def validate_budget_execution_tool_output(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TypeError("budget execution tool result must be an object")
    return _BUDGET_EXECUTION_TOOL_RESULT_ADAPTER.validate_python(payload).model_dump(
        mode="json"
    )


def budget_plan_definition_from_read(
    result: BudgetPlanReadResult,
) -> BudgetPlanDefinitionResult:
    """Remove all as-of execution metrics at the application boundary."""

    payload = result.model_dump(mode="json")
    if payload["availability"] == "unavailable":
        return _BUDGET_PLAN_DEFINITION_ADAPTER.validate_python(payload)
    definition = {
        key: payload[key]
        for key in (
            "availability",
            "unavailable_reason",
            "issues",
            "query_scope",
            "scope_fingerprint",
            "source_revision",
            "ledger_id",
            "timezone",
            "month",
            "source_type",
            "effective_month",
            "total_amount",
            "currency",
            "allocated_amount",
            "tag_allocated_amount",
            "unallocated_amount",
            "leaf_allocations",
        )
    }
    definition["categories"] = [
        {
            "category_id": item["category_id"],
            "category_name": item["category_name"],
            "allocated_amount": item["allocated_amount"],
        }
        for item in payload["categories"]
    ]
    definition["tags"] = [
        {"tag": item["tag"], "allocated_amount": item["allocated_amount"]}
        for item in payload["tags"]
    ]
    return _BUDGET_PLAN_DEFINITION_ADAPTER.validate_python(definition)


__all__ = [
    "BudgetPlanAvailable",
    "BudgetPlanDefinitionAvailable",
    "BudgetPlanDefinitionResult",
    "BudgetPlanReadResult",
    "BudgetPlanService",
    "BudgetPlanUnavailable",
    "budget_execution_output_schema",
    "budget_plan_definition_from_read",
    "budget_plan_output_schema",
    "validate_budget_execution_tool_output",
    "validate_budget_tool_output",
]
