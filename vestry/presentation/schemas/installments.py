"""Canonical schemas for installment lifecycle management."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.application.services.installment_policy import (
    InstallmentAmountBasis,
    InstallmentFeeBasis,
    validate_installment_tenor,
)
from vestry.application.services.installments import InstallmentOrigin
from vestry.ledger.currencies import normalize_currency_code

InstallmentStatus = Literal["active", "completed", "cancelled", "needs_repair"]
InstallmentFrequency = Literal["weekly", "monthly", "yearly"]
InstallmentProgressBasis = Literal["posted_transactions", "historical_reported"]


class InstallmentStatementConversionContextRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    statement_amount: float = Field(gt=0)
    statement_period_start: date | None = None
    statement_period_end: date | None = None
    statement_note: str | None = None

    @model_validator(mode="after")
    def validate_period(self) -> InstallmentStatementConversionContextRequest:
        if (
            self.statement_period_start is not None
            and self.statement_period_end is not None
            and self.statement_period_end < self.statement_period_start
        ):
            raise ValueError(
                "statement_period_end must be on or after statement_period_start"
            )
        return self


class InstallmentTermsRequest(BaseModel):
    """User intent; derived accounting fields are deliberately absent."""

    model_config = ConfigDict(strict=False, extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    amount_basis: InstallmentAmountBasis
    amount: float = Field(gt=0)
    fee_basis: InstallmentFeeBasis = InstallmentFeeBasis.NONE
    fee_amount: float | None = Field(default=None, ge=0)
    regular_payment_amount: float | None = Field(
        default=None,
        gt=0,
        description="Optional assertion, never an independent accounting input",
    )
    currency: str = Field(min_length=3, max_length=3)
    frequency: InstallmentFrequency
    installments_total: int
    installments_paid: int = Field(default=0, ge=0)
    start_date: date
    next_due_date: date | None = None
    first_payment_date: date | None = None
    account_id: str
    category_id: str | None = None
    source_transaction_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    origin: InstallmentOrigin = InstallmentOrigin.MANUAL
    conversion_context: InstallmentStatementConversionContextRequest | None = None
    auto_post: bool = False
    exclude_from_budget: bool = False
    exclude_from_ei: bool = False
    notes: str | None = None

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return normalize_currency_code(value)

    @model_validator(mode="after")
    def validate_shape(self) -> InstallmentTermsRequest:
        validate_installment_tenor(self.installments_total)
        if self.installments_paid >= self.installments_total:
            raise ValueError("installments_paid must be less than installments_total")
        if self.fee_basis is InstallmentFeeBasis.NONE:
            if self.fee_amount not in {None, 0}:
                raise ValueError("fee_amount must be omitted when fee_basis is none")
        elif self.fee_amount is None:
            raise ValueError("fee_amount is required when the installment has a fee")
        if self.first_payment_date is not None and self.installments_paid != 0:
            raise ValueError(
                "first_payment_date cannot be combined with pre-existing progress"
            )
        if self.origin is InstallmentOrigin.STATEMENT_CONVERSION:
            if self.conversion_context is None:
                raise ValueError(
                    "conversion_context is required for statement_conversion origin"
                )
        elif self.conversion_context is not None:
            raise ValueError(
                "conversion_context requires statement_conversion origin"
            )
        return self


class InstallmentPreviewRequest(InstallmentTermsRequest):
    """Preview the authoritative contract and schedule without writing."""


class InstallmentCreateRequest(InstallmentTermsRequest):
    """Create exactly the contract returned by preview."""

    idempotency_key: str = Field(min_length=8, max_length=255)


class InstallmentUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    auto_post: bool | None = None
    notes: str | None = None


class InstallmentPayRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    expected_payment_number: int = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=255)
    payment_date: date | None = None


class InstallmentResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    name: str
    amount_basis: str
    amount: float
    fee_basis: str
    fee_amount: float | None = None
    currency: str
    frequency: InstallmentFrequency
    installments_total: int
    installments_paid: int
    repayment_total: float
    principal_total: float | None
    fee_total: float
    fee_per_period: float
    regular_payment_amount: float
    final_payment_amount: float | None
    paid_amount: float
    remaining_amount: float
    start_date: str
    next_due_date: str | None = None
    account_id: str
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_transaction_id: str | None = None
    origin: str
    origin_metadata: dict[str, Any] = Field(default_factory=dict)
    progress_basis: InstallmentProgressBasis
    contract_version: int
    status: InstallmentStatus
    repair_reason: str | None = None
    auto_post: bool
    exclude_from_budget: bool
    exclude_from_ei: bool
    notes: str | None = None
    adjustment_transaction_id: str | None = None
    first_payment_transaction_id: str | None = None
    transaction_id: str | None = None
    payment_date: str | None = None
    payment_amount: float | None = None


class InstallmentScheduleItem(BaseModel):
    model_config = ConfigDict(strict=True)

    sequence: int
    due_date: str
    total: float
    principal: float
    fee: float
    currency: str
    progress: Literal["scheduled", "record_on_create", "historical_reported"]


class InstallmentPreviewSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    name: str
    currency: str
    amount_basis: str
    amount: float
    fee_basis: str
    fee_amount: float | None = None
    repayment_total: float
    principal_total: float
    fee_total: float
    fee_per_period: float
    regular_payment_amount: float
    final_payment_amount: float
    installments_total: int
    installments_paid: int
    frequency: InstallmentFrequency
    start_date: str
    next_due_date: str | None = None
    first_payment_date: str | None = None
    account_id: str
    category_id: str | None = None
    source_transaction_id: str | None = None
    origin: str
    conversion_context: dict[str, Any] | None = None
    auto_post: bool
    exclude_from_budget: bool
    exclude_from_ei: bool
    notes: str | None = None


class InstallmentPreviewResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    summary: InstallmentPreviewSummary
    schedule: list[InstallmentScheduleItem]


class InstallmentListResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[InstallmentResponse]
    total: int


class InstallmentPayResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    success: bool
    idempotent_replay: bool = False
    installment: InstallmentResponse | None = None
    message: str


class InstallmentAutoPostItem(BaseModel):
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


class InstallmentAutoPostFailure(BaseModel):
    model_config = ConfigDict(strict=True)

    installment_id: str
    name: str
    code: Literal["contract_invalid", "posting_failed"]
    message: str


class InstallmentAutoPostResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    as_of: str
    status: Literal["available", "partial", "unavailable"] = "available"
    posted_count: int
    posted: list[InstallmentAutoPostItem]
    failure_count: int = 0
    failures: list[InstallmentAutoPostFailure] = Field(default_factory=list)
    batch_size: int = 100
    has_more: bool = False
