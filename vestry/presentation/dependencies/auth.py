"""
Authentication dependencies.

Two principals are supported on admin routes:

- **Bearer token** (existing): CLI / curl / scripts pass
  ``Authorization: Bearer <VESTRY_API_TOKEN>``.
- **Session cookie** (new, PR4 frontend): the browser exchanges the
  bearer token at ``POST /admin/auth/login`` for a signed
  ``vestry_admin_session`` cookie. Subsequent admin requests carry the
  cookie automatically.

The unified ``verify_admin_principal`` dependency tries the cookie first
and falls back to the bearer token, so existing automation keeps
working unchanged. Writes additionally require ``require_csrf_header``
(``X-Vestry-Admin: 1``) — browsers cannot forge custom headers via
classic CSRF surfaces (forms / images / links), so combining
``SameSite=Strict`` cookies + a custom header is sufficient defense for
this single-tenant admin surface.
"""

from __future__ import annotations

import hmac
import os
import time
from uuid import UUID
from collections import deque
from dataclasses import dataclass
from threading import Lock
from typing import Literal

from fastapi import Cookie, Header, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from vestry.logging import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------

SESSION_COOKIE_NAME = "vestry_admin_session"
SESSION_TTL_SECONDS = 12 * 3600
SESSION_SALT = "vestry.admin.session.v1"
CSRF_HEADER_NAME = "x-vestry-admin"
CSRF_HEADER_VALUE = "1"
USER_SESSION_COOKIE_NAME = "vestry_session"
USER_SESSION_TTL_SECONDS = 7 * 24 * 3600
USER_SESSION_SALT = "vestry.user.session.v1"
USER_WRITE_HEADER_NAME = "x-vestry-user"
USER_WRITE_HEADER_VALUE = "1"


# ---------------------------------------------------------------------------
# Bearer (legacy)
# ---------------------------------------------------------------------------


