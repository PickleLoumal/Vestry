"""Real SIGTERM must finish ASGI cleanup and return to database-owner cleanup."""

import os
import signal
import subprocess
import sys
import time


def test_sigterm_returns_to_launcher_after_asgi_shutdown(tmp_path):
    log = tmp_path / "order"
    code = """
import os
from pathlib import Path
import uvicorn
from vestry.desktop.server import DesktopServer
log = Path(os.environ["SHUTDOWN_TEST_LOG"])
def record(message):
    with log.open("a") as stream:
        stream.write(message + "\\n")
async def application(scope, receive, send):
    if scope["type"] != "lifespan":
        return
    while True:
        event = await receive()
        if event["type"] == "lifespan.startup":
            await send({"type": "lifespan.startup.complete"})
        elif event["type"] == "lifespan.shutdown":
            record("services_closed")
            await send({"type": "lifespan.shutdown.complete"})
            return
class ProbeServer(DesktopServer):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        record("ready")
try:
    config = uvicorn.Config(application, host="127.0.0.1", port=0, log_level="error")
    ProbeServer(config).run()
finally:
    record("database_owner_cleanup")
"""
    child = subprocess.Popen(
        [sys.executable, "-c", code],
        env={**os.environ, "SHUTDOWN_TEST_LOG": str(log)},
    )
    try:
        deadline = time.monotonic() + 10
        while not log.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert log.exists(), "server never started"
        child.send_signal(signal.SIGTERM)
        assert child.wait(timeout=5) == 0
        assert log.read_text().splitlines() == [
            "ready",
            "services_closed",
            "database_owner_cleanup",
        ]
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()


def test_sigterm_during_database_startup_unwinds_before_provisioning(tmp_path):
    # Signal the production launcher after it has acquired an owned resource,
    # while Uvicorn has no signal handlers installed yet.
    script = """
from pathlib import Path
import os, time
from vestry.desktop import serve
root = Path(os.environ["HOME_FIXTURE"])
class ProbeDatabase:
    def __init__(self, *args, **kwargs): pass
    def ensure_running(self):
        (root / "started").touch()
        while not (root / "release").exists(): time.sleep(.01)
    def stop(self, *, timeout_seconds, force):
        assert not force and timeout_seconds > 0
        (root / "stopped").touch()
serve.EmbeddedPostgres = ProbeDatabase
raise SystemExit(serve.main(["--home", str(root)]))
"""
    child = subprocess.Popen(
        [sys.executable, "-c", script],
        env={
            **os.environ,
            "HOME_FIXTURE": str(tmp_path),
            "VESTRY_DESKTOP_LIFECYCLE": "1",
        },
    )
    try:
        deadline = time.monotonic() + 10
        while not (tmp_path / "started").exists():
            assert child.poll() is None and time.monotonic() < deadline
            time.sleep(0.01)
        child.send_signal(signal.SIGTERM)
        (tmp_path / "release").touch()
        assert child.wait(timeout=5) == 0
        assert (tmp_path / "stopped").exists()
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()


async def test_quit_during_asgi_startup_delivers_lifespan_shutdown(monkeypatch):
    import asyncio

    import uvicorn

    from vestry.desktop import lifecycle
    from vestry.desktop.server import DesktopServer

    starting, resume = asyncio.Event(), asyncio.Event()
    received = []

    async def application(scope, receive, send):
        assert scope["type"] == "lifespan"
        received.append((await receive())["type"])
        starting.set()
        await resume.wait()
        await send({"type": "lifespan.startup.complete"})
        received.append((await receive())["type"])
        await send({"type": "lifespan.shutdown.complete"})

    monkeypatch.setattr(lifecycle, "admission", lifecycle.RuntimeAdmission())
    monkeypatch.setenv("VESTRY_DESKTOP_LIFECYCLE", "1")
    server = DesktopServer(uvicorn.Config(application, host="127.0.0.1", port=0))
    task = asyncio.create_task(server.serve())
    await asyncio.wait_for(starting.wait(), timeout=3)
    server.handle_exit(signal.SIGTERM, None)
    resume.set()
    await asyncio.wait_for(task, timeout=3)
    assert received == ["lifespan.startup", "lifespan.shutdown"]


async def test_cleanup_child_cancellation_does_not_swallow_shutdown_deadline(
    monkeypatch,
):
    import asyncio
    import time
    from types import SimpleNamespace

    from vestry.desktop.lifecycle import admission
    from vestry.presentation.app import _shutdown, create_app

    app = create_app()
    cancelled = asyncio.Event()

    async def stuck_close():
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    app.state.insight_worker = SimpleNamespace(close=stuck_close)
    monkeypatch.setattr(admission, "deadline", time.monotonic() + 3.05)
    monkeypatch.setattr(admission, "shutdown_failed", False)
    await asyncio.wait_for(_shutdown(app), timeout=1)
    assert cancelled.is_set()
    assert admission.shutdown_failed


