import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.desktop import mobile_access
from vestry.presentation.dependencies.auth import get_current_user
from vestry.presentation.routers import mobile_sync


@pytest.fixture
def pairing_app(tmp_path, monkeypatch):
    monkeypatch.setenv("VESTRY_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(mobile_sync.settings, "runtime_mode", "local_app")
    app = FastAPI()
    app.include_router(mobile_sync.router, prefix="/sync")
    app.state.mobile_pairing_lock = asyncio.Lock()
    app.state.mobile_pairings = {}
    app.state.ensure_mobile_listener = AsyncMock()
    user = SimpleNamespace(actor=str(uuid4()))
    app.dependency_overrides[get_current_user] = lambda: user
    return app, user, tmp_path


def test_qr_issues_actor_bound_grant_and_reuses_it(pairing_app):
    app, user, path = pairing_app
    with TestClient(app, client=("127.0.0.1", 1234)) as client:
        first = client.post("/sync/pairing-qr", headers={"X-Vestry-User": "1"})
        second = client.post("/sync/pairing-qr", headers={"X-Vestry-User": "1"})
    assert first.status_code == 200
    assert first.content.startswith(b"\x89PNG")
    assert first.headers["cache-control"] == "no-store"
    assert first.content == second.content
    assert len(list((path / "mobile-access/devices").glob("*.json"))) == 1
    pairing = app.state.mobile_pairings[user.actor]
    record = mobile_access.authenticate_device("Bearer " + pairing["access_token"])
    assert record["actor"] == user.actor
    assert app.state.ensure_mobile_listener.await_count == 2


@pytest.mark.parametrize(
    "host,headers", [("192.168.1.12", {"X-Vestry-User": "1"}), ("127.0.0.1", {})]
)
def test_qr_refuses_network_and_unmarked_requests(pairing_app, host, headers):
    app, _, path = pairing_app
    with TestClient(app, client=(host, 1234)) as client:
        assert client.post("/sync/pairing-qr", headers=headers).status_code == 403
    assert not (path / "mobile-access").exists()
    assert not mobile_access.device_token_allowed("POST", "/sync/pairing-qr")


def test_qr_does_not_publish_before_listener_ready(pairing_app):
    app, _, _ = pairing_app
    app.state.ensure_mobile_listener.side_effect = RuntimeError("port occupied")
    with TestClient(app, client=("127.0.0.1", 1234)) as client:
        response = client.post("/sync/pairing-qr", headers={"X-Vestry-User": "1"})
    assert response.status_code == 503
    assert "image/png" not in response.headers["content-type"]


@pytest.mark.asyncio
async def test_qr_accepts_authenticated_desktop_unix_socket(pairing_app, monkeypatch):
    from vestry.desktop.serve import install_desktop_startup_guard

    app, _, _ = pairing_app
    monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", "desktop-secret")
    install_desktop_startup_guard(app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=None), base_url="http://desktop"
    ) as client:
        headers = {"X-Vestry-User": "1"}
        assert (
            await client.post("/sync/pairing-qr", headers=headers)
        ).status_code == 403
        client.cookies.set("vestry_desktop_startup", "desktop-secret")
        response = await client.post("/sync/pairing-qr", headers=headers)
        assert response.status_code == 200
        assert response.content.startswith(b"\x89PNG")
        assert (await client.post("/sync/pairing-qr")).status_code == 403


@pytest.mark.asyncio
async def test_qr_rejects_unverified_unix_socket_and_network_with_desktop_cookie(
    pairing_app, monkeypatch
):
    from vestry.desktop.serve import install_desktop_startup_guard

    app, _, _ = pairing_app
    headers = {"X-Vestry-User": "1", "Cookie": "vestry_desktop_startup=desktop-secret"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=None), base_url="http://desktop"
    ) as client:
        assert (
            await client.post("/sync/pairing-qr", headers=headers)
        ).status_code == 403

    # A valid installation cookie does not make a LAN peer a desktop transport.
    network_app = FastAPI()
    network_app.include_router(mobile_sync.router, prefix="/sync")
    network_app.dependency_overrides.update(app.dependency_overrides)
    monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", "desktop-secret")
    install_desktop_startup_guard(network_app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=network_app, client=("192.168.1.12", 1234)),
        base_url="http://desktop",
    ) as client:
        assert (
            await client.post("/sync/pairing-qr", headers=headers)
        ).status_code == 403


def test_first_pairing_starts_listener_once_and_closes_with_app(tmp_path, monkeypatch):
    monkeypatch.setenv("VESTRY_DATA_HOME", str(tmp_path))
    lifecycle = []

    @asynccontextmanager
    async def listener(_app, _directory):
        lifecycle.append("start")
        yield
        lifecycle.append("stop")

    monkeypatch.setattr(mobile_access, "_mobile_listener", listener)
    app = FastAPI()
    mobile_access.install_mobile_listener(app)

    @app.post("/start")
    async def start():
        await asyncio.gather(
            app.state.ensure_mobile_listener(), app.state.ensure_mobile_listener()
        )
        return {}

    with TestClient(app) as client:
        assert lifecycle == []
        assert client.post("/start").status_code == 200
        assert lifecycle == ["start"]
    assert lifecycle == ["start", "stop"]
