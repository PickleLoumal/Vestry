"""Typed contracts for versioned recurring subscription schedules."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.application.services.subscription_schedule_contract import (
    DayMode,
    FrequencyType,
    SubscriptionScheduleInput,
)
from vestry.ledger.currencies import normalize_currency_code


class SubscriptionScheduleRevisionResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    revision_id: str
    frequency: FrequencyType
    effective_from: str
    effective_until: str | None
    timezone: str
    weekday: int | None = None
    day_mode: DayMode | None = None
    day_of_month: int | None = None
    month_of_year: int | None = None
    quarter_phase_month: int | None = None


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


class SubscriptionCreateRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    source_url: str | None = Field(default=None, max_length=2000)
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    as_of: date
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


class SubscriptionUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    expected_version: int = Field(ge=1)
    as_of: date
    patch: SubscriptionMetadataPatch | None = None
    schedule_change: SubscriptionScheduleInput | None = None

    @model_validator(mode="after")
    def require_change(self):
        patch = self.patch.model_dump(exclude_unset=True) if self.patch else {}
        if not patch and self.schedule_change is None:
            raise ValueError("patch or schedule_change is required")
        return self


class SubscriptionPauseRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    expected_version: int = Field(ge=1)
    effective_on: date


class SubscriptionOccurrenceBindingResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    occurrence_key: str
    transaction_id: str


class SubscriptionPauseIntervalResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    paused_from: str
    resumed_on: str | None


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
    next_due_date: str | None
    next_due_occurrence_key: str | None
    outstanding_occurrence_keys: list[str]
    posted_occurrence_keys: list[str]
    occurrence_bindings: list[SubscriptionOccurrenceBindingResponse]
    pause_intervals: list[SubscriptionPauseIntervalResponse]
    as_of: str
    version: int
    created_at: str
    updated_at: str
    category_id: str | None = None
    account_id: str
    tags: list[str]
    auto_post: bool
    active: bool


class SubscriptionListResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[SubscriptionResponse]
    total: int
    as_of: str


class SubscriptionOccurrenceResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    subscription_id: str
    subscription_name: str
    occurrence_key: str
    schedule_revision_id: str
    due_date: str
    status: Literal["posted", "overdue", "due", "upcoming"]
    transaction_id: str | None
    amount: float
    currency: str
    account_id: str
    category_id: str | None
    tags: list[str]


class SubscriptionOccurrenceListResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    items: list[SubscriptionOccurrenceResponse]
    start_date: str
    end_date: str
    as_of: str


class SubscriptionAppStoreLookupResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    app_id: str
    name: str
    artwork_url: str | None = None
    bundle_id: str | None = None
    source_url: str


class SubscriptionAutoPostRunRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    as_of: date


class SubscriptionAutoPostItem(BaseModel):
    model_config = ConfigDict(strict=True)

    subscription_id: str
    transaction_id: str
    occurrence_key: str
    name: str
    amount: float
    currency: str
    posted_date: str
    next_due_date: str | None


class SubscriptionAutoPostFailure(BaseModel):
    model_config = ConfigDict(strict=True)

    subscription_id: str
    occurrence_key: str | None = None
    name: str
    code: Literal["contract_invalid", "account_unavailable", "posting_failed"]
    message: str


class SubscriptionAutoPostResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    as_of: str
    status: Literal["available", "partial", "unavailable"] = "available"
    posted_count: int
    posted: list[SubscriptionAutoPostItem]
    failure_count: int = 0
    failures: list[SubscriptionAutoPostFailure] = Field(default_factory=list)


class SubscriptionDeleteResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    success: bool
    message: str
