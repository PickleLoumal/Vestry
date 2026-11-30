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
from collections import deque
from dataclasses import dataclass, replace
from functools import lru_cache
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

import sentry_sdk
from fastapi import Cookie, Header, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from vestry.application.services.profiles import (
    ProfileService,
    UserProfile,
)
from vestry.config import get_settings
from vestry.desktop.sentry import diagnostic_user
from vestry.infrastructure.auth.supabase import (
    SupabaseJwtError,
    SupabaseJwtVerifier,
    SupabaseSigningKeysUnavailable,
)
from vestry.ledger.business_date import DEFAULT_LEDGER_TIMEZONE
from vestry.logging import get_logger

logger = get_logger(__name__)

if TYPE_CHECKING:
    from vestry.automation.service import AutomationService


# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------

SESSION_COOKIE_NAME = "vestry_admin_session"
SESSION_TTL_SECONDS = 12 * 3600
SESSION_SALT = "vestry.admin.session.v1"
CSRF_HEADER_NAME = "x-vestry-admin"
CSRF_HEADER_VALUE = "1"
USER_SESSION_COOKIE_NAME = "vestry_session"
USER_SESSION_TTL_SECONDS = 30 * 24 * 3600
USER_SESSION_SALT = "vestry.user.session.v1"
TOOL_ATTRIBUTION_TTL_SECONDS = 12 * 3600
TOOL_ATTRIBUTION_SALT = "vestry.tool-playground.attribution.v1"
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
        )
    else:
        logger.debug("auth_token_check", token_configured=False, mode="development")

    if not expected_token:
        if get_settings().dev_bearer_fallback_enabled:
            # Explicit local-only escape hatch for old dev scripts.
            return token
        raise HTTPException(
            status_code=503,
            detail=(
                "Bearer auth unavailable: VESTRY_API_TOKEN is not configured. "
                "Set VESTRY_DEV_BEARER_FALLBACK_ENABLED=true only for local "
                "development."
            ),
        )

    if not hmac.compare_digest(token, expected_token):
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
    timezone: str = DEFAULT_LEDGER_TIMEZONE
    via: Literal["bearer", "session", "supabase"] = "session"
    starter_experts_initialized: bool = True

    @property
    def actor(self) -> str:
        return str(self.id)


@dataclass(frozen=True, slots=True)
class SupabaseIdentity:
    """Verified Supabase identity without provisioning Vestry product data."""

    id: UUID
    email: str | None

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


def issue_tool_attribution_token(
    *,
    actor: str,
    snapshot: dict[str, Any],
) -> str:
    """Sign an actor-bound AttributionRun snapshot for a later tool call."""

    serializer = _serializer(salt=TOOL_ATTRIBUTION_SALT)
    if serializer is None:
        raise RuntimeError("session secret not configured")
    return serializer.dumps(
        {
            "actor": actor,
            "snapshot": snapshot,
            "iat": int(time.time()),
        }
    )


def verify_tool_attribution_token(
    token: str,
    *,
    actor: str,
) -> dict[str, Any]:
    """Verify and decode an actor-bound playground AttributionRun snapshot."""

    serializer = _serializer(salt=TOOL_ATTRIBUTION_SALT)
    if serializer is None:
        raise RuntimeError("session secret not configured")
    try:
        payload = serializer.loads(token, max_age=TOOL_ATTRIBUTION_TTL_SECONDS)
    except (BadSignature, SignatureExpired) as exc:
        raise ValueError("tool attribution token is invalid or expired") from exc
    if not isinstance(payload, dict) or payload.get("actor") != actor:
        raise ValueError("tool attribution token belongs to another actor")
    snapshot = payload.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValueError("tool attribution token has no snapshot")
    return snapshot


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


def _supabase_auth_enabled() -> bool:
    return bool(get_settings().supabase_url)


@lru_cache(maxsize=1)
def _get_supabase_verifier() -> SupabaseJwtVerifier:
    settings = get_settings()
    if not settings.supabase_url:
        raise RuntimeError("Supabase auth is not configured")
    return SupabaseJwtVerifier(
        supabase_url=settings.supabase_url,
        audience=settings.supabase_jwt_audience,
        jwks_url=settings.supabase_jwks_url,
    )


