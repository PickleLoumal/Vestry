from __future__ import annotations

import asyncio
import time

import pytest

from vestry.desktop.lifecycle import RuntimeAdmission, RuntimeAdmissionMiddleware


def scope(
    path="/_desktop/lifecycle/shutdown", token="secret", method="POST", budget="25000"
):
    return {
        "type": "http",
        "path": path,
        "method": method,
        "headers": [
            (b"x-vestry-startup-token", token.encode()),
            (b"x-vestry-deadline-ms", budget.encode()),
        ],
    }


async def invoke(middleware, request=None):
    messages = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        messages.append(message)

    await middleware(request or scope(), receive, send)
    return messages[0]["status"]


async def ordinary_app(_scope, _receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


@pytest.mark.asyncio
async def test_authenticated_shutdown_does_not_wait_for_global_idle():
    gate = RuntimeAdmission()
    middleware = RuntimeAdmissionMiddleware(ordinary_app, token="secret", gate=gate)
    assert await invoke(middleware, scope(token="wrong")) == 403
    assert await invoke(middleware, scope(method="GET")) == 405
    assert not gate.draining
    with gate.background_activity() as admitted:
        assert admitted
        assert await invoke(middleware) == 200
    assert gate.draining
    assert await invoke(middleware, scope(path="/transactions")) == 503
    assert await invoke(middleware, scope(path="/ready")) == 200
    with gate.background_activity() as admitted:
        assert not admitted
    previous = gate.deadline
    assert await invoke(middleware) == 200
    assert gate.deadline == previous  # repeated Quit cannot extend the deadline
    gate.deadline = time.monotonic() - 1
    assert await invoke(middleware, scope(path="/accounts")) == 503


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", ["nan", "inf", "-1", "0", "oops"])
async def test_invalid_shutdown_budget_does_not_change_admission(budget):
    gate = RuntimeAdmission()
    middleware = RuntimeAdmissionMiddleware(ordinary_app, token="secret", gate=gate)
    assert await invoke(middleware, scope(budget=budget)) == 400
    assert not gate.draining


@pytest.mark.asyncio
async def test_existing_stream_survives_notification_for_uvicorn_to_drain():
    gate = RuntimeAdmission()
    started, finish = asyncio.Event(), asyncio.Event()

    async def stream(_scope, _receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        started.set()
        await finish.wait()
        await send({"type": "http.response.body", "body": b"done"})

    middleware = RuntimeAdmissionMiddleware(stream, token="secret", gate=gate)
    work = asyncio.create_task(invoke(middleware, scope(path="/transactions")))
    await started.wait()
    assert await invoke(middleware) == 200
    assert not work.done()
    finish.set()
    await work


@pytest.mark.asyncio
async def test_idle_websocket_cannot_submit_a_late_turn_after_shutdown():
    gate = RuntimeAdmission()
    waiting, arrival = asyncio.Event(), asyncio.Event()
    sent, accepted = [], []

    async def receive():
        waiting.set()
        await arrival.wait()
        return {"type": "websocket.receive", "text": "start turn"}

    async def app(_scope, receive, _send):
        message = await receive()
        if message["type"] == "websocket.receive":
            accepted.append(message)

    async def send(message):
        sent.append(message)

    middleware = RuntimeAdmissionMiddleware(app, token="secret", gate=gate)
    socket = asyncio.create_task(
        middleware({"type": "websocket", "path": "/agents/ws"}, receive, send)
    )
    await waiting.wait()
    assert await invoke(middleware) == 200
    arrival.set()
    await socket
    assert accepted == []
    assert sent == [{"type": "websocket.close", "code": 1012}]


def test_signals_establish_shutdown_budget_when_http_is_unavailable(monkeypatch):
    import signal

    import uvicorn

    from vestry.desktop import lifecycle
    from vestry.desktop.server import DesktopServer

    gate = RuntimeAdmission()
    monkeypatch.setattr(lifecycle, "admission", gate)
    monkeypatch.setenv("VESTRY_DESKTOP_LIFECYCLE", "1")
    server = DesktopServer(uvicorn.Config(ordinary_app))
    DesktopServer.handle_exit(server, signal.SIGTERM, None)
    assert server.should_exit and gate.draining
    previous = gate.deadline
    DesktopServer.handle_exit(server, signal.SIGTERM, None)
    assert gate.deadline == previous
