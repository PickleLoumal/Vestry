"""Admin auth endpoints (PR A — Memory Manager UI).

Three endpoints back the SPA's auth shell:

* ``POST /admin/auth/login``  exchange the bearer token for a signed
  ``vestry_admin_session`` cookie.
* ``POST /admin/auth/logout`` clear the cookie.
* ``GET  /admin/auth/me``     report whether the caller is
  authenticated and which feature flags the SPA should respect.

Bearer-token CLI / curl flows continue to work against every other
``/admin/*`` route — see ``verify_admin_principal``. This router exists
only so a browser SPA can keep talking to the API without baking the
admin token into client-side code.
"""

from __future__ import annotations

import hmac
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from vestry.config import settings
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    AdminPrincipal,
    check_login_rate_limit,
    issue_session_cookie,
    verify_admin_principal,
)
from vestry.presentation.schemas.admin import AuthMeResponse, LoginRequest

logger = get_logger(__name__)

router = APIRouter(prefix="/admin/auth", tags=["Admin"])


def _client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _is_secure_request(request: Request) -> bool:
    """Best-effort secure-flag detection for the cookie.

    Honours ``X-Forwarded-Proto`` so cookies issued behind a TLS
    terminating proxy stay secure. Falls back to the ASGI scheme.
    """
    forwarded = request.headers.get("x-forwarded-proto", "")
    if forwarded:
        return forwarded.split(",")[0].strip().lower() == "https"
    return request.url.scheme == "https"


@router.post("/login", status_code=200)
async def admin_login(
    body: LoginRequest,
    request: Request,
    response: Response,
) -> AuthMeResponse:
    """Exchange the admin bearer token for a signed session cookie.

    Rate-limited per IP to ``5 attempts / minute`` so a leaked log file
    or curious LAN actor can't brute-force the token.
    """
    expected = os.getenv("VESTRY_API_TOKEN", "")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Admin login unavailable: VESTRY_API_TOKEN is not configured.",
        )

    client_ip = _client_ip(request)
    check_login_rate_limit(client_ip)

    if not hmac.compare_digest(body.token, expected):
        logger.info("admin_login_failed", client_ip=client_ip)
        raise HTTPException(status_code=401, detail="Invalid token")

    try:
        cookie_value = issue_session_cookie(sub="admin")
    except RuntimeError:
        # _session_secret() returned empty even though VESTRY_API_TOKEN
        # was set — should be impossible, but bail loudly rather than
        # emit an unsigned cookie.
        raise HTTPException(
            status_code=503,
            detail="Admin login unavailable: session secret missing.",
        ) from None

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_value,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="strict",
        secure=_is_secure_request(request),
        path="/admin",
    )
    logger.info("admin_login_success", client_ip=client_ip)
    return AuthMeResponse(
        authenticated=True,
        via="cookie",
        expires_in_seconds=SESSION_TTL_SECONDS,
        curated_enabled=settings.use_curated_memory,
        dream_enabled=settings.dream_enabled,
        default_user_id=settings.default_user_id,
    )


@router.post("/logout", status_code=204)
async def admin_logout(request: Request, response: Response) -> Response:
    """Clear the session cookie. Always 204 — logging out is idempotent."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/admin",
        samesite="strict",
        secure=_is_secure_request(request),
        httponly=True,
    )
    logger.info("admin_logout", client_ip=_client_ip(request))
    response.status_code = 204
    return response


@router.get("/me")
async def admin_me(
    principal: AdminPrincipal = Depends(verify_admin_principal),
) -> AuthMeResponse:
    """Report auth state + admin-relevant feature flags to the SPA."""
    return AuthMeResponse(
        authenticated=True,
        via=principal.via,
        expires_in_seconds=SESSION_TTL_SECONDS if principal.via == "cookie" else None,
        curated_enabled=settings.use_curated_memory,
        dream_enabled=settings.dream_enabled,
        default_user_id=settings.default_user_id,
    )
