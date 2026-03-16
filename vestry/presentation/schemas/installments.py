"""
Schemas for installment plan management (IPP / statement installments).
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

InstallmentStatus = Literal["active", "completed", "cancelled"]


class InstallmentCreateRequest(BaseModel):
    """Request payload for creating an installment plan."""

    model_config = ConfigDict(strict=False)

    ledger_id: str = Field(..., description="Target ledger ID")
    name: str = Field(..., min_length=1, max_length=255)
    total_amount: float = Field(..., gt=0, description="Total repayment amount (principal + fees)")
    original_amount: float | None = Field(default=None, gt=0, description="Original consumption amount before fees")
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    installments_total: int = Field(..., gt=0, le=600)
    installment_amount: float = Field(..., gt=0, description="Amount charged per period (principal + fee)")
    fee_total: float | None = Field(default=None, ge=0, description="Total handling fee across all periods")
    fee_per_period: float | None = Field(default=None, ge=0, description="Handling fee per period")
    start_date: date
    next_due_date: date | None = None
    account_id: str
    category_id: str | None = None
    source_transaction_id: str | None = Field(default=None, description="Original transaction that triggered conversion")
    auto_post: bool = Field(default=False, description="Auto-post expense on due date")
    notes: str | None = None


class InstallmentUpdateRequest(BaseModel):
    """Request payload for updating an installment plan."""

    model_config = ConfigDict(strict=False)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    total_amount: float | None = Field(default=None, gt=0)
    original_amount: float | None = Field(default=None, gt=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    installments_total: int | None = Field(default=None, gt=0, le=600)
    installment_amount: float | None = Field(default=None, gt=0)
    fee_total: float | None = Field(default=None, ge=0)
    fee_per_period: float | None = Field(default=None, ge=0)
    next_due_date: date | None = None
    account_id: str | None = None
    category_id: str | None = None
    source_transaction_id: str | None = None
    status: InstallmentStatus | None = None
    auto_post: bool | None = None
    notes: str | None = None


class InstallmentPayRequest(BaseModel):
    """Request payload for paying an installment."""

    model_config = ConfigDict(strict=False)

    payment_date: date | None = None
    next_due_date: date | None = None


class InstallmentResponse(BaseModel):
    """Installment response payload."""

    model_config = ConfigDict(strict=True)

    id: str
    ledger_id: str
    name: str
    total_amount: float
    original_amount: float | None = None
    currency: str
    installments_total: int
    installments_paid: int
    installment_amount: float
    fee_total: float = 0.0
    fee_per_period: float = 0.0
    start_date: str
    next_due_date: str | None = None
    account_id: str
    category_id: str | None = None
    source_transaction_id: str | None = None
    status: str = "active"
    auto_post: bool = False
    notes: str | None = None
    transaction_id: str | None = None
    payment_date: str | None = None


class InstallmentListResponse(BaseModel):
    """List response for installments."""

    model_config = ConfigDict(strict=True)

    items: list[InstallmentResponse]
    total: int


class InstallmentPayResponse(BaseModel):
    """Response for installment payment operation."""

    model_config = ConfigDict(strict=True)

    success: bool
    installment: InstallmentResponse | None = None
    message: str


class InstallmentAutoPostItem(BaseModel):
    """Single posted installment event."""

    model_config = ConfigDict(strict=True)

    installment_id: str
    transaction_id: str
    name: str
    amount: float
    currency: str
    payment_number: int
    posted_date: str
    next_due_date: str | None = None
    status: str


class InstallmentAutoPostResponse(BaseModel):
    """Result of installment auto-post run."""

    model_config = ConfigDict(strict=True)

    as_of: str
    posted_count: int
    posted: list[InstallmentAutoPostItem]


class InstallmentDeleteResponse(BaseModel):
    """Deletion response for installments."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str
