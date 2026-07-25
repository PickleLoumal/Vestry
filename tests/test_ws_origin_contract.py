from __future__ import annotations

from types import SimpleNamespace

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
