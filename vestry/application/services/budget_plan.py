"""Typed read contract and application facade for monthly budget plans."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class BudgetPlanQueryScope(BaseModel):
    """Canonical identity of one budget-plan read."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str
    month: str
    as_of: str
    timezone: str
    reporting_currency: str
    category_grain: Literal["root_expense"]
    respect_budget_exclusion: bool


class BudgetPlanCategoryItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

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
    model_config = ConfigDict(strict=True, extra="forbid")

    category_id: str
    parent_category_id: str
    name: str
    amount: float


class BudgetPlanTagItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    tag: str
    allocated_amount: float
    spent: float
    remaining: float
    utilization_pct: float
    allocation_pct: float
    period_daily_budget_amount: float
    daily_budget_amount: float


class BudgetPlanPace(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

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
    model_config = ConfigDict(strict=True, extra="forbid")

    issues: list[str] = Field(default_factory=list)
    query_scope: BudgetPlanQueryScope
    scope_fingerprint: str
    ledger_id: str
    timezone: str
    month: str


class BudgetPlanAvailable(_BudgetPlanIdentity):
    """A real effective plan whose financial facts may be consumed."""

    availability: Literal["available"]
    unavailable_reason: None = None
    source_revision: str
    source_type: Literal["override", "template"]
    effective_month: str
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
