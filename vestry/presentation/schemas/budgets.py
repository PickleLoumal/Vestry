"""
Schemas for budget planning and tracking.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class BudgetUpsertRequest(BaseModel):
    """Request payload for creating/updating a budget target."""

    model_config = ConfigDict(strict=False)

    ledger_id: str = Field(..., description="Target ledger ID")
    period_type: Literal["week", "month", "year"]
    period_value: str = Field(..., min_length=4, max_length=16)
    amount: float = Field(..., gt=0)
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    category_id: str | None = Field(default=None, description="Optional category scope")


class BudgetResponse(BaseModel):
    """Budget entry response."""

    model_config = ConfigDict(strict=True)

    id: str
    ledger_id: str
    period_type: str
    period_value: str
    category_id: str | None = None
    amount: float
    currency: str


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
