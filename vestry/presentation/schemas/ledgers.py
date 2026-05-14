"""
Schemas for multi-ledger management.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vestry.ledger.currencies import normalize_currency_code


class LedgerCreateRequest(BaseModel):
    """Request payload for ledger creation."""

    model_config = ConfigDict(strict=False, extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    reporting_currency: str = Field(default="HKD", min_length=3, max_length=3)

    @field_validator("reporting_currency")
    @classmethod
    def validate_reporting_currency(cls, value: str) -> str:
        return normalize_currency_code(value)


class LedgerUpdateRequest(BaseModel):
    """Request payload for ledger updates."""

    model_config = ConfigDict(strict=False, extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    reporting_currency: str | None = Field(default=None, min_length=3, max_length=3)

    @field_validator("reporting_currency")
    @classmethod
    def validate_reporting_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_currency_code(value)


class LedgerResponse(BaseModel):
    """Ledger response model."""

    model_config = ConfigDict(strict=False)

    id: str
    name: str
    reporting_currency: str
    created_at: datetime | None = None


class LedgerListResponse(BaseModel):
    """List response for ledgers."""

    model_config = ConfigDict(strict=False)

    items: list[LedgerResponse]
    total: int


class LedgerDeleteResponse(BaseModel):
    """Deletion response for ledgers."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str
