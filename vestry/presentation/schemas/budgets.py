"""
Schemas for budget planning and tracking.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class BudgetUpsertRequest(BaseModel):
    """Request payload for creating/updating a budget target."""

    model_config = ConfigDict(strict=False)

    period_type: Literal["week", "month", "year"]
    period_value: str = Field(..., min_length=4, max_length=16)
    amount: float = Field(..., gt=0)
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    comparison_amount_base: float | None = Field(
        default=None,
        gt=0,
        description="Optional explicit comparison amount in ledger base currency",
    )
    comparison_currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        description="Comparison/reporting currency. Must equal ledger.base_currency when provided.",
    )
    comparison_policy: Literal["fixed_at_create"] = Field(default="fixed_at_create")
    category_id: str | None = Field(default=None, description="Optional category scope")


class BudgetResponse(BaseModel):
    """Budget entry response."""

    model_config = ConfigDict(strict=True)

    id: str
    period_type: str
    period_value: str
    category_id: str | None = None
    amount: float
    currency: str
    budget_amount_original: float
    budget_currency_original: str
    comparison_amount_base: float
    comparison_currency: str
    comparison_policy: str


class BudgetListResponse(BaseModel):
    """List response for budgets."""

    model_config = ConfigDict(strict=True)

    items: list[BudgetResponse]
    total: int


class BudgetComparisonItem(BaseModel):
    """Single category/total budget comparison row."""

    model_config = ConfigDict(strict=True)

    id: str
    category_id: str | None = None
    category_name: str
    amount: float
    spent: float
    remaining: float
    utilization_pct: float
    currency: str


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