def _extract_bearer_token(authorization: str) -> str:
    """Extract raw token from Authorization header."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Invalid authorization header format. Use 'Bearer <token>'",
        )
    return authorization[7:]


async def verify_bearer_token(
    authorization: str = Header(..., description="Bearer token for authentication"),
) -> str:
    """
    Verify the Bearer token from Authorization header.

    Args:
        authorization: Authorization header value.

    Returns:
        The validated token.

    Raises:
        HTTPException: If token is missing or invalid.
    """
    token = _extract_bearer_token(authorization)

    expected_token = os.getenv("VESTRY_API_TOKEN", "")

    # DEBUG: Log token status
    if expected_token:
        logger.debug(
            "auth_token_check",
            token_configured=True,
            token_length=len(expected_token),
            received_prefix=token[:3] if len(token) >= 3 else "",
        )
    else:
        logger.debug("auth_token_check", token_configured=False, mode="development")

    if not expected_token:
        # No token configured - allow any token (development mode)
        return token

    if token != expected_token:
        raise HTTPException(status_code=401, detail="Invalid token")

    return token


async def verify_strict_bearer_token(
    authorization: str = Header(..., description="Bearer token for admin endpoints"),
) -> str:
    """
    Strict token verification.

    Unlike verify_bearer_token, this dependency requires VESTRY_API_TOKEN
    to be configured and to match exactly. It is intended for destructive
    admin routes.
    """
    token = _extract_bearer_token(authorization)
    expected_token = os.getenv("VESTRY_API_TOKEN", "")
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Admin API unavailable: VESTRY_API_TOKEN is not configured.",
        )
    if not hmac.compare_digest(token, expected_token):
        raise HTTPException(status_code=401, detail="Invalid token")
    return token


# ---------------------------------------------------------------------------
# Cookie session
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AdminPrincipal:
    """Identifies an authenticated admin caller."""

    sub: str
    via: Literal["cookie", "bearer"]


@dataclass(frozen=True, slots=True)
class CurrentUser:
    id: UUID
    username: str
    display_name: str | None
    avatar_url: str | None
    is_admin: bool

    @property
    def actor(self) -> str:
        return str(self.id)


def _session_secret() -> str:
    """Resolve the HMAC secret used to sign session cookies.

    Prefers ``VESTRY_SESSION_SECRET`` for explicit rotation, otherwise
    falls back to ``VESTRY_API_TOKEN`` so deployments don't need a new
    env var to enable cookie auth. Returns ``""`` when neither is set;
    callers MUST treat empty as "cookie auth disabled".
    """
    return os.getenv("VESTRY_SESSION_SECRET") or os.getenv("VESTRY_API_TOKEN") or ""


def _serializer(*, salt: str = SESSION_SALT) -> URLSafeTimedSerializer | None:
    """Build a serializer keyed off the current secret.

    Re-derived per call (cheap) so a deployment-time env-var change is
    picked up without a process restart, and so tests can monkeypatch
    ``VESTRY_API_TOKEN`` between cases.
    """
    secret = _session_secret()
    if not secret:
        return None
    return URLSafeTimedSerializer(secret, salt=salt)


def issue_session_cookie(*, sub: str = "admin") -> str:
    """Sign and return the session cookie value for ``sub``.

    Raises ``RuntimeError`` if no secret is configured — callers should
    surface 503 to clients rather than emit an unsigned cookie.
    """
    serializer = _serializer(salt=SESSION_SALT)
    if serializer is None:
        raise RuntimeError("session secret not configured")
    return serializer.dumps({"sub": sub, "iat": int(time.time())})


def _verify_session_cookie(value: str | None) -> AdminPrincipal | None:
    if not value:
        return None
    serializer = _serializer(salt=SESSION_SALT)
    if serializer is None:
        return None
    try:
        payload = serializer.loads(value, max_age=SESSION_TTL_SECONDS)
    except SignatureExpired:
        logger.debug("admin_session_expired")
        return None
    except BadSignature:
        logger.debug("admin_session_bad_signature")
        return None
    if not isinstance(payload, dict):
        return None
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub:
        return None
    return AdminPrincipal(sub=sub, via="cookie")


def issue_user_session_cookie(*, user_id: UUID | str) -> str:
    serializer = _serializer(salt=USER_SESSION_SALT)
    if serializer is None:
        raise RuntimeError("session secret not configured")
    return serializer.dumps({"sub": str(user_id), "iat": int(time.time())})


def _verify_user_session_cookie(value: str | None) -> UUID | None:
    if not value:
        return None
    serializer = _serializer(salt=USER_SESSION_SALT)
    if serializer is None:
        return None
    try:
        payload = serializer.loads(value, max_age=USER_SESSION_TTL_SECONDS)
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(payload, dict):
        return None
    sub = payload.get("sub")
    try:
        return UUID(str(sub))
    except (TypeError, ValueError):
        return None


async def get_current_user(
    session_cookie: str | None = Cookie(default=None, alias=USER_SESSION_COOKIE_NAME),
) -> CurrentUser:
    user_id = _verify_user_session_cookie(session_cookie)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Missing or invalid user session")
    from vestry.application.services.users import UserService
    from vestry.presentation.dependencies.providers import get_memory_service

    memory = get_memory_service()
    if memory is None:
        raise HTTPException(status_code=503, detail="memory service unavailable")
    user = await UserService(memory).get_by_id(user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="User session is no longer active")
    from vestry.ledger.tenancy import set_ledger_owner_user_id

    set_ledger_owner_user_id(str(user.id))
    return CurrentUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        is_admin=user.is_admin,
    )


async def verify_admin_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> AdminPrincipal:
    """Cookie-first admin auth with bearer fallback.

    Used by every ``/admin/*`` route. Logs which path the principal
    arrived through so audit logs can distinguish UI actions from CLI
    automation.
    """
    cookie_principal = _verify_session_cookie(session_cookie)
    if cookie_principal is not None:
        return cookie_principal

    if authorization is None:
        # Match starlette's Header(...) behavior so existing 422-on-missing-header
        # tests continue to pass for bearer-only callers.
        raise HTTPException(
            status_code=401,
            detail="Missing admin credentials (cookie or bearer)",
        )
    token = await verify_strict_bearer_token(authorization=authorization)
    return AdminPrincipal(sub=token[:8] + "...", via="bearer")


async def require_csrf_header(
    x_vestry_admin: str | None = Header(default=None, alias="X-Vestry-Admin"),
) -> None:
    """Reject writes that don't carry the custom CSRF header.

    Browsers cannot send custom headers from classic cross-site
    surfaces (forms / images / links); combined with ``SameSite=Strict``
    cookies this is sufficient defense for the admin surface. CLI
    callers add ``-H 'X-Vestry-Admin: 1'`` once.
    """
    if x_vestry_admin != CSRF_HEADER_VALUE:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Missing or invalid {CSRF_HEADER_NAME} header. "
                "Set 'X-Vestry-Admin: 1' on admin write requests."
            ),
        )


# ---------------------------------------------------------------------------
# Login rate limit (in-memory; single-process is fine for admin)
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _RateLimitState:
    timestamps: deque[float]


_RATE_LIMIT_WINDOW_SECONDS = 60.0
_RATE_LIMIT_MAX_ATTEMPTS = 5
_rate_limit_table: dict[str, _RateLimitState] = {}
_rate_limit_lock = Lock()


def check_login_rate_limit(client_ip: str) -> None:
    """Allow up to ``_RATE_LIMIT_MAX_ATTEMPTS`` failed logins per IP per
    rolling minute. Successful logins also count, mirroring most login
    rate limiters — a happy user only logs in once per session anyway.
    """
    now = time.monotonic()
    cutoff = now - _RATE_LIMIT_WINDOW_SECONDS
    with _rate_limit_lock:
        state = _rate_limit_table.get(client_ip)
        if state is None:
            state = _RateLimitState(timestamps=deque())
            _rate_limit_table[client_ip] = state
        while state.timestamps and state.timestamps[0] < cutoff:
            state.timestamps.popleft()
        if len(state.timestamps) >= _RATE_LIMIT_MAX_ATTEMPTS:
            raise HTTPException(
                status_code=429,
                detail="Too many login attempts. Wait a minute and retry.",
            )
        state.timestamps.append(now)


def reset_login_rate_limit() -> None:
    """Test helper — clears the in-memory rate-limit table."""
    with _rate_limit_lock:
        _rate_limit_table.clear()
