"""Typed contracts for versioned recurring subscription schedules."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.application.services.subscription_schedule_contract import (
    SubscriptionScheduleInput,
)
from vestry.ledger.currencies import normalize_currency_code
from vestry.ledger.subscription_recurrence import ScheduleFrequency
from vestry.temporal_types import BusinessDate, Timestamp


class SubscriptionScheduleRevisionResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    revision_id: str
    frequency: ScheduleFrequency
    effective_from: BusinessDate
    effective_until: BusinessDate | None
    timezone: str
    subscription_date: BusinessDate


class SubscriptionMetadataPatch(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    name: str = Field(default=None, min_length=1, max_length=255)
    source_url: str | None = Field(default=None, max_length=2000)
    amount: Decimal | None = Field(default=None, gt=0, strict=False)
    currency: str = Field(default=None, min_length=3, max_length=3)
    category_id: str | None = None
    account_id: str = None
    tags: list[str] = None
    auto_post: bool = None

    @field_validator("name", "account_id")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("value cannot be blank")
        return normalized

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return normalize_currency_code(value)

    @field_validator("amount")
    @classmethod
    def reject_null_amount(cls, value: Decimal | None) -> Decimal:
        if value is None:
            raise ValueError("amount cannot be null")
        return value

    @field_validator("source_url")
    @classmethod
    def normalize_source_url(cls, value: str | None) -> str | None:
        normalized = value.strip() if value is not None else None
        return normalized or None

    @field_validator("category_id")
    @classmethod
    def normalize_optional_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("category_id cannot be blank; use null to clear it")
        return normalized


class SubscriptionCreateFields(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    source_url: str | None = Field(default=None, max_length=2000)
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    schedule: SubscriptionScheduleInput
    category_id: str | None = None
    account_id: str
    tags: list[str] = Field(default_factory=list)
    auto_post: bool = False

    @field_validator("name", "account_id")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("value cannot be blank")
        return normalized

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return normalize_currency_code(value)

    @field_validator("source_url")
    @classmethod
    def normalize_source_url(cls, value: str | None) -> str | None:
        normalized = value.strip() if value is not None else None
        return normalized or None


class SubscriptionCreateRequest(SubscriptionCreateFields):
    as_of: date


class SubscriptionUpdateFields(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    patch: SubscriptionMetadataPatch | None = None
    schedule_change: SubscriptionScheduleInput | None = None
    active: bool | None = Field(default=None, strict=True)

    @model_validator(mode="after")
    def require_change(self):
        patch = self.patch.model_dump(exclude_unset=True) if self.patch else {}
        if not patch and self.schedule_change is None and self.active is None:
            raise ValueError("patch, schedule_change, or active is required")
        return self


class SubscriptionUpdateRequest(SubscriptionUpdateFields):
    expected_version: int = Field(ge=1)
    as_of: date


class SubscriptionOccurrenceBindingResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    occurrence_key: str
    transaction_id: str


class SubscriptionPauseIntervalResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    paused_from: BusinessDate
    resumed_on: BusinessDate | None


class SubscriptionResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    id: str
    name: str
    source_url: str | None = None
    icon_source: str | None = None
    icon_key: str | None = None
    icon_url: str | None = None
    amount: float
    currency: str
    schedule: SubscriptionScheduleRevisionResponse
    schedule_revisions: list[SubscriptionScheduleRevisionResponse]
    next_due_date: BusinessDate | None
    next_due_occurrence_key: str | None
    outstanding_occurrence_keys: list[str]
    posted_occurrence_keys: list[str]
    occurrence_bindings: list[SubscriptionOccurrenceBindingResponse]
    pause_intervals: list[SubscriptionPauseIntervalResponse]
    as_of: BusinessDate
    version: int
    created_at: Timestamp
    updated_at: Timestamp
    category_id: str | None = None
    account_id: str
    tags: list[str]
    auto_post: bool
    active: bool


class SubscriptionListResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[SubscriptionResponse]
    total: int
    as_of: BusinessDate


class SubscriptionOccurrenceResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    subscription_id: str
    subscription_name: str
    occurrence_key: str
    schedule_revision_id: str
    due_date: BusinessDate
    amount: float
    currency: str
    account_id: str
    category_id: str | None
    tags: list[str]


class SubscriptionOccurrenceListResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[SubscriptionOccurrenceResponse]
    start_date: BusinessDate
    end_date: BusinessDate
    as_of: BusinessDate


class SubscriptionAppStoreLookupResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    app_id: str
    name: str
    artwork_url: str | None = None
    bundle_id: str | None = None
    source_url: str


class SubscriptionDeleteResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    success: bool
    message: str
