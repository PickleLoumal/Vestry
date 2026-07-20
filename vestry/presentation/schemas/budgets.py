"""
Schemas for budget planning and tracking.
"""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.ledger.currencies import normalize_currency_code

BudgetScopeType = Literal["total", "category", "tag"]
BudgetPlanSaveScope = Literal["this_month", "from_month"]
TBudgetScopeModel = TypeVar("TBudgetScopeModel", bound=BaseModel)


def _normalize_budget_scope_payload(data: Any) -> Any:
    if not isinstance(data, dict):
        return data

    payload = dict(data)
    category_id = payload.get("category_id")
    scope_ref_id = payload.get("scope_ref_id")
    scope_type = payload.get("scope_type")

    if scope_ref_id is None and category_id is not None:
        payload["scope_ref_id"] = category_id
        scope_ref_id = category_id

    if (
        category_id is None
        and scope_ref_id is not None
        and scope_type in (None, "category")
    ):
        payload["category_id"] = scope_ref_id

    if scope_type is None:
        payload["scope_type"] = "category" if scope_ref_id is not None else "total"

    return payload


def _validate_budget_scope_model(model: TBudgetScopeModel) -> TBudgetScopeModel:
    scope_type = model.scope_type
    scope_value = model.scope_value
    scope_ref_id = model.scope_ref_id
    category_id = getattr(model, "category_id", None)

    if scope_type == "total":
        if (
            scope_value is not None
            or scope_ref_id is not None
            or category_id is not None
        ):
            raise ValueError(
                "total scope cannot include scope_value, scope_ref_id, or category_id"
            )
        return model

    if scope_type == "category":
        if scope_ref_id is None:
            raise ValueError("category scope requires scope_ref_id")
        if scope_value is not None:
            raise ValueError("category scope cannot include scope_value")
        if category_id is not None and category_id != scope_ref_id:
            raise ValueError("category scope category_id must match scope_ref_id")
        if category_id is None and hasattr(model, "category_id"):
            model.category_id = scope_ref_id
        return model

    if scope_type == "tag":
        if scope_value is None or not str(scope_value).strip():
            raise ValueError("tag scope requires scope_value")
        if scope_ref_id is not None or category_id is not None:
            raise ValueError("tag scope cannot include scope_ref_id or category_id")
        return model

    msg = f"Unsupported scope_type: {scope_type!r}"
    raise ValueError(msg)


class BudgetUpsertRequest(BaseModel):
    """Request payload for creating/updating a budget target."""

    model_config = ConfigDict(strict=False)

    period_type: Literal["month"]
    period_value: str = Field(
        ...,
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="Budget month in YYYY-MM format",
    )
    amount: float = Field(..., gt=0)
    currency: str = Field(..., min_length=3, max_length=3)
    comparison_amount_base: float | None = Field(
        default=None,
        gt=0,
        description="Optional explicit comparison amount in ledger reporting currency",
    )
    comparison_currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        description="Comparison/reporting currency. Must equal ledger.reporting_currency when provided.",
    )
    comparison_policy: Literal["fixed_at_create"] = Field(default="fixed_at_create")
    category_id: str | None = Field(default=None, description="Optional category scope")
    scope_type: BudgetScopeType = Field(default="total")
    scope_value: str | None = Field(
        default=None, description="Budget scope string value"
    )
    scope_ref_id: str | None = Field(
        default=None,
        description="Optional category UUID for category-backed scopes",
    )

    @field_validator("currency", "comparison_currency")
    @classmethod
    def validate_currency_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_currency_code(value)

    @model_validator(mode="before")
    @classmethod
    def _normalize_scope(cls, data: Any) -> Any:
        return _normalize_budget_scope_payload(data)

    @model_validator(mode="after")
    def _validate_scope(self) -> BudgetUpsertRequest:
        return _validate_budget_scope_model(self)


