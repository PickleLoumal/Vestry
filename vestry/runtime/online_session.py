"""Verified online credentials, separate from offline login.

Only auth endpoints may bind tokens after Supabase identity verification. The
renderer SDK owns refresh; consumers read the latest token at request time.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, asdict, field, replace
from pathlib import Path

import jwt

from vestry.ledger.tenancy import get_ledger_owner_user_id


class OnlineSessionRequired(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "Your online AI session is unavailable. "
            "Sign in again when connected to the internet."
        )


@dataclass(frozen=True)
class OnlineSession:
    user_id: str
    token: str = field(repr=False)
    expires_at: float
    username: str | None = None
    rejected: bool = False


_session: OnlineSession | None = None


def _reload_store():
    directory = os.environ.get("VESTRY_RELOAD_SESSION_DIR")
    key = os.environ.get("VESTRY_RELOAD_SESSION_KEY")
    if directory and key:
        from vestry.infrastructure.credentials import CredentialStore

        return CredentialStore(Path(directory), key)
    return None


def _current() -> OnlineSession | None:
    global _session
    if _session is None and (store := _reload_store()):
        if record := store.read("online-session"):
            _session = OnlineSession(**record)
    return _session


def _save(session: OnlineSession) -> None:
    global _session
    if store := _reload_store():
        store.write("online-session", asdict(session))
    _session = session


def bind_online_session(
    user_id: str, token: str, *, username: str | None = None
) -> None:
    # Identity/signature verification belongs to the calling auth endpoint.
    claims = jwt.decode(token, options={"verify_signature": False})
    if claims.get("sub") != user_id or not isinstance(claims.get("exp"), (int, float)):
        raise ValueError("Invalid verified online session")
    previous = _current()
    rejected = bool(previous and previous.token == token and previous.rejected)
    session = OnlineSession(user_id, token, float(claims["exp"]), username, rejected)
    if session != previous:
        _save(session)


def clear_online_session() -> None:
    global _session
    if store := _reload_store():
        store.delete("online-session")
    _session = None


def reject_online_token(token: str) -> None:
    """A late rejection of an old request must not invalidate a fresh login."""
    session = _current()
    if session and session.token == token:
        _save(replace(session, rejected=True))


def require_online_token() -> str:
    token = online_token()
    if token is None:
        raise OnlineSessionRequired()
    return token


def online_token(user_id: str | None = None) -> str | None:
    owner = user_id or get_ledger_owner_user_id()
    session = _current()
    if (
        session
        and not session.rejected
        and owner == session.user_id
        and session.expires_at > time.time()
    ):
        return session.token
    return None


def online_username(user_id: str | None = None) -> str | None:
    """Display label from the signed-in product profile, never an auth decision."""
    session = _current()
    return session.username if session and online_token(user_id) else None
