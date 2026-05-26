"""
Schemas for recurring app subscriptions.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vestry.ledger.currencies import normalize_currency_code

FrequencyType = Literal["weekly", "monthly", "quarterly", "yearly"]


class SubscriptionCreateRequest(BaseModel):
    """Request payload for creating a subscription."""

    model_config = ConfigDict(strict=False)

    name: str = Field(..., min_length=1, max_length=255)
    amount: float = Field(..., gt=0)
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    frequency: FrequencyType = Field(default="monthly")
    billing_anchor_date: date
    category_id: str | None = None
    account_id: str
    tags: list[str] = Field(default_factory=list)
    auto_post: bool = False
    active: bool = True

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return normalize_currency_code(value)


class SubscriptionUpdateRequest(BaseModel):
    """Request payload for updating a subscription."""

    model_config = ConfigDict(strict=False)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    amount: float | None = Field(default=None, gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    frequency: FrequencyType | None = None
    billing_anchor_date: date | None = None
    category_id: str | None = None
    account_id: str | None = None
    tags: list[str] | None = None
    auto_post: bool | None = None
    active: bool | None = None

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_currency_code(value)


class SubscriptionResponse(BaseModel):
    """Subscription response payload."""

    model_config = ConfigDict(strict=True)

    id: str
    name: str
    amount: float
    currency: str
    frequency: str
    billing_anchor_date: str
    next_due_date: str
    created_at: str
    paid_occurrence_dates: list[str]
    category_id: str | None = None
    account_id: str
    tags: list[str]
    auto_post: bool
    active: bool


class SubscriptionListResponse(BaseModel):
    """List response for subscriptions."""

    model_config = ConfigDict(strict=True)

    items: list[SubscriptionResponse]
    total: int


class SubscriptionAutoPostRunRequest(BaseModel):
    """Request payload to trigger subscription auto-posting."""

    model_config = ConfigDict(strict=False)

    as_of: date | None = Field(
        default=None, description="Process due subscriptions up to this date"
    )


class SubscriptionAutoPostItem(BaseModel):
    """Single posted subscription event."""

    model_config = ConfigDict(strict=True)

    subscription_id: str
    transaction_id: str
    name: str
    amount: float
    currency: str
    posted_date: str
    next_due_date: str


class SubscriptionAutoPostResponse(BaseModel):
    """Result of subscription auto-post run."""

    model_config = ConfigDict(strict=True)

    as_of: str
    posted_count: int
    posted: list[SubscriptionAutoPostItem]


class SubscriptionDeleteResponse(BaseModel):
    """Deletion response for subscriptions."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str
