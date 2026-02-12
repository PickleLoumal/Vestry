"""
Account management schemas.

Request/Response models for ledger account operations.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AccountUpdateRequest(BaseModel):
    """Request schema for updating an account."""

    model_config = ConfigDict(strict=True)

    name: str | None = Field(None, description="New account name")
    currency_code: str | None = Field(
        None, description="Currency code (e.g., HKD, USD)"
    )
    account_role: str | None = Field(
        None,
        description="Account role (for example: asset, savings, wallet, card)",
    )
    include_net_worth: bool | None = Field(
        None, description="Whether to include this account in net worth calculation"
    )
    notes: str | None = Field(None, description="Account notes")


class AccountCreateRequest(BaseModel):
    """Request schema for creating an account."""

    model_config = ConfigDict(strict=False)

    ledger_id: str = Field(..., description="Ledger ID")
    name: str = Field(..., min_length=1, max_length=255)
    account_type: str = Field(default="asset", description="Account type")
    currency_code: str = Field(default="HKD", min_length=3, max_length=3)
    opening_balance: float = Field(default=0.0)
    include_net_worth: bool = Field(default=True)
    notes: str | None = Field(default=None)
    display_order: int = Field(default=0, ge=0)


class AccountResponse(BaseModel):
    """Response schema for account data."""

    model_config = ConfigDict(strict=True)

    id: str = Field(..., description="Ledger account ID")
    name: str = Field(..., description="Account name")
    type: str = Field(
        ..., description="Account type (asset, liability, income, expense, etc.)"
    )
    currency_code: str = Field(..., description="Currency code")
    current_balance: float = Field(..., description="Current balance")
    account_role: str | None = Field(None, description="Account role")
    include_net_worth: bool = Field(..., description="Include in net worth")
    notes: str | None = Field(None, description="Account notes")


class AccountUpdateResponse(BaseModel):
    """Response schema for account update operation."""

    model_config = ConfigDict(strict=True)

    success: bool = Field(..., description="Whether the update was successful")
    account: AccountResponse | None = Field(None, description="Updated account data")
    message: str = Field(..., description="Status message")


class AccountCreateResponse(BaseModel):
    """Response schema for account creation."""

    model_config = ConfigDict(strict=True)

    success: bool = Field(..., description="Whether the create was successful")
    account: AccountResponse | None = Field(None, description="Created account data")
    message: str = Field(..., description="Status message")


class AccountDeleteResponse(BaseModel):
    """Response schema for account deletion."""

    model_config = ConfigDict(strict=True)

    success: bool = Field(..., description="Whether delete succeeded")
    message: str = Field(..., description="Status message")