async def _get_current_user_from_supabase(authorization: str | None) -> CurrentUser:
    identity = await get_supabase_identity(authorization)
    auth_user_id = identity.id

    from vestry.ledger.business_date import set_actor_timezone
    from vestry.ledger.tenancy import set_ledger_owner_user_id

    set_ledger_owner_user_id(str(auth_user_id))
    profile = await ProfileService().get_or_create_from_supabase_claims(
        auth_user_id=identity.actor,
        email=identity.email,
    )
    if profile is None or not profile.is_active:
        set_ledger_owner_user_id(None)
        set_actor_timezone(None)
        logger.warning(
            "supabase_auth_401",
            reason="profile_inactive_or_missing",
            auth_user_id=str(auth_user_id),
            profile_exists=profile is not None,
        )
        raise HTTPException(
            status_code=401,
            detail="Supabase user profile is not active",
        )

    from vestry.ledger.repositories.ledger import LedgerRepository

    await LedgerRepository(owner_user_id=str(auth_user_id)).ensure_primary_ledger()
    if not profile.starter_experts_initialized:
        from vestry.presentation.dependencies.providers import get_automation_service

        profile = await _ensure_starter_experts(
            profile,
            automation_service=get_automation_service(),
        )
    set_actor_timezone(profile.timezone)

    return CurrentUser(
        id=profile.auth_user_id,
        username=profile.username,
        display_name=profile.display_name,
        avatar_url=profile.avatar_url,
        is_admin=profile.is_admin,
        timezone=profile.timezone,
        via="supabase",
        starter_experts_initialized=profile.starter_experts_initialized,
    )


async def get_supabase_identity(
    authorization: str | None = Header(default=None),
) -> SupabaseIdentity:
    """Verify a Supabase JWT without creating profiles, ledgers, or automations."""

    if not _supabase_auth_enabled():
        raise HTTPException(status_code=503, detail="Supabase auth is not configured")
    if authorization is None:
        logger.warning("supabase_auth_401", reason="missing_authorization_header")
        raise HTTPException(status_code=401, detail="Missing Supabase access token")
    token = _extract_bearer_token(authorization)
    try:
        claims = await _get_supabase_verifier().verify(token)
    except SupabaseSigningKeysUnavailable as exc:
        raise HTTPException(
            status_code=503, detail="Supabase signing keys are unavailable"
        ) from exc
    except SupabaseJwtError as exc:
        logger.warning(
            "supabase_auth_401",
            reason="jwt_verify_failed",
            error=str(exc),
        )
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    if claims.role != "authenticated":
        logger.warning("supabase_auth_401", reason="role_mismatch", role=claims.role)
        raise HTTPException(
            status_code=401,
            detail="Supabase token is not an authenticated user token",
        )

    try:
        auth_user_id = UUID(claims.subject)
    except ValueError as exc:
        logger.warning(
            "supabase_auth_401", reason="subject_not_uuid", subject=claims.subject
        )
        raise HTTPException(
            status_code=401,
            detail="Supabase token subject is not a UUID",
        ) from exc

    return SupabaseIdentity(id=auth_user_id, email=claims.email)


async def _ensure_starter_experts(
    profile: UserProfile,
    *,
    automation_service: AutomationService | None,
) -> UserProfile:
    if profile.starter_experts_initialized:
        return profile
    if automation_service is None:
        logger.warning(
            "starter_expert_provisioning_deferred",
            user_id=str(profile.auth_user_id),
            reason="automation_service_unavailable",
        )
        return profile

    try:
        await automation_service.ensure_starter_experts(
            user_id=str(profile.auth_user_id),
            timezone_name=profile.timezone,
        )
        await ProfileService().mark_starter_experts_initialized(
            auth_user_id=profile.auth_user_id,
        )
    except Exception as exc:
        # Authentication remains available when the Automation store is
        # temporarily down. The profile flag stays false so the next Supabase
        # authenticated request safely retries the deterministic starter ids.
        logger.warning(
            "starter_expert_provisioning_deferred",
            user_id=str(profile.auth_user_id),
            reason="provisioning_failed",
            error=str(exc),
        )
        return profile
    return replace(profile, starter_experts_initialized=True)


async def get_supabase_current_user(
    authorization: str | None = Header(default=None),
) -> CurrentUser:
    """Authenticate explicitly with Supabase, ignoring any local session cookie.

    The Electron renderer uses this dependency only at the session-exchange
    boundary. Ordinary local API requests continue to use the signed local
    cookie so the desktop app remains usable offline.
    """
    if not _supabase_auth_enabled():
        raise HTTPException(status_code=503, detail="Supabase auth is not configured")
    user = await _get_current_user_from_supabase(authorization)
    sentry_sdk.set_user(diagnostic_user(user.id, user.username, user.display_name))
    return user


