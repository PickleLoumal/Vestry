from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.websockets import WebSocketDisconnect

from vestry.presentation import websocket_auth
from vestry.presentation.routers import agents


@pytest.mark.parametrize(
    "failure,close_code",
    [
        (HTTPException(401, "expired"), 4401),
        (HTTPException(403, "disabled account"), 4401),
        (HTTPException(409, "account reset in progress"), 1011),
        (HTTPException(503, "profile service offline"), 1011),
        (TimeoutError("storage unavailable"), 1011),
        (PoolTimeoutError("connection pool exhausted"), 1011),
        (KeyError("profile defect"), 4500),
    ],
)
@pytest.mark.parametrize("route", ["chat", "updates", "csv"])
def test_authentication_failure_closes_before_any_subscription(
    monkeypatch, route, failure, close_code
):
    from vestry.presentation.routers import csv_imports, updates

    test_uuid = "00000000-0000-0000-0000-000000000001"
    routes = {
        "chat": (
            agents,
            "/ws",
            {"id": "sub", "method": "vestry/subscribe", "params": {"sessionId": "s"}},
            "_ws_origin_allowed",
            "get_session_manager",
        ),
        "updates": (
            updates,
            "/updates/ws",
            {"type": "app_updates_subscribe"},
            "ws_origin_allowed",
            "get_app_update_bus",
        ),
        "csv": (
            csv_imports,
            f"/imports/{test_uuid}/review-resolution-runs/{test_uuid}/ws",
            {"op": "subscribe"},
            "ws_origin_allowed",
            "get_csv_import_service",
        ),
    }
    module, url, request, origin, service_attr = routes[route]
    logger, service = (
        Mock(),
        Mock(side_effect=AssertionError("unauthenticated subscription")),
    )
    monkeypatch.setattr(websocket_auth, "logger", logger)
    monkeypatch.setattr(websocket_auth, "desktop_startup_token_valid", lambda _: True)
    monkeypatch.setattr(
        websocket_auth, "get_current_user", AsyncMock(side_effect=failure)
    )
    monkeypatch.setattr(module, origin, lambda _: True)
    monkeypatch.setattr(module, service_attr, service)
    app = FastAPI()
    app.include_router(module.router)
    app.dependency_overrides[agents.get_analysis_service] = lambda: None
    app.dependency_overrides[agents.get_analysis_workspace_service] = lambda: None
    with TestClient(app) as client, client.websocket_connect(url) as connection:
        connection.send_json(request)
        with pytest.raises(WebSocketDisconnect) as closed:
            while True:
                connection.receive_json()
        assert closed.value.code == close_code
    service.assert_not_called()
    if close_code == 4500:
        logger.error.assert_called_once_with("websocket_auth_error", exc_info=failure)
    else:
        logger.error.assert_not_called()


def test_local_app_ws_origin_rejects_public_origins(monkeypatch) -> None:
    monkeypatch.setattr(agents.settings, "runtime_mode", "local_app")
    websocket = SimpleNamespace(headers={"origin": "https://vestry.example"})

    assert agents._ws_origin_allowed(websocket) is False


def test_local_app_ws_origin_allows_only_configured_exact_origin(monkeypatch) -> None:
    monkeypatch.setattr(agents.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(
        agents.settings,
        "cors_allowed_origins",
        ["http://127.0.0.1:49152"],
    )
    trusted = SimpleNamespace(headers={"origin": "http://127.0.0.1:49152"})
    wrong_port = SimpleNamespace(headers={"origin": "http://127.0.0.1:5173"})
    missing = SimpleNamespace(headers={})

    assert agents._ws_origin_allowed(trusted) is True
    assert agents._ws_origin_allowed(wrong_port) is False
    assert agents._ws_origin_allowed(missing) is False


def test_local_app_ws_requires_startup_cookie(monkeypatch) -> None:
    monkeypatch.setattr(agents.settings, "runtime_mode", "local_app")
    monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", "desktop-secret")

    valid = SimpleNamespace(cookies={"vestry_desktop_startup": "desktop-secret"})
    invalid = SimpleNamespace(cookies={"vestry_desktop_startup": "wrong"})
    missing = SimpleNamespace(cookies={})

    assert agents._desktop_startup_token_valid(valid) is True
    assert agents._desktop_startup_token_valid(invalid) is False
    assert agents._desktop_startup_token_valid(missing) is False


@pytest.mark.asyncio
async def test_ws_explicit_access_token_does_not_inherit_session_cookie(
    monkeypatch,
) -> None:
    observed: dict[str, str | None] = {}

    async def get_current_user(*, authorization, session_cookie):
        observed["authorization"] = authorization
        observed["session_cookie"] = session_cookie
        return SimpleNamespace(actor="token-user")

    monkeypatch.setattr(websocket_auth, "desktop_startup_token_valid", lambda _ws: True)
    monkeypatch.setattr(websocket_auth, "get_current_user", get_current_user)
    websocket = SimpleNamespace(cookies={"vestry_session": "stale-cookie"})

    authorized, actor = await websocket_auth.authorize_ws(
        websocket,
        access_token="fresh-token",
    )

    assert authorized is True
    assert actor == "token-user"
    assert observed == {
        "authorization": "Bearer fresh-token",
        "session_cookie": None,
    }


@pytest.mark.asyncio
async def test_ws_without_access_token_uses_session_cookie(monkeypatch) -> None:
    observed: dict[str, str | None] = {}

    async def get_current_user(*, authorization, session_cookie):
        observed["authorization"] = authorization
        observed["session_cookie"] = session_cookie
        return SimpleNamespace(actor="session-user")

    monkeypatch.setattr(websocket_auth, "desktop_startup_token_valid", lambda _ws: True)
    monkeypatch.setattr(websocket_auth, "get_current_user", get_current_user)
    websocket = SimpleNamespace(cookies={"vestry_session": "valid-cookie"})

    authorized, actor = await websocket_auth.authorize_ws(
        websocket,
        access_token=None,
    )

    assert authorized is True
    assert actor == "session-user"
    assert observed == {
        "authorization": None,
        "session_cookie": "valid-cookie",
    }
