"""
Schemas for budget planning and tracking.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.application.services.budget_plan import (
    BudgetForecast as _BudgetForecast,
)
from vestry.application.services.budget_plan import (
    BudgetPlanAvailable as _BudgetPlanAvailable,
)
from vestry.application.services.budget_plan import (
    BudgetPlanCategoryItem as _BudgetPlanCategoryItem,
)
from vestry.application.services.budget_plan import (
    BudgetPlanTagItem as _BudgetPlanTagItem,
)
from vestry.ledger.currencies import (
    normalize_currency_code,
    validate_currency_amount_precision,
)

BudgetScopeType = Literal["total", "category", "tag"]
BudgetPlanSaveScope = Literal["this_month", "from_month"]
TBudgetScopeModel = TypeVar("TBudgetScopeModel", bound=BaseModel)
BudgetPlanCategoryItem = _BudgetPlanCategoryItem
BudgetForecast = _BudgetForecast
BudgetPlanResponse = _BudgetPlanAvailable
BudgetPlanTagItem = _BudgetPlanTagItem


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
    amount: Decimal = Field(..., gt=0, allow_inf_nan=False)
    currency: str = Field(..., min_length=3, max_length=3)
    comparison_amount_base: Decimal | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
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
        validate_currency_amount_precision(self.amount, self.currency)
        if self.comparison_amount_base is not None and self.comparison_currency:
            validate_currency_amount_precision(
                self.comparison_amount_base,
                self.comparison_currency,
            )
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
    amount: Decimal = Field(ge=0, allow_inf_nan=False)


class BudgetPlanTagAllocation(BaseModel):
    """Editable allocation for one required business tag."""

    model_config = ConfigDict(strict=False)

    tag: str
    amount: Decimal = Field(ge=0, allow_inf_nan=False)


class BudgetPlanAmounts(BaseModel):
    """Exact money and allocation constraints shared by plan entry points."""

    model_config = ConfigDict(strict=False)

    total_amount: Decimal = Field(gt=0, allow_inf_nan=False)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    allocations: list[BudgetPlanCategoryAllocation] = Field(default_factory=list)
    tag_allocations: list[BudgetPlanTagAllocation] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def validate_currency_code(cls, value: str | None) -> str | None:
        return normalize_currency_code(value) if value is not None else None

    @model_validator(mode="after")
    def validate_money_precision(self) -> BudgetPlanAmounts:
        if self.currency is not None:
            validate_currency_amount_precision(self.total_amount, self.currency)
        for label, rows, key in (
            ("category", self.allocations, "category_id"),
            ("tag", self.tag_allocations, "tag"),
        ):
            keys = [getattr(row, key).strip() for row in rows]
            if any(not value for value in keys) or len(keys) != len(set(keys)):
                raise ValueError(f"{label} allocations require unique non-empty {key}")
            for row in rows:
                if self.currency is not None:
                    validate_currency_amount_precision(row.amount, self.currency)
            if sum((row.amount for row in rows), Decimal(0)) > self.total_amount:
                raise ValueError(f"{label} allocations cannot exceed total_amount")
        return self


class BudgetPlanSaveRequest(BudgetPlanAmounts):
    """Save a complete budget plan snapshot."""

    scope: BudgetPlanSaveScope
    month: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    currency: str = Field(..., min_length=3, max_length=3)
