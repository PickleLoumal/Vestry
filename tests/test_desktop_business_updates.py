from __future__ import annotations

import asyncio
import time

import pytest

from vestry.desktop.business_updates import (
    BusinessUpdateAdmissionMiddleware,
    UpdateAdmission,
)


def scope(path="/_desktop/business-update/prepare", token="secret", method="POST"):
    return {
        "type": "http",
        "path": path,
        "method": method,
        "headers": [(b"x-vestry-update-token", token.encode())],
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
async def test_requires_electron_secret_and_rejects_new_work_after_idle_drain():
    gate = UpdateAdmission()
    middleware = BusinessUpdateAdmissionMiddleware(
        ordinary_app, runtime_app=None, token="secret", gate=gate, busy=lambda: False
    )
    assert await invoke(middleware, scope(token="wrong")) == 403
    assert await invoke(middleware, scope(method="GET")) == 405
    assert not gate.draining
    assert await invoke(middleware) == 200
    assert gate.draining
    assert await invoke(middleware, scope(path="/memory/knowledge/rebuild")) == 503
    assert await invoke(middleware, scope(path="/ready")) == 200
    assert (
        await invoke(
            middleware, scope(path="/_desktop/business-update/cancel", token="wrong")
        )
        == 403
    )
    assert gate.draining
    assert (
        await invoke(middleware, scope(path="/_desktop/business-update/cancel")) == 200
    )
    assert not gate.draining
    assert await invoke(middleware) == 200
    gate.deadline = time.monotonic() - 1
    assert await invoke(middleware, scope(path="/accounts")) == 200


@pytest.mark.asyncio
async def test_busy_owner_does_not_cancel_or_freeze_current_work():
    gate = UpdateAdmission()
    middleware = BusinessUpdateAdmissionMiddleware(
        ordinary_app, runtime_app=None, token="secret", gate=gate, busy=lambda: True
    )
    assert await invoke(middleware) == 409
    assert not gate.draining
    with gate.background_activity() as admitted:
        assert admitted
        assert await invoke(middleware) == 409
    assert gate.active == 0


@pytest.mark.asyncio
async def test_stream_is_busy_until_the_last_response_byte():
    gate = UpdateAdmission()
    started, finish = asyncio.Event(), asyncio.Event()

    async def stream(_scope, _receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        started.set()
        await finish.wait()
        await send({"type": "http.response.body", "body": b"done"})

    middleware = BusinessUpdateAdmissionMiddleware(
        stream, runtime_app=None, token="secret", gate=gate, busy=lambda: False
    )
    work = asyncio.create_task(invoke(middleware, scope(path="/transactions")))
    await started.wait()
    assert await invoke(middleware) == 409
    assert not work.done()
    finish.set()
    await work
    assert await invoke(middleware) == 200


@pytest.mark.asyncio
async def test_idle_websocket_cannot_submit_a_late_turn_after_drain():
    gate = UpdateAdmission()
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

    middleware = BusinessUpdateAdmissionMiddleware(
        app, runtime_app=None, token="secret", gate=gate, busy=lambda: False
    )
    socket = asyncio.create_task(
        middleware({"type": "websocket", "path": "/agents/ws"}, receive, send)
    )
    await waiting.wait()
    assert await invoke(middleware) == 200
    arrival.set()
    await socket
    assert accepted == []
    assert sent == [{"type": "websocket.close", "code": 1012}]
    assert gate.active == 0


@pytest.mark.asyncio
async def test_background_suggestions_wait_for_idle_and_pause_generation(monkeypatch):
    from types import SimpleNamespace

    import vestry.desktop.business_updates as updates
    from vestry.application.services.chat_suggestions import ChatSuggestionService

    gate = UpdateAdmission()
    monkeypatch.setattr(updates, "admission", gate)
    entered, finish = asyncio.Event(), asyncio.Event()
    calls = []

    async def run_once():
        calls.append(True)
        entered.set()
        await finish.wait()
        return False

    service = SimpleNamespace(_wake=asyncio.Event(), run_once=run_once)
    task = asyncio.create_task(ChatSuggestionService.run_forever(service))
    middleware = BusinessUpdateAdmissionMiddleware(
        ordinary_app, runtime_app=None, token="secret", gate=gate, busy=lambda: False
    )
    try:
        await entered.wait()
        assert await invoke(middleware) == 409
        assert not task.done()
        finish.set()
        while gate.active:
            await asyncio.sleep(0)
        assert await invoke(middleware) == 200
        service._wake.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert len(calls) == 1
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
