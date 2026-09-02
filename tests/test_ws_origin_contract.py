from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.presentation import websocket_auth
from vestry.presentation.routers import agents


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