class BudgetResponse(BaseModel):
    """Budget entry response."""

    model_config = ConfigDict(strict=True)

    id: str
    period_type: str
    period_value: str
    category_id: str | None = None
    scope_type: BudgetScopeType = "total"
    scope_value: str | None = None
    scope_ref_id: str | None = None
    amount: float
    currency: str
    budget_amount_original: float
    budget_currency_original: str
    comparison_amount_base: float
    comparison_currency: str
    comparison_policy: str

    @model_validator(mode="before")
    @classmethod
    def _normalize_scope(cls, data: Any) -> Any:
        return _normalize_budget_scope_payload(data)

    @model_validator(mode="after")
    def _validate_scope(self) -> BudgetResponse:
        return _validate_budget_scope_model(self)


class BudgetListResponse(BaseModel):
    """List response for budgets."""

    model_config = ConfigDict(strict=True)

    items: list[BudgetResponse]
    total: int


class BudgetComparisonItem(BaseModel):
    """Single scoped budget comparison row."""

    model_config = ConfigDict(strict=True)

    id: str
    category_id: str | None = None
    scope_type: BudgetScopeType = "total"
    scope_value: str | None = None
    scope_ref_id: str | None = None
    category_name: str
    amount: float
    spent: float
    remaining: float
    utilization_pct: float
    currency: str

    @model_validator(mode="before")
    @classmethod
    def _normalize_scope(cls, data: Any) -> Any:
        return _normalize_budget_scope_payload(data)

    @model_validator(mode="after")
    def _validate_scope(self) -> BudgetComparisonItem:
        return _validate_budget_scope_model(self)


class BudgetComparisonResponse(BaseModel):
    """Budget versus spending summary for a period."""

    model_config = ConfigDict(strict=True)

    period_type: str
    period_value: str
    items: list[BudgetComparisonItem]
    total_budget: float
    total_spent: float
    total_remaining: float
    total_utilization_pct: float


class BudgetDeleteResponse(BaseModel):
    """Deletion response for budgets."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str


class BudgetPlanCategoryAllocation(BaseModel):
    """Editable allocation for one root expense category."""

    model_config = ConfigDict(strict=False)

    category_id: str
    amount: float = Field(ge=0)


class BudgetPlanTagAllocation(BaseModel):
    """Editable allocation for one required business tag."""

    model_config = ConfigDict(strict=False)

    tag: str
    amount: float = Field(ge=0)


class BudgetPlanCategoryItem(BaseModel):
    """Resolved category row for the MPVP budget plan."""

    model_config = ConfigDict(strict=True)

    category_id: str
    category_name: str
    allocated_amount: float
    spent: float
    remaining: float
    utilization_pct: float
    allocation_pct: float
    period_daily_budget_amount: float
    daily_budget_amount: float


class BudgetPlanTagItem(BaseModel):
    """Resolved tag row for the MPVP budget plan."""

    model_config = ConfigDict(strict=True)

    tag: str
    allocated_amount: float
    spent: float
    remaining: float
    utilization_pct: float
    allocation_pct: float
    period_daily_budget_amount: float
    daily_budget_amount: float


class BudgetPlanPace(BaseModel):
    """Dynamic monthly budget pacing and historical run-out risk."""

    model_config = ConfigDict(strict=True)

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


class BudgetPlanResponse(BaseModel):
    """Resolved monthly global budget plan."""

    model_config = ConfigDict(strict=True)

    month: str
    source_type: Literal["override", "template", "empty"]
    effective_month: str | None = None
    total_amount: float
    currency: str
    allocated_amount: float
    tag_allocated_amount: float = 0.0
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
    tags: list[BudgetPlanTagItem]


class BudgetPlanSaveRequest(BaseModel):
    """Save a complete budget plan snapshot."""

    model_config = ConfigDict(strict=False)

    scope: BudgetPlanSaveScope
    month: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    total_amount: float = Field(gt=0)
    currency: str = Field(..., min_length=3, max_length=3)
    allocations: list[BudgetPlanCategoryAllocation] = Field(default_factory=list)
    tag_allocations: list[BudgetPlanTagAllocation] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def validate_currency_code(cls, value: str) -> str:
        return normalize_currency_code(value)
