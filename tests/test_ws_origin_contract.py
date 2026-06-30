from __future__ import annotations

from types import SimpleNamespace

from vestry.presentation.routers import agents


def test_local_app_ws_origin_rejects_public_origins(monkeypatch) -> None:
    monkeypatch.setattr(agents.settings, "runtime_mode", "local_app")
    websocket = SimpleNamespace(headers={"origin": "https://vestry.example"})

    assert agents._ws_origin_allowed(websocket) is False


def test_local_app_ws_origin_allows_localhost(monkeypatch) -> None:
    monkeypatch.setattr(agents.settings, "runtime_mode", "local_app")
    websocket = SimpleNamespace(headers={"origin": "http://localhost:5173"})

    assert agents._ws_origin_allowed(websocket) is True