def test_ready_announcement_means_the_listener_accepts_requests():
    import select
    import socket
    from urllib.request import urlopen

    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    code = """
import os
import uvicorn
from vestry.desktop.server import DesktopServer
async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            event = await receive()
            if event["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif event["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    else:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ready"})
DesktopServer(uvicorn.Config(app, host="127.0.0.1",
    port=int(os.environ["VESTRY_DESKTOP_API_PORT"]), log_level="error")).run()
"""
    child = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "VESTRY_DESKTOP_API_PORT": str(port)},
        text=True,
    )
    try:
        assert select.select([child.stdout], [], [], 10)[0], (
            "server never announced readiness"
        )
        assert child.stdout.readline().strip() == f"VESTRY_DESKTOP_READY port={port}"
        with urlopen(f"http://127.0.0.1:{port}/ready", timeout=1) as response:
            assert response.status == 200
            assert response.read() == b"ready"
        child.send_signal(signal.SIGTERM)
        assert child.wait(timeout=5) == 0
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()


async def test_shutdown_cancels_all_producers_and_continues_after_component_error(
    monkeypatch,
):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from vestry.desktop.lifecycle import admission
    from vestry.imports import review_resolution_events
    from vestry.presentation import app as app_module
    from vestry.presentation.dependencies import providers

    calls = []
    sessions_drained = asyncio.Event()

    async def record(name, fail=False):
        calls.append(name)
        if name == "sessions":
            sessions_drained.set()
        if fail:
            raise RuntimeError(name)

    async def producer(name):
        try:
            await asyncio.Event().wait()
        finally:
            await sessions_drained.wait()
            calls.append(name)

    app = app_module.create_app()
    names = (
        "memory_maintenance_task",
        "automation_scheduler_task",
        "provider_transport_prewarm_task",
        "recurring_auto_post_task",
    )
    tasks = [asyncio.create_task(producer(name)) for name in names]
    for name, task in zip(names, tasks, strict=True):
        setattr(app.state, name, task)
    await asyncio.sleep(0)
    app.state.insight_worker = SimpleNamespace(close=lambda: record("insights", True))
    app.state.session_manager = SimpleNamespace(shutdown=lambda: record("sessions"))
    monkeypatch.setattr(providers, "close_vestry_runtime", lambda: record("runtime"))
    monkeypatch.setattr(providers, "get_app_update_bus", lambda: None)
    monkeypatch.setattr(
        review_resolution_events,
        "get_csv_review_resolution_event_bus",
        lambda: SimpleNamespace(close=AsyncMock()),
    )
    monkeypatch.setattr(app_module, "close_ledger_engine", lambda: record("ledger"))
    monkeypatch.setattr(admission, "deadline", time.monotonic() + 5)
    monkeypatch.setattr(admission, "shutdown_failed", False)
    await asyncio.wait_for(app_module._shutdown(app), timeout=1)
    assert all(task.cancelled() for task in tasks)
    assert sorted(calls[:-2]) == sorted([*names, "insights", "sessions"])
    assert calls[-2:] == ["runtime", "ledger"]
    assert admission.shutdown_failed


async def test_session_manager_closes_all_actors_once_and_rejects_late_admission():
    import asyncio
    from types import SimpleNamespace

    import pytest

    from vestry.runtime.session_actor import (
        SessionManager,
        SessionManagerClosedError,
        SessionManagerCloseError,
    )

    manager = object.__new__(SessionManager)
    manager._closed = False
    manager._shutdown_task = None
    manager._lock = asyncio.Lock()
    manager._eviction_task = None
    manager._automation_heartbeat_tasks = {}
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def first():
        calls.append("first")
        started.set()
        await release.wait()
        raise RuntimeError("flush failed")

    async def second():
        calls.append("second")
        release.set()

    manager._actors = {
        ("user", "1"): SimpleNamespace(close=first),
        ("user", "2"): SimpleNamespace(close=second),
    }
    shutdown = asyncio.create_task(manager.shutdown())
    await started.wait()
    with pytest.raises(SessionManagerClosedError):
        await manager.get_or_create("late", owner_user_id="user")
    with pytest.raises(SessionManagerCloseError):
        await asyncio.wait_for(shutdown, 1)
    with pytest.raises(SessionManagerCloseError):
        await manager.shutdown()
    assert calls == ["first", "second"]


async def test_runtime_owner_closes_providers_and_analysis_when_memory_close_fails(
    monkeypatch,
):
    from functools import lru_cache
    from types import SimpleNamespace

    import pytest

    from vestry.presentation.dependencies import providers

    calls = []

    async def close(name, fail=False):
        calls.append(name)
        if fail:
            raise RuntimeError("memory close failed")

    @lru_cache
    def execution():
        return SimpleNamespace(close=lambda: close("execution"))

    @lru_cache
    def typesafe():
        return SimpleNamespace(aclose=lambda: close("typesafe"))

    typesafe()
    execution()

    @lru_cache
    def memory():
        return SimpleNamespace(close=lambda: close("memory", True))

    @lru_cache
    def analysis():
        return SimpleNamespace(aclose=lambda: close("analysis"))

    memory()
    analysis()
    monkeypatch.setattr(
        providers,
        "get_memories",
        memory,
    )
    monkeypatch.setattr(providers, "get_execution_runtime", execution)
    monkeypatch.setattr(providers, "get_typesafe_client", typesafe)
    monkeypatch.setattr(
        providers,
        "get_analysis_workspace_service",
        analysis,
    )
    with pytest.raises(RuntimeError, match="memory close failed"):
        await providers.close_vestry_runtime()
    assert calls == ["memory", "execution", "typesafe", "analysis"]
