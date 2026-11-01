"""Verified online credentials, held in memory separately from offline login.

Only auth endpoints may bind tokens after Supabase identity verification. The
renderer SDK owns refresh; consumers read the latest token at request time.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import jwt

from vestry.ledger.tenancy import get_ledger_owner_user_id


@dataclass(frozen=True)
class OnlineSession:
    user_id: str
    token: str = field(repr=False)
    expires_at: float
    username: str | None = None


_session: OnlineSession | None = None


def bind_online_session(
    user_id: str, token: str, *, username: str | None = None
) -> None:
    global _session
    # Identity/signature verification belongs to the calling auth endpoint.
    claims = jwt.decode(token, options={"verify_signature": False})
    if claims.get("sub") != user_id or not isinstance(claims.get("exp"), (int, float)):
        raise ValueError("Invalid verified online session")
    _session = OnlineSession(user_id, token, float(claims["exp"]), username)


def clear_online_session() -> None:
    global _session
    _session = None


def online_token(user_id: str | None = None) -> str | None:
    owner = user_id or get_ledger_owner_user_id()
    session = _session
    if session and owner == session.user_id and session.expires_at > time.time():
        return session.token
    return None


def online_username(user_id: str | None = None) -> str | None:
    """Display label from the signed-in product profile, never an auth decision."""
    session = _session
    return session.username if session and online_token(user_id) else None