async def get_current_user(
    authorization: str | None = Header(default=None),
    session_cookie: str | None = Cookie(default=None, alias=USER_SESSION_COOKIE_NAME),
    request: Request = None,
) -> CurrentUser:
    user = await _resolve_current_user(authorization, session_cookie, request)
    from vestry.application.services.account_lifecycle import admit_request

    admit_request(request, user.actor)
    # Legacy development bearer principals use the secret itself as their id.
    # Only real account UUIDs are identities suitable for diagnostics.
    sentry_sdk.set_user(
        diagnostic_user(user.id, user.username, user.display_name)
        if isinstance(user.id, UUID)
        else None
    )
    return user


async def _resolve_current_user(
    authorization: str | None = Header(default=None),
    session_cookie: str | None = Cookie(default=None, alias=USER_SESSION_COOKIE_NAME),
    request: Request = None,
) -> CurrentUser:
    if authorization and authorization.startswith("Bearer vestry-device."):
        from vestry.desktop.mobile_access import (
            authenticate_device,
            device_token_allowed,
        )
        from vestry.ledger.business_date import set_actor_timezone
        from vestry.ledger.tenancy import set_ledger_owner_user_id

        device = authenticate_device(authorization)
        if device is None:
            raise HTTPException(
                status_code=401, detail="Device binding is invalid or revoked"
            )
        if request is not None and not device_token_allowed(
            request.method, request.url.path
        ):
            raise HTTPException(
                status_code=403, detail="Endpoint is outside this device authorization"
            )
        profile = await ProfileService().get_by_auth_user_id(UUID(device["actor"]))
        if profile is None or not profile.is_active:
            raise HTTPException(
                status_code=401, detail="Paired account is no longer active"
            )
        set_ledger_owner_user_id(device["actor"])
        set_actor_timezone(profile.timezone)
        return CurrentUser(
            id=profile.auth_user_id,
            username=profile.username,
            display_name=profile.display_name,
            avatar_url=profile.avatar_url,
            is_admin=False,
            timezone=profile.timezone,
            via="bearer",
            starter_experts_initialized=profile.starter_experts_initialized,
        )
    user_id = _verify_user_session_cookie(session_cookie)
    if user_id is not None:
        from vestry.ledger.business_date import (
            DEFAULT_LEDGER_TIMEZONE,
            set_actor_timezone,
        )
        from vestry.ledger.tenancy import set_ledger_owner_user_id

        set_ledger_owner_user_id(str(user_id))
        if _supabase_auth_enabled():
            profile = await ProfileService().get_by_auth_user_id(user_id)
            if profile is None or not profile.is_active:
                set_ledger_owner_user_id(None)
                set_actor_timezone(None)
                raise HTTPException(
                    status_code=401,
                    detail="User session is no longer active",
                )
            set_actor_timezone(profile.timezone)
            return CurrentUser(
                id=profile.auth_user_id,
                username=profile.username,
                display_name=profile.display_name,
                avatar_url=profile.avatar_url,
                is_admin=profile.is_admin,
                timezone=profile.timezone,
                via="session",
                starter_experts_initialized=profile.starter_experts_initialized,
            )

        from vestry.application.services.users import UserService
        from vestry.presentation.dependencies.providers import get_runtime_store

        memory = get_runtime_store()
        if memory is None:
            raise HTTPException(status_code=503, detail="memory service unavailable")
        user = await UserService(memory).get_by_id(user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=401,
                detail="User session is no longer active",
            )
        set_actor_timezone(user.timezone)
        return CurrentUser(
            id=user.id,
            username=user.username,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
            is_admin=user.is_admin,
            timezone=user.timezone,
            via="session",
        )

    if _supabase_auth_enabled():
        return await _get_current_user_from_supabase(authorization)

    if authorization is not None:
        token = await verify_bearer_token(authorization=authorization)
        from vestry.ledger.business_date import (
            DEFAULT_LEDGER_TIMEZONE,
            set_actor_timezone,
        )
        from vestry.ledger.tenancy import set_ledger_owner_user_id

        set_ledger_owner_user_id(token)
        set_actor_timezone(DEFAULT_LEDGER_TIMEZONE)
        return CurrentUser(
            id=token,  # type: ignore[arg-type]
            username=token,
            display_name=None,
            avatar_url=None,
            is_admin=False,
            timezone=DEFAULT_LEDGER_TIMEZONE,
            via="bearer",
        )

    raise HTTPException(status_code=401, detail="Missing or invalid user session")


async def verify_admin_principal(
    _request: Request,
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


async def require_user_write_header(
    x_vestry_user: str | None = Header(default=None, alias="X-Vestry-User"),
) -> None:
    """Reject current-user writes that do not carry the user CSRF header."""
    if x_vestry_user != USER_WRITE_HEADER_VALUE:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Missing or invalid {USER_WRITE_HEADER_NAME} header. "
                "Set 'X-Vestry-User: 1' on current-user write requests."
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
