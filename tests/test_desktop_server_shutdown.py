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


async def test_cleanup_child_cancellation_does_not_swallow_shutdown_deadline(
    monkeypatch,
):
    import asyncio
    import time

    from vestry.desktop.lifecycle import admission
    from vestry.presentation.app import create_app

    app = create_app()
    task = asyncio.create_task(asyncio.Event().wait())
    app.state.automation_scheduler_task = task
    monkeypatch.setattr(admission, "deadline", time.monotonic() + 3.05)
    monkeypatch.setattr(admission, "shutdown_failed", False)
    shutdown = next(h for h in app.router.on_shutdown if h.__name__ == "shutdown_event")
    await asyncio.wait_for(shutdown(), timeout=1)
    assert task.cancelled()
    assert admission.shutdown_failed


def test_ready_announcement_means_the_listener_accepts_requests(tmp_path):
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
DesktopServer(uvicorn.Config(app, host="127.0.0.1", port=int(os.environ["VESTRY_DESKTOP_API_PORT"]), log_level="error")).run()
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
