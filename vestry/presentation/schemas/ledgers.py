"""
Schemas for multi-ledger management.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class LedgerCreateRequest(BaseModel):
    """Request payload for ledger creation."""

    model_config = ConfigDict(strict=False)

    name: str = Field(..., min_length=1, max_length=255)
    base_currency: str = Field(default="HKD", min_length=3, max_length=3)


class LedgerUpdateRequest(BaseModel):
    """Request payload for ledger updates."""

    model_config = ConfigDict(strict=False)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    base_currency: str | None = Field(default=None, min_length=3, max_length=3)


class LedgerResponse(BaseModel):
    """Ledger response model."""

    model_config = ConfigDict(strict=False)

    id: str
    name: str
    base_currency: str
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
