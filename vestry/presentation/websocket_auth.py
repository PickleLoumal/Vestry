"""Shared authentication and origin policy for browser WebSocket transports."""

from __future__ import annotations

import asyncio
import hmac
import os
from urllib.parse import urlparse

import httpx
from asyncpg.exceptions import (
    CannotConnectNowError,
    DeadlockDetectedError,
    PostgresConnectionError,
    SerializationError,
    TooManyConnectionsError,
)
from fastapi import HTTPException, WebSocket, WebSocketException
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from vestry.config import settings
from vestry.logging import get_logger
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.dependencies.auth import USER_SESSION_COOKIE_NAME

logger = get_logger(__name__)

_TRANSIENT_HTTP_STATUSES = {408, 429, 502, 503, 504}
WS_HANDSHAKE_TIMEOUT_SECONDS = 60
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


def ws_dependency_unavailable(exc: BaseException) -> bool:
    cause: BaseException | None = exc
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if (
            isinstance(cause, HTTPException)
            and cause.status_code in _TRANSIENT_HTTP_STATUSES
        ):
            return True
        if (
            isinstance(cause, httpx.HTTPStatusError)
            and cause.response.status_code in _TRANSIENT_HTTP_STATUSES
        ):
            return True
        if isinstance(
            cause,
            (
                ConnectionError,
                TimeoutError,
                PoolTimeoutError,
                httpx.NetworkError,
                httpx.TimeoutException,
                PostgresConnectionError,
                CannotConnectNowError,
                DeadlockDetectedError,
                SerializationError,
                TooManyConnectionsError,
            ),
        ):
            return True
        cause = cause.__cause__
    return False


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
        async with asyncio.timeout(WS_HANDSHAKE_TIMEOUT_SECONDS):
            current_user = await get_current_user(
                authorization=authorization,
                session_cookie=session_cookie,
            )
    except Exception as exc:
        if ws_dependency_unavailable(exc) or (
            isinstance(exc, HTTPException) and exc.status_code == 409
        ):
            raise WebSocketException(
                code=1011, reason="Authentication service is unavailable"
            ) from exc
        if isinstance(exc, HTTPException) and exc.status_code in {401, 403}:
            return False, ""
        logger.error("websocket_auth_error", exc_info=exc)
        raise WebSocketException(
            code=4500, reason="Authentication failed internally"
        ) from exc
    return True, current_user.actor


__all__ = [
    "WS_HANDSHAKE_TIMEOUT_SECONDS",
    "WS_MARKER_SUBPROTOCOL",
    "accepted_ws_subprotocol",
    "authorize_ws",
    "desktop_startup_token_valid",
    "has_bearer_subprotocol",
    "parse_ws_subprotocols",
    "ws_dependency_unavailable",
    "ws_origin_allowed",
]
