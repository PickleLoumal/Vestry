"""
Schemas for installment plan management.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class InstallmentCreateRequest(BaseModel):
    """Request payload for creating an installment plan."""

    model_config = ConfigDict(strict=False)

    ledger_id: str = Field(..., description="Target ledger ID")
    name: str = Field(..., min_length=1, max_length=255)
    total_amount: float = Field(..., gt=0)
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    installments_total: int = Field(..., gt=0, le=600)
    installment_amount: float = Field(..., gt=0)
    start_date: date
    next_due_date: date | None = None
    account_id: str
    category_id: str | None = None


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
    currency: str
    installments_total: int
    installments_paid: int
    installment_amount: float
    start_date: str
    next_due_date: str | None = None
    account_id: str
    category_id: str | None = None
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


class InstallmentDeleteResponse(BaseModel):
    """Deletion response for installments."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str
