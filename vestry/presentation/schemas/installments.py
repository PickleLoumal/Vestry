"""Canonical schemas for installment lifecycle management."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.application.services.installment_policy import (
    InstallmentAmountBasis,
    InstallmentFeeBasis,
    validate_installment_tenor,
)
from vestry.financial_types import ExactDecimal
from vestry.ledger.currencies import normalize_currency_code
from vestry.temporal_types import BusinessDate

InstallmentStatus = Literal["active", "completed", "cancelled", "needs_repair"]
InstallmentFrequency = Literal["weekly", "monthly", "yearly"]
InstallmentProgressBasis = Literal["posted_transactions", "historical_reported"]

InstallmentMoney = Annotated[
    ExactDecimal,
    Field(json_schema_extra={"unit": "currency", "currency_field": "currency"}),
]
InstallmentPaymentRate = Annotated[
    InstallmentMoney,
    Field(
        json_schema_extra={
            "per_unit_field": "frequency",
            "per_unit_values": {"weekly": "week", "monthly": "month", "yearly": "year"},
        }
    ),
]


class InstallmentDeleteTransaction(BaseModel):
    id: str
    journal_entry_id: str
    description: str
    date: date
    amount: str
    currency: str
    kind: Literal["adjustment", "payment", "fee"]
    modified: bool


class InstallmentDeletePreviewResponse(BaseModel):
    snapshot: str
    transactions: list[InstallmentDeleteTransaction]


class InstallmentDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    delete_generated_transactions: bool = False


class InstallmentDeleteResponse(BaseModel):
    success: bool
    deleted_transaction_count: int


class InstallmentTermsRequest(BaseModel):
    """User intent; derived accounting fields are deliberately absent."""

    model_config = ConfigDict(strict=False, extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    amount_basis: InstallmentAmountBasis
    amount: Decimal = Field(gt=0)
    fee_basis: InstallmentFeeBasis = InstallmentFeeBasis.NONE
    fee_amount: Decimal | None = Field(default=None, ge=0)
    regular_payment_amount: Decimal | None = Field(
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
    terms: InstallmentTermsRequest | None = None
    expected_revision: int | None = Field(default=None, ge=0)
    expected_installments_paid: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_amendment(self) -> InstallmentUpdateRequest:
        if self.terms is not None:
            if (
                self.expected_revision is None
                or self.expected_installments_paid is None
            ):
                raise ValueError("Previewed revision and billed progress are required")
            if {"name", "notes", "auto_post"} & self.model_fields_set:
                raise ValueError(
                    "Use the terms object alone for a full contract amendment"
                )
        elif not ({"name", "notes", "auto_post"} & self.model_fields_set):
            raise ValueError("No fields to update")
        return self


class InstallmentPayRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    expected_payment_number: int = Field(gt=0)
    idempotency_key: str = Field(min_length=8, max_length=255)
    payment_date: date | None = None


class InstallmentScheduleItem(BaseModel):
    model_config = ConfigDict(strict=True)

    sequence: int
    due_date: BusinessDate
    total: InstallmentMoney
    principal: InstallmentMoney
    fee: InstallmentMoney
    currency: str
    progress: Literal["scheduled", "record_on_create", "historical_reported"]


class InstallmentResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    name: str
    amount_basis: str
    amount: InstallmentMoney
    fee_basis: str
    fee_amount: InstallmentMoney | None = None
    currency: str
    frequency: InstallmentFrequency
    installments_total: int
    installments_paid: int
    repayment_total: InstallmentMoney
    principal_total: InstallmentMoney | None
    fee_total: InstallmentMoney
    fee_per_period: InstallmentMoney
    regular_payment_amount: InstallmentPaymentRate
    final_payment_amount: InstallmentMoney | None
    paid_amount: InstallmentMoney
    remaining_amount: InstallmentMoney
    installments_remaining: int | None = None
    remaining_principal: InstallmentMoney | None = None
    remaining_fee: InstallmentMoney | None = None
    start_date: BusinessDate
    next_due_date: BusinessDate | None = None
    account_id: str
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_transaction_id: str | None = None
    progress_basis: InstallmentProgressBasis
    contract_version: int
    edit_revision: int = 0
    schedule: list[InstallmentScheduleItem] = Field(default_factory=list)
    status: InstallmentStatus
    repair_reason: str | None = None
    auto_post: bool
    exclude_from_budget: bool
    exclude_from_ei: bool
    notes: str | None = None
    adjustment_transaction_id: str | None = None
    first_payment_transaction_id: str | None = None
    transaction_id: str | None = None
    payment_date: BusinessDate | None = None
    payment_amount: InstallmentMoney | None = None


class InstallmentPreviewSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    name: str
    currency: str
    amount_basis: str
    amount: ExactDecimal
    fee_basis: str
    fee_amount: ExactDecimal | None = None
    repayment_total: ExactDecimal
    principal_total: ExactDecimal
    fee_total: ExactDecimal
    fee_per_period: ExactDecimal
    regular_payment_amount: ExactDecimal
    final_payment_amount: ExactDecimal
    installments_total: int
    installments_paid: int
    frequency: InstallmentFrequency
    start_date: BusinessDate
    next_due_date: BusinessDate | None = None
    first_payment_date: BusinessDate | None = None
    account_id: str
    category_id: str | None = None
    source_transaction_id: str | None = None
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
