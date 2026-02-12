"""
Schemas for recurring app subscriptions.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FrequencyType = Literal["weekly", "monthly", "yearly"]


class SubscriptionCreateRequest(BaseModel):
    """Request payload for creating a subscription."""

    model_config = ConfigDict(strict=False)

    ledger_id: str = Field(..., description="Target ledger ID")
    name: str = Field(..., min_length=1, max_length=255)
    amount: float = Field(..., gt=0)
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    frequency: FrequencyType = Field(default="monthly")
    next_billing_date: date
    category_id: str | None = None
    account_id: str
    auto_post: bool = False
    active: bool = True


class SubscriptionUpdateRequest(BaseModel):
    """Request payload for updating a subscription."""

    model_config = ConfigDict(strict=False)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    amount: float | None = Field(default=None, gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    frequency: FrequencyType | None = None
    next_billing_date: date | None = None
    category_id: str | None = None
    account_id: str | None = None
    auto_post: bool | None = None
    active: bool | None = None


class SubscriptionResponse(BaseModel):
    """Subscription response payload."""

    model_config = ConfigDict(strict=True)

    id: str
    ledger_id: str
    name: str
    amount: float
    currency: str
    frequency: str
    next_billing_date: str
    category_id: str | None = None
    account_id: str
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

    ledger_id: str = Field(..., description="Target ledger ID")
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
    next_billing_date: str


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
