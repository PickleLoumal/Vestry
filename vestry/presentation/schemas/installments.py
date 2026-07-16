"""
Schemas for installment plan management (IPP / statement installments).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.application.services.installment_policy import (
    derive_fee_inputs,
    scheduled_due_date,
    validate_installment_contract,
    validate_installment_tenor,
)
from vestry.ledger.currencies import currency_quantum, normalize_currency_code

InstallmentStatus = Literal["active", "completed", "cancelled"]
InstallmentFrequency = Literal["weekly", "monthly", "yearly"]


class InstallmentStatementConversionContextRequest(BaseModel):
    """Optional metadata describing a statement-level conversion."""

    model_config = ConfigDict(strict=False)

    statement_amount: float | None = Field(default=None, gt=0)
    statement_period_start: date | None = None
    statement_period_end: date | None = None
    statement_note: str | None = None

    @model_validator(mode="after")
    def validate_context(self) -> InstallmentStatementConversionContextRequest:
        if (
            self.statement_amount is None
            and self.statement_period_start is None
            and self.statement_period_end is None
            and not (self.statement_note or "").strip()
        ):
            raise ValueError(
                "conversion_context must include at least one statement hint"
            )
        if (
            self.statement_period_start is not None
            and self.statement_period_end is not None
            and self.statement_period_end < self.statement_period_start
        ):
            raise ValueError(
                "statement_period_end must be on or after statement_period_start"
            )
        return self


class InstallmentCreateRequest(BaseModel):
    """Request payload for creating an installment plan."""

    model_config = ConfigDict(strict=False)

    name: str = Field(..., min_length=1, max_length=255)
    total_amount: float = Field(
        ..., gt=0, description="Total repayment amount (principal + fees)"
    )
    original_amount: float | None = Field(
        default=None, gt=0, description="Original consumption amount before fees"
    )
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    frequency: InstallmentFrequency = Field(default="monthly")
    installments_total: int = Field(..., gt=0, le=600)
    installments_paid: int = Field(default=0, ge=0)
    installment_amount: float = Field(
        ..., gt=0, description="Amount charged per period (principal + fee)"
    )
    fee_total: float | None = Field(
        default=None, ge=0, description="Total handling fee across all periods"
    )
    fee_per_period: float | None = Field(
        default=None, ge=0, description="Handling fee per period"
    )
    start_date: date
    next_due_date: date | None = None
    account_id: str
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_transaction_id: str | None = Field(
        default=None, description="Original transaction that triggered conversion"
    )
    auto_post: bool = Field(default=False, description="Auto-post expense on due date")
    exclude_from_budget: bool = Field(default=False)
    exclude_from_ei: bool = Field(default=False)
    notes: str | None = None
    onboarding_idempotency_key: str | None = Field(default=None, max_length=255)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return normalize_currency_code(value)

    @model_validator(mode="after")
    def validate_policy(self) -> InstallmentCreateRequest:
        validate_installment_tenor(self.installments_total)
        if self.installments_paid >= self.installments_total:
            raise ValueError("installments_paid must be less than installments_total")
        expected_next_due_date = scheduled_due_date(
            anchor_date=self.start_date,
            frequency=self.frequency,
            payment_number=self.installments_paid + 1,
        )
        if (
            self.next_due_date is not None
            and self.next_due_date != expected_next_due_date
        ):
            raise ValueError(
                "next_due_date must match the immutable installment schedule"
            )
        self.next_due_date = expected_next_due_date
        fee_total, fee_per_period = derive_fee_inputs(
            installments_total=self.installments_total,
            fee_total=(
                Decimal(str(self.fee_total)) if self.fee_total is not None else None
            ),
            fee_per_period=(
                Decimal(str(self.fee_per_period))
                if self.fee_per_period is not None
                else None
            ),
            currency=self.currency,
        )
        validate_installment_contract(
            installments_total=self.installments_total,
            total_amount=self.total_amount,
            original_amount=self.original_amount,
            installment_amount=self.installment_amount,
            fee_total=fee_total,
            fee_per_period=fee_per_period,
            currency=self.currency,
        )
        return self


class InstallmentUpdateRequest(BaseModel):
    """Mutable operating metadata for an immutable installment contract."""

    model_config = ConfigDict(strict=False, extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    auto_post: bool | None = None
    notes: str | None = None


class InstallmentPayRequest(BaseModel):
    """Request payload for paying an installment."""

    model_config = ConfigDict(strict=False, extra="forbid")

    payment_date: date | None = None


class InstallmentResponse(BaseModel):
    """Installment response payload."""

    model_config = ConfigDict(strict=True)

    id: str
    name: str
    total_amount: float
    original_amount: float | None = None
    currency: str
    frequency: InstallmentFrequency = "monthly"
    installments_total: int
    installments_paid: int
    installment_amount: float
    fee_total: float = 0.0
    fee_per_period: float = 0.0
    start_date: str
    next_due_date: str | None = None
    account_id: str
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_transaction_id: str | None = None
    status: str = "active"
    auto_post: bool = False
    exclude_from_budget: bool = False
    exclude_from_ei: bool = False
    notes: str | None = None
    transaction_id: str | None = None
    payment_date: str | None = None


class InstallmentTimelineItem(BaseModel):
    """Single projected installment event for preview/confirmation."""

    model_config = ConfigDict(strict=True)

    sequence: int
    due_date: str
    amount: float
    currency: str
    recorded_at_settle: bool = False


class InstallmentSettleSummary(BaseModel):
    """Display-friendly summary for preview and confirmation."""

    model_config = ConfigDict(strict=True)

    name: str
    account_id: str
    category_id: str | None = None
    currency: str
    total_amount: float
    installments_total: int
    installment_amount: float
    fee_total: float = 0.0
    fee_per_period: float = 0.0
    frequency: InstallmentFrequency
    settle_date: str
    first_due_date: str
    first_payment_date: str | None = None
    record_first_payment: bool
    next_due_date: str | None = None
    conversion_context: dict[str, Any] | None = None
    auto_post: bool = False
    exclude_from_budget: bool = False
    exclude_from_ei: bool = False
    notes: str | None = None


class InstallmentSettleBaseRequest(BaseModel):
    """Shared fields for installment preview and settle."""

    model_config = ConfigDict(strict=False)

    name: str = Field(..., min_length=1, max_length=255)
    total_amount: float = Field(..., gt=0)
    original_amount: float | None = Field(default=None, gt=0)
    currency: str = Field(default="HKD", min_length=3, max_length=3)
    frequency: InstallmentFrequency = Field(default="monthly")
    installments_total: int = Field(..., gt=0, le=600)
    installment_amount: float = Field(..., gt=0)
    fee_total: float | None = Field(default=None, ge=0)
    fee_per_period: float | None = Field(default=None, ge=0)
    settle_date: date
    first_due_date: date
    first_payment_date: date | None = None
    account_id: str
    category_id: str | None = None
    source_transaction_id: str | None = None
    conversion_context: InstallmentStatementConversionContextRequest | None = None
    auto_post: bool = Field(default=False)
    exclude_from_budget: bool = Field(default=False)
    exclude_from_ei: bool = Field(default=False)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_policy(self) -> InstallmentSettleBaseRequest:
        validate_installment_tenor(self.installments_total)
        fee_total, fee_per_period = derive_fee_inputs(
            installments_total=self.installments_total,
            fee_total=(
                Decimal(str(self.fee_total)) if self.fee_total is not None else None
            ),
            fee_per_period=(
                Decimal(str(self.fee_per_period))
                if self.fee_per_period is not None
                else None
            ),
            currency=self.currency,
        )
        validate_installment_contract(
            installments_total=self.installments_total,
            total_amount=self.total_amount,
            original_amount=self.original_amount,
            installment_amount=self.installment_amount,
            fee_total=fee_total,
            fee_per_period=fee_per_period,
            currency=self.currency,
        )
        if self.conversion_context is not None:
            if self.conversion_context.statement_amount is None:
                raise ValueError(
                    "statement_amount is required for statement conversion"
                )
            expected_principal = (
                Decimal(str(self.original_amount))
                if self.original_amount is not None
                else Decimal(str(self.total_amount)) - fee_total
            )
            if abs(
                Decimal(str(self.conversion_context.statement_amount))
                - expected_principal
            ) > currency_quantum(self.currency):
                raise ValueError(
                    "statement_amount must equal the installment principal"
                )
        elif not (self.source_transaction_id or "").strip():
            raise ValueError("source_transaction_id or conversion_context is required")
        return self


class InstallmentSettlePreviewRequest(InstallmentSettleBaseRequest):
    """Request payload for previewing an installment setup."""


class InstallmentSettleRequest(InstallmentSettleBaseRequest):
    """Request payload for confirming an installment setup."""


class InstallmentConfirmationSnapshotResponse(BaseModel):
    """Persisted immutable confirmation snapshot."""

    model_config = ConfigDict(strict=True)

    id: str
    installment_id: str
    snapshot: dict[str, Any]
    created_at: str | None = None


class InstallmentSettlePreviewResponse(BaseModel):
    """Preview payload returned before final installment creation."""

    model_config = ConfigDict(strict=True)

    summary: InstallmentSettleSummary
    timeline: list[InstallmentTimelineItem]
    record_first_payment: bool
    installments_paid_after_settle: int
    next_due_date: str | None = None


class InstallmentSettleResponse(BaseModel):
    """Result of the confirmed installment settle flow."""

    model_config = ConfigDict(strict=True)

    installment: InstallmentResponse
    record_first_payment: bool
    adjustment_transaction_id: str | None = None
    first_payment_transaction_id: str | None = None
    confirmation: InstallmentConfirmationSnapshotResponse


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
