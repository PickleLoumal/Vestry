"""Live desktop regression. Build with npm run build:desktop in frontend and
npm run build in desktop. Set VESTRY_TEST_ELECTRON_DEEPSEEK, DEEPSEEK_API_KEY,
VESTRY_INFERENCE_MODE=direct and the backend E2E database variables before pytest.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import socket
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_runtime_fault_e2e import endpoint as endpoint  # pytest fixture
from vestry.application.services.users import UserService
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.presentation import websocket_auth
from vestry.presentation.dependencies import providers
from vestry.presentation.dependencies.auth import issue_user_session_cookie
from vestry.presentation.routers import agents, auth, health

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def desktop_home():
    # The desktop host and Uvicorn share a Unix socket; keep its path short.
    with tempfile.TemporaryDirectory(prefix="vestry-el-") as home:
        yield Path(home)


@pytest.fixture
def chat_listener(desktop_home):
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(desktop_home / "backend.sock"))
        yield listener


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_ELECTRON_DEEPSEEK"),
    reason="Opt-in Electron + live DeepSeek",
)
@pytest.mark.parametrize("endpoint", ["deepseek"], indirect=True)
async def test_desktop_edit_resubmit_and_fork(endpoint, desktop_home, monkeypatch):
    app = endpoint.app
    monkeypatch.setenv("VESTRY_DESKTOP_BUILD_ID", "dev")
    app.include_router(health.router)
    app.state.runtime_schema_ok = endpoint.memory._table_ensured
    app.state.startup_complete = True

    user = SimpleNamespace(
        id=uuid.uuid4(),
        username="desktop-test",
        display_name=None,
        avatar_url=None,
        is_active=True,
        is_admin=False,
        timezone="UTC",
    )

    async def lookup_user(_service, user_id):
        return user if user_id == user.id else None

    monkeypatch.setattr(UserService, "get_by_id", lookup_user)
    monkeypatch.setenv("VESTRY_SESSION_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setattr(websocket_auth.settings, "supabase_url", None)
    monkeypatch.setattr(providers, "get_runtime_store", lambda: endpoint.memory)
    app.include_router(auth.router)

    @app.get("/onboarding/state")
    async def test_onboarding():
        return {
            "status": "completed",
            "current_step": "complete",
            "version": 1,
            "draft": {"accounts": []},
        }

    thread = str(uuid.uuid4())
    original, edited, side = (uuid.uuid4().hex[:12] for _ in range(3))
    side_admitted = asyncio.Event()

    # Keep the source in flight until the user has moved the queued input to a
    # side chat. Both responses still come from the actual provider.
    async def create(**request):
        inputs = json.dumps(request["input"], default=str)
        if side in inputs:
            side_admitted.set()
        elif edited in inputs:
            await asyncio.wait_for(side_admitted.wait(), 60)
        return await DeepSeekResponsesClient.create(endpoint.client, **request)

    endpoint.client.create.side_effect = create
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]

    startup_token = secrets.token_urlsafe(32)
    (desktop_home / "desktop_startup_token").write_text(startup_token)
    monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", startup_token)
    monkeypatch.setattr(websocket_auth.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(
        websocket_auth.settings, "cors_allowed_origins", [f"http://127.0.0.1:{port}"]
    )
    monkeypatch.setattr(agents, "_authorize_ws", websocket_auth.authorize_ws)

    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "HOME",
            "DISPLAY",
            "XAUTHORITY",
            "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS",
        )
        if k in os.environ
    }
    process = await asyncio.create_subprocess_exec(
        "node",
        "test/fixtures/chat-edit-electron.cjs",
        str(port),
        str(user.id),
        thread,
        original,
        edited,
        side,
        cwd=ROOT / "desktop",
        env={
            **env,
            "VESTRY_E2E_SESSION": issue_user_session_cookie(user_id=user.id),
            "CI": "true",
            "VESTRY_DESKTOP_HEADLESS": "1",
            "VESTRY_DESKTOP_DATA_HOME": str(desktop_home),
            "VESTRY_DESKTOP_API_PORT": str(port),
        },
    )
    try:
        assert await asyncio.wait_for(process.wait(), 160) == 0
    finally:
        side_admitted.set()
        if process.returncode is None:
            process.kill()
            await process.wait()
    inputs = [
        json.dumps(call.kwargs["input"], default=str)
        for call in endpoint.client.create.await_args_list
    ]
    assert any(original in text for text in inputs)
    assert any(edited in text and side not in text for text in inputs)
    assert any(edited in text and side in text for text in inputs)
    assert all(
        original not in text for text in inputs if edited in text or side in text
    )
