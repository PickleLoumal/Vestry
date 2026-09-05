"""One transient transaction-intake contract for desktop and mobile callers."""

from __future__ import annotations

from datetime import date as date_type
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.ledger.business_date import normalize_timezone_name
from vestry.ledger.currencies import normalize_currency_code
from vestry.runtime.image_input import (
    MAX_IMAGE_DATA_URL_CHARS,
    canonical_image_data_url,
)

TransactionKind = Literal["expense", "income", "transfer"]


class ParseAccount(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    currency: str
    card_last4: str | None = Field(default=None, pattern=r"^[0-9]{4}$")

    _currency = field_validator("currency")(normalize_currency_code)


class ParseCategory(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    full_path: str = Field(min_length=1, max_length=1000)
    type: Literal["expense", "income"]


class TransactionParseContext(BaseModel):
    """Caller-owned reference snapshots; never written to the cloud ledger."""

    model_config = ConfigDict(extra="forbid")

    accounts: list[ParseAccount] = Field(max_length=200)
    categories: list[ParseCategory] = Field(max_length=1000)
    timezone: str
    as_of: date_type
    default_currency: str | None = None

    _timezone = field_validator("timezone")(normalize_timezone_name)
    _currency = field_validator("default_currency")(
        lambda value: normalize_currency_code(value) if value is not None else None
    )

    @model_validator(mode="after")
    def unique_ids(self) -> TransactionParseContext:
        for name, items in (
            ("accounts", self.accounts),
            ("categories", self.categories),
        ):
            if len({item.id for item in items}) != len(items):
                raise ValueError(f"{name} must have unique IDs")
        return self


class TransactionParseRequest(BaseModel):
    """Images are inline data URLs; text may accompany them or stand alone."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(default=None, max_length=4000, strict=True)
    images: list[
        Annotated[str, Field(strict=True, max_length=MAX_IMAGE_DATA_URL_CHARS)]
    ] = Field(default_factory=list, max_length=4)
    context: TransactionParseContext | None = None

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @field_validator("images")
    @classmethod
    def validate_images(cls, values: list[str]) -> list[str]:
        if sum(len(value) for value in values) > MAX_IMAGE_DATA_URL_CHARS:
            raise ValueError("images exceed the combined 20 MiB upload limit")
        return [canonical_image_data_url(value) for value in values]

    @model_validator(mode="after")
    def require_input(self) -> TransactionParseRequest:
        if not self.text and not self.images:
            raise ValueError("provide text or at least one image")
        return self


class ExtractedTransaction(BaseModel):
    """Provider output, validated before any account/category resolution."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: TransactionKind
    amount: Decimal | None = Field(
        default=None, gt=0, max_digits=18, decimal_places=4, allow_inf_nan=False
    )
    currency: str | None = None
    description: str = Field(min_length=1, max_length=500)
    date: date_type | None = None
    status: Literal["completed", "pending", "failed", "unknown"]
    is_refund: bool = False
    source_account_id: str | None = None
    source_account_hint: str | None = None
    destination_account_id: str | None = None
    destination_account_hint: str | None = None
    category_id: str | None = None
    category_path: str | None = None
    category_name: str | None = None

    _currency = field_validator("currency")(
        lambda value: normalize_currency_code(value) if value is not None else None
    )


class TransactionExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transactions: list[ExtractedTransaction] = Field(max_length=20)


class TransactionParseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: TransactionKind
    amount: float = Field(
        deprecated=True,
        description="Legacy numeric projection; new clients use amount_decimal.",
    )
    amount_decimal: str
    currency: str | None
    description: str
    date: str
    source_account_id: str | None = None
    destination_account_id: str | None = None
    category_id: str | None = None
    category_name: str | None = None
    category_path: str | None = None
    confidence: float | None = Field(
        default=None,
        deprecated=True,
        description="Uncalibrated; use issues to present missing fields.",
    )
    issues: list[
        Literal[
            "source_account_unresolved",
            "destination_account_unresolved",
            "category_unresolved",
            "currency_missing",
            "date_assumed",
            "cross_currency",
            "payment_status_unknown",
        ]
    ] = Field(default_factory=list)


class TransactionParseError(ValueError):
    def __init__(self, code: str, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
