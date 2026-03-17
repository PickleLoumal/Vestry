"""
Piggy Bank schemas for virtual savings management.

Defines request/response models for piggy bank CRUD operations.
Piggy banks are virtual allocations of existing account balances
for specific savings goals.
"""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


# =============================================================================
# Request Schemas
# =============================================================================


class PiggyBankCreateRequest(BaseModel):
    """Request schema for creating a piggy bank."""

    model_config = ConfigDict(strict=False, populate_by_name=True)

    name: Annotated[str, Field(min_length=1, max_length=255, description="Savings goal name")]
    account_id: Annotated[str, Field(description="ID of the linked asset account")]
    target_amount: Decimal | None = Field(
        default=None, ge=0, description="Target amount to save (optional)"
    )
    target_currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        description="Target currency; must match the funding account currency in v1",
    )
    current_amount: Decimal | None = Field(
        default=None, ge=0, description="Initial amount (default 0)"
    )
    start_date: date_type | None = Field(
        default=None, description="When to start saving (optional)"
    )
    target_date: date_type | None = Field(
        default=None, description="Target date to reach the goal (optional)"
    )
    notes: str | None = Field(
        default=None, max_length=2000, description="Additional notes"
    )
    object_group_title: str | None = Field(
        default=None, max_length=255, description="Group name for organizing piggy banks"
    )


class PiggyBankUpdateRequest(BaseModel):
    """Request schema for updating a piggy bank."""

    model_config = ConfigDict(strict=False, populate_by_name=True)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    target_amount: Decimal | None = Field(default=None, ge=0)
    target_currency: str | None = Field(default=None, min_length=3, max_length=3)
    current_amount: Decimal | None = Field(default=None, ge=0)
    start_date: date_type | None = None
    target_date: date_type | None = None
    notes: str | None = None
    active: bool | None = None
    object_group_title: str | None = None


class PiggyBankMoneyRequest(BaseModel):
    """Request schema for adding/removing money from a piggy bank."""

    model_config = ConfigDict(strict=False)

    amount: Annotated[Decimal, Field(gt=0, description="Amount to add/remove (positive)")]


# =============================================================================
# Response Schemas
# =============================================================================


class PiggyBankResponse(BaseModel):
    """Response schema for a single piggy bank."""

    model_config = ConfigDict(strict=True, populate_by_name=True)

    id: str
    name: str
    account_id: str
    account_name: str
    currency_code: str
    target_currency: str | None = None
    current_amount: float
    target_amount: float | None = None
    percentage: float | None = Field(default=None, description="Progress 0-100%")
    left_to_save: float | None = None
    save_per_month: float | None = None
    start_date: date_type | None = None
    target_date: date_type | None = None
    notes: str | None = None
    active: bool = True
    order: int = 0
    object_group_id: str | None = None
    object_group_title: str | None = None


class PiggyBankListResponse(BaseModel):
    """Response schema for piggy bank list."""

    model_config = ConfigDict(strict=True)

    piggy_banks: list[PiggyBankResponse]
    total: int


class PiggyBankCreateResponse(BaseModel):
    """Response schema for piggy bank creation."""

    model_config = ConfigDict(strict=True)

    success: bool
    piggy_bank: PiggyBankResponse | None = None
    message: str


class PiggyBankDeleteResponse(BaseModel):
    """Response schema for piggy bank deletion."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str


class PiggyBankEventResponse(BaseModel):
    """Response schema for a piggy bank event."""

    model_config = ConfigDict(strict=True)

    id: str
    amount: float
    currency: str
    event_date: Annotated[date_type, Field(alias="date")]
    piggy_bank_id: str
    piggy_bank_name: str
    transaction_journal_id: str | None = None


class PiggyBankEventsResponse(BaseModel):
    """Response schema for piggy bank events list."""

    model_config = ConfigDict(strict=True)

    events: list[PiggyBankEventResponse]
    total: int
