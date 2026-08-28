"""Shared authentication and origin policy for browser WebSocket transports."""

from __future__ import annotations

import hmac
import os
from urllib.parse import urlparse

from fastapi import HTTPException, WebSocket

from vestry.config import settings
from vestry.logging import get_logger
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.dependencies.auth import USER_SESSION_COOKIE_NAME

logger = get_logger(__name__)

WS_MARKER_SUBPROTOCOL = "vestry.v2"


def parse_ws_subprotocols(websocket: WebSocket) -> list[str]:
    raw = websocket.headers.get("sec-websocket-protocol", "")
    return [part.strip() for part in raw.split(",") if part.strip()]


def accepted_ws_subprotocol(websocket: WebSocket) -> str | None:
    offered = parse_ws_subprotocols(websocket)
    return WS_MARKER_SUBPROTOCOL if WS_MARKER_SUBPROTOCOL in offered else None


def has_bearer_subprotocol(websocket: WebSocket) -> bool:
    return any(
        protocol.startswith("bearer.") for protocol in parse_ws_subprotocols(websocket)
    )


def _is_local_ws_origin(origin: str) -> bool:
    try:
        parsed = urlparse(origin)
    except Exception:
        return False
    return parsed.hostname in {"localhost", "127.0.0.1", "::1"}


def ws_origin_allowed(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if settings.is_local_app_runtime:
        return bool(origin) and origin in set(settings.cors_allowed_origins)
    if not origin:
        return True
    if _is_local_ws_origin(origin):
        return True
    return origin in set(settings.cors_allowed_origins)


def desktop_startup_token_valid(websocket: WebSocket) -> bool:
    if not settings.is_local_app_runtime:
        return True
    expected = os.environ.get("VESTRY_DESKTOP_STARTUP_TOKEN", "")
    supplied = websocket.cookies.get("vestry_desktop_startup", "")
    return bool(expected and supplied) and hmac.compare_digest(supplied, expected)


async def authorize_ws(
    websocket: WebSocket,
    *,
    access_token: str | None,
) -> tuple[bool, str]:
    """Authenticate after subscribe so bearer tokens never enter proxy logs."""

    if not desktop_startup_token_valid(websocket):
        return False, ""
    authorization = f"Bearer {access_token}" if access_token else None
    # An explicit credential must determine the socket identity. Mixing it with
    # an ambient cookie lets a stale session silently override a fresh token.
    session_cookie = (
        None
        if authorization is not None
        else websocket.cookies.get(USER_SESSION_COOKIE_NAME)
    )
    try:
        current_user = await get_current_user(
            authorization=authorization,
            session_cookie=session_cookie,
        )
    except HTTPException as exc:
        logger.info(
            "websocket_auth_rejected",
            status=exc.status_code,
            detail=str(exc.detail),
        )
        return False, ""
    except Exception as exc:
        logger.warning("websocket_auth_error", error=str(exc))
        return False, ""
    return True, current_user.actor


__all__ = [
    "WS_MARKER_SUBPROTOCOL",
    "accepted_ws_subprotocol",
    "authorize_ws",
    "desktop_startup_token_valid",
    "has_bearer_subprotocol",
    "parse_ws_subprotocols",
    "ws_origin_allowed",
]
