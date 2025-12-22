"""
Account management schemas.

Request/Response models for Firefly III account operations.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AccountUpdateRequest(BaseModel):
    """Request schema for updating an account."""

    model_config = ConfigDict(strict=True)

    name: str | None = Field(None, description="New account name")
    currency_code: str | None = Field(None, description="Currency code (e.g., HKD, USD)")
    account_role: str | None = Field(
        None,
        description="Account role (e.g., defaultAsset, savingAsset, cashWalletAsset, ccAsset)",
    )
    include_net_worth: bool | None = Field(
        None, description="Whether to include this account in net worth calculation"
    )
    notes: str | None = Field(None, description="Account notes")


class AccountResponse(BaseModel):
    """Response schema for account data."""

    model_config = ConfigDict(strict=True)

    id: str = Field(..., description="Firefly III account ID")
    name: str = Field(..., description="Account name")
    type: str = Field(..., description="Account type (asset, liabilities, etc.)")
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

