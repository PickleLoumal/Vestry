"""Pydantic schemas for the public landing-page access-capture endpoints."""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

# Pragmatic address check (no external email-validator dependency): exactly one
# ``@``, a non-empty local part, and a dotted domain. Good enough to reject
# obvious junk while keeping the public form forgiving.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccessRequestCreate(BaseModel):
    """Body for ``POST /landing/access-requests`` (public, no auth)."""

    email: str = Field(..., max_length=320)
    source: str = Field(default="landing", max_length=64)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        candidate = value.strip()
        if not candidate or not _EMAIL_RE.match(candidate):
            raise ValueError("A valid email address is required.")
        return candidate

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        candidate = (value or "").strip().lower()
        return candidate or "landing"


class AccessRequestResponse(BaseModel):
    """Response for a submitted access request.

    ``already_registered`` lets the client show a "you're already on the list"
    style confirmation without leaking whether brand-new rows were created.
    """

    status: str = "ok"
    already_registered: bool = False


class AccessRequestItem(BaseModel):
    id: str
    email: str
    source: str
    user_agent: str | None = None
    referrer: str | None = None
    created_at: datetime


class AccessRequestListResponse(BaseModel):
    items: list[AccessRequestItem]
    total: int
