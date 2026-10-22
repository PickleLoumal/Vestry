"""Pydantic schemas for the public landing-page access-capture endpoints."""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

# Pragmatic address check (no external email-validator dependency): exactly one
# ``@``, a non-empty local part, and a dotted domain. Good enough to reject
# obvious junk while keeping the public form forgiving.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MAX_EMAIL_LENGTH = 320
_MAX_SOURCE_LENGTH = 64


def _contains_ascii_control(value: str) -> bool:
    """Reject control characters, including NUL which PostgreSQL text cannot store."""
    return any(ord(char) < 32 or ord(char) == 127 for char in value)


class AccessRequestCreate(BaseModel):
    """Body for ``POST /landing/access-requests`` (public, no auth)."""

    email: str = Field(..., max_length=_MAX_EMAIL_LENGTH)
    source: str = Field(default="landing", max_length=_MAX_SOURCE_LENGTH)

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        candidate = value.strip()
        if (
            not candidate
            or _contains_ascii_control(candidate)
            or not _EMAIL_RE.match(candidate)
        ):
            raise ValueError("A valid email address is required.")
        # Unicode lowercasing can expand an address beyond the storage limit
        # even when the original value passed Field's length constraint.
        if len(candidate.lower()) > _MAX_EMAIL_LENGTH:
            raise ValueError("Normalized email address is too long.")
        return candidate

    @field_validator("source")
    @classmethod
    def _normalize_source(cls, value: str) -> str:
        candidate = (value or "").strip().lower()
        if _contains_ascii_control(candidate):
            raise ValueError("Source must not contain control characters.")
        if len(candidate) > _MAX_SOURCE_LENGTH:
            raise ValueError("Normalized source is too long.")
        return candidate or "landing"


class AccessRequestResponse(BaseModel):
    """Response for a submitted access request.

    ``already_registered`` is retained for client compatibility but the public
    endpoint does not set it based on stored lead existence.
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
