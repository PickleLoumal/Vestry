"""Connection ownership regressions independent of the ledger or a live server."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from starlette.websockets import WebSocketDisconnect

import vestry.presentation.routers.agents as agents
from vestry.runtime.chat_turn_control import ChatTurnControlError
from vestry.runtime.session_actor import SessionManagerClosedError, SessionSubscriber


async def _run_connection(
    websocket,
    actor_handle,
    subscriber,
    *,
    session_id,
    actor,
    after_seq,
    subscribe_request_id,
    analysis_service,
    workspace_service,
    ready,
):
    from vestry.presentation.schemas.ws import SubscribeRequestModel
    from vestry.runtime.session_actor import SessionSubscriber

    await agents._run_ws_connection(
        websocket,
        actor_handle,
        subscriber or SessionSubscriber(),
        first_request=SubscribeRequestModel.model_validate(
            {
                "id": subscribe_request_id,
                "method": "vestry/subscribe",
                "params": {"sessionId": session_id, "afterSeq": after_seq},
            }
        ),
        actor=actor,
        analysis_service=analysis_service,
        workspace_service=workspace_service,
        bootstrap_ready=ready,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", ["bootstrap", "response"])
async def test_delivery_disconnect_cancels_blocked_receive_and_other_sender(
    monkeypatch, lane
):
    receiving = asyncio.Event()
    cancelled = set()

    async def sender(name):
        try:
            await receiving.wait()
            if name == lane:
                raise WebSocketDisconnect(1006)
            await asyncio.Event().wait()
        finally:
            cancelled.add(name)

    async def receive():
        try:
            receiving.set()
            await asyncio.Event().wait()
        finally:
            cancelled.add("receive")

    monkeypatch.setattr(
        agents, "_bootstrap_ws_send_loop", lambda *_a, **_kw: sender("bootstrap")
    )
    monkeypatch.setattr(
        agents, "_ws_response_send_loop", lambda *_a, **_kw: sender("response")
    )
    await asyncio.wait_for(
        _run_connection(
            SimpleNamespace(receive_text=receive),
            None,
            None,
            session_id="session",
            actor="actor",
            after_seq=0,
            subscribe_request_id="sub",
            analysis_service=None,
            workspace_service=None,
            ready=asyncio.Event(),
        ),
        1,
    )
    assert cancelled == {"bootstrap", "response", "receive"}


@pytest.mark.asyncio
async def test_bootstrap_rejection_return_cancels_idle_connection(monkeypatch):
    receiving = asyncio.Event()
    stopped = asyncio.Event()

    async def bootstrap(*_args, **kwargs):
        await receiving.wait()
        kwargs["ready"].set()
        # _bootstrap_ws_send_loop returns after sending its rejection and close.

    async def receive():
        try:
            receiving.set()
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(agents, "_bootstrap_ws_send_loop", bootstrap)
    await asyncio.wait_for(
        _run_connection(
            SimpleNamespace(receive_text=receive),
            None,
            SessionSubscriber(),
            session_id="session",
            actor="actor",
            after_seq=0,
            subscribe_request_id="sub",
            analysis_service=None,
            workspace_service=None,
            ready=asyncio.Event(),
        ),
        1,
    )
    assert stopped.is_set()


@pytest.mark.asyncio
async def test_history_failure_belongs_to_connection_and_cancels_receive(monkeypatch):
    stopped = asyncio.Event()
    first = True
    failure = ValueError("history projection failed")

    async def receive():
        nonlocal first
        if first:
            first = False
            return (
                '{"id":"page","method":"thread/turns/list",'
                '"params":{"threadId":"session"}}'
            )
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async def bootstrap(*_args, **kwargs):
        kwargs["ready"].set()
        await asyncio.Event().wait()

    monkeypatch.setattr(agents, "_bootstrap_ws_send_loop", bootstrap)
    monkeypatch.setattr(agents, "_process_ws_request", AsyncMock(side_effect=failure))
    with pytest.raises(ExceptionGroup) as raised:
        await asyncio.wait_for(
            _run_connection(
                SimpleNamespace(receive_text=receive),
                None,
                SessionSubscriber(),
                session_id="session",
                actor="actor",
                after_seq=0,
                subscribe_request_id="sub",
                analysis_service=None,
                workspace_service=None,
                ready=asyncio.Event(),
            ),
            1,
        )
    assert failure in raised.value.exceptions
    assert stopped.is_set()


@pytest.mark.asyncio
async def test_external_cancel_joins_every_lane(monkeypatch):
    started = set()
    stopped = set()

    async def block(name):
        started.add(name)
        try:
            await asyncio.Event().wait()
        finally:
            stopped.add(name)

    monkeypatch.setattr(
        agents, "_bootstrap_ws_send_loop", lambda *_a, **_kw: block("bootstrap")
    )
    monkeypatch.setattr(
        agents, "_ws_response_send_loop", lambda *_a, **_kw: block("response")
    )
    task = asyncio.create_task(
        _run_connection(
            SimpleNamespace(receive_text=lambda: block("receive")),
            None,
            None,
            session_id="session",
            actor="actor",
            after_seq=0,
            subscribe_request_id="sub",
            analysis_service=None,
            workspace_service=None,
            ready=asyncio.Event(),
        )
    )
    while len(started) < 3:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped == started


@pytest.mark.asyncio
async def test_writer_serializes_send_and_close():
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    calls = []

    async def send(message):
        calls.append(("start", message))
        if message == 1:
            first_started.set()
            await release_first.wait()
        calls.append(("end", message))

    async def close(*, code):
        calls.append(("close", code))

    writer = agents._WebSocketWriter(SimpleNamespace(send_json=send, close=close))
    first = asyncio.create_task(writer.send_json(1))
    await first_started.wait()
    second = asyncio.create_task(writer.send_json(2))
    closing = asyncio.create_task(writer.close(code=1011))
    await asyncio.sleep(0)
    assert calls == [("start", 1)]
    release_first.set()
    await asyncio.gather(first, second, closing)
    assert calls == [
        ("start", 1),
        ("end", 1),
        ("start", 2),
        ("end", 2),
        ("close", 1011),
    ]


@pytest.mark.asyncio
async def test_peer_disconnect_during_bootstrap_is_not_a_bootstrap_failure(monkeypatch):
    disconnected = WebSocketDisconnect(1001)
    socket = SimpleNamespace(send_json=AsyncMock(), close=AsyncMock())
    actor = SimpleNamespace(replay_snapshot=AsyncMock(side_effect=disconnected))
    ready = asyncio.Event()
    logger = Mock()
    monkeypatch.setattr(agents, "logger", logger)
    with pytest.raises(WebSocketDisconnect):
        await agents._bootstrap_ws_send_loop(
            socket,
            actor,
            None,
            session_id="session",
            analysis_service=None,
            actor="actor",
            after_seq=0,
            subscribe_request_id="sub",
            ready=ready,
        )
    assert logger.mock_calls == []
    socket.send_json.assert_not_awaited()
    assert ready.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["disconnect", "rejected"])
async def test_endpoint_releases_subscriber_when_sender_ends_but_peer_stays_idle(
    monkeypatch, outcome
):
    receiving = asyncio.Event()
    receive_cancelled = asyncio.Event()

    class Socket:
        first = True

        async def accept(self, **_kwargs):
            pass

        async def receive_text(self):
            if self.first:
                self.first = False
                return (
                    '{"id":"sub","method":"vestry/subscribe",'
                    '"params":{"sessionId":"session"}}'
                )
            try:
                receiving.set()
                await asyncio.Event().wait()
            finally:
                receive_cancelled.set()

    async def bootstrap(*_args, **kwargs):
        await receiving.wait()
        if outcome == "disconnect":
            raise WebSocketDisconnect(1006)
        kwargs["ready"].set()
        # The structured rejection has already closed the server's send side.

    subscriber = SessionSubscriber()
    actor = SimpleNamespace(attach=Mock(return_value=subscriber), detach=Mock())
    monkeypatch.setattr(agents, "_accepted_ws_subprotocol", lambda _ws: "vestry.v2")
    monkeypatch.setattr(agents, "_has_bearer_subprotocol", lambda _ws: False)
    monkeypatch.setattr(agents, "_ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        agents, "_authorize_ws", AsyncMock(return_value=(True, "actor"))
    )
    monkeypatch.setattr(
        agents,
        "get_session_manager",
        lambda: SimpleNamespace(get_or_create=AsyncMock(return_value=actor)),
    )
    monkeypatch.setattr(agents, "_bootstrap_ws_send_loop", bootstrap)
    await asyncio.wait_for(
        agents.agents_ws(Socket(), analysis_service=None, workspace_service=None), 1
    )
    assert receive_cancelled.is_set()
    actor.detach.assert_called_once_with(subscriber)


@pytest.mark.asyncio
async def test_writer_terminal_close_prevents_a_queued_sender_from_writing():
    closing = asyncio.Event()
    finish = asyncio.Event()
    sent = AsyncMock()

    async def close(*, code):
        assert code == 1011
        closing.set()
        await finish.wait()

    writer = agents._WebSocketWriter(SimpleNamespace(send_json=sent, close=close))
    closing_task = asyncio.create_task(writer.close(code=1011))
    await closing.wait()
    send_task = asyncio.create_task(writer.send_json({"id": "late"}))
    finish.set()
    await closing_task
    with pytest.raises(WebSocketDisconnect):
        await send_task
    sent.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["first_frame", "attach_session"])
async def test_silent_bootstrap_peer_or_attach_releases_the_server_wait(
    monkeypatch, stage
):
    async def blocked(*_args, **_kwargs):
        await asyncio.Event().wait()

    socket = SimpleNamespace(
        headers={},
        accept=AsyncMock(),
        send_json=AsyncMock(),
        close=AsyncMock(),
        receive_text=blocked
        if stage == "first_frame"
        else AsyncMock(
            return_value='{"id":"sub","method":"vestry/subscribe","params":{"sessionId":"s1"}}'
        ),
    )
    monkeypatch.setattr(agents, "WS_HANDSHAKE_TIMEOUT_SECONDS", 0)
    monkeypatch.setattr(agents, "_ws_origin_allowed", lambda _: True)
    monkeypatch.setattr(
        agents, "_authorize_ws", AsyncMock(return_value=(True, "owner"))
    )
    monkeypatch.setattr(
        agents, "get_session_manager", lambda: SimpleNamespace(get_or_create=blocked)
    )
    logger = Mock()
    monkeypatch.setattr(agents, "logger", logger)
    await asyncio.wait_for(
        agents.agents_ws(socket, analysis_service=None, workspace_service=None), 1
    )
    logger.error.assert_not_called()
    if stage == "first_frame":
        socket.close.assert_awaited_once_with(code=1008)
        socket.send_json.assert_not_awaited()
    else:
        socket.close.assert_awaited_once_with(code=1011)
        assert socket.send_json.await_args.args[0]["error"]["data"] == {
            "code": "CHAT_BOOTSTRAP_FAILED",
            "retryable": True,
            "stage": stage,
            "failure_type": "TimeoutError",
        }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "manager,retryable",
    [
        (None, True),
        (
            SimpleNamespace(
                get_or_create=AsyncMock(side_effect=SessionManagerClosedError())
            ),
            True,
        ),
        (
            SimpleNamespace(
                get_or_create=AsyncMock(
                    side_effect=ChatTurnControlError("ACCOUNT_RESETTING", "reset")
                )
            ),
            True,
        ),
        (
            SimpleNamespace(
                get_or_create=AsyncMock(side_effect=ValueError("invalid session"))
            ),
            False,
        ),
    ],
)
async def test_subscription_failure_before_attach_uses_session_diagnostics(
    monkeypatch, manager, retryable
):
    socket = SimpleNamespace(
        headers={},
        accept=AsyncMock(),
        receive_text=AsyncMock(
            return_value='{"id":"sub","method":"vestry/subscribe","params":{"sessionId":"s1"}}'
        ),
        send_json=AsyncMock(),
        close=AsyncMock(),
    )
    monkeypatch.setattr(agents, "_ws_origin_allowed", lambda _: True)
    monkeypatch.setattr(
        agents, "_authorize_ws", AsyncMock(return_value=(True, "actor"))
    )
    monkeypatch.setattr(agents, "get_session_manager", lambda: manager)
    logger = Mock()
    monkeypatch.setattr(agents, "logger", logger)

    await agents.agents_ws(socket, analysis_service=None, workspace_service=None)

    record = logger.info if retryable else logger.error
    record.assert_called_once()
    assert logger.error.call_count == int(not retryable)
    assert record.call_args.args == ("ws_session_bootstrap_failed",)
    assert record.call_args.kwargs["session_id"] == "s1"
    assert record.call_args.kwargs["request_id"] == "sub"
    assert isinstance(record.call_args.kwargs["exc_info"], Exception)
    response = socket.send_json.await_args.args[0]
    assert response["id"] == "sub"
    assert response["error"]["data"] == {
        "code": "CHAT_BOOTSTRAP_FAILED",
        "retryable": retryable,
        "stage": "attach_session",
        "failure_type": type(record.call_args.kwargs["exc_info"]).__name__,
    }
    socket.close.assert_awaited_once_with(code=1011 if retryable else 4400)


def _receive_testclient_frame(session):
    # TestClient.receive() has no deadline. Bound its underlying ASGI channel so
    # a missing application close is an assertion failure rather than a hang.
    async def receive():
        async with asyncio.timeout(1):
            return await session._send_rx.receive()

    return session.portal.call(receive)


@pytest.mark.parametrize("lane", ["bootstrap", "response", "history"])
def test_starlette_connection_emits_1011_for_post_ready_failure(monkeypatch, lane):
    from starlette.applications import Starlette
    from starlette.routing import WebSocketRoute
    from starlette.testclient import TestClient

    failure = ValueError(f"{lane} failed after readiness")
    ready = asyncio.Event()
    subscriber = SessionSubscriber()
    actor = SimpleNamespace(attach=Mock(return_value=subscriber), detach=Mock())
    error_log = Mock()

    async def bootstrap(writer, *_args, **kwargs):
        await writer.send_json({"id": "sub", "result": {}})
        kwargs["ready"].set()
        ready.set()
        if lane == "bootstrap":
            raise failure
        await asyncio.Event().wait()

    async def response(*_args):
        await ready.wait()
        if lane == "response":
            raise failure
        await asyncio.Event().wait()

    async def endpoint(websocket):
        await agents.agents_ws(websocket, analysis_service=None, workspace_service=None)

    monkeypatch.setattr(agents, "_accepted_ws_subprotocol", lambda _ws: None)
    monkeypatch.setattr(agents, "_has_bearer_subprotocol", lambda _ws: False)
    monkeypatch.setattr(agents, "_ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        agents, "_authorize_ws", AsyncMock(return_value=(True, "actor"))
    )
    monkeypatch.setattr(
        agents,
        "get_session_manager",
        lambda: SimpleNamespace(get_or_create=AsyncMock(return_value=actor)),
    )
    monkeypatch.setattr(agents, "_bootstrap_ws_send_loop", bootstrap)
    monkeypatch.setattr(agents, "_ws_response_send_loop", response)
    monkeypatch.setattr(agents, "_process_ws_request", AsyncMock(side_effect=failure))
    monkeypatch.setattr(agents.logger, "error", error_log)

    with (
        TestClient(Starlette(routes=[WebSocketRoute("/ws", endpoint)])) as client,
        client.websocket_connect("/ws") as session,
    ):
        session.send_json(
            {
                "id": "sub",
                "method": "vestry/subscribe",
                "params": {"sessionId": "session"},
            }
        )
        assert session.receive_json() == {"id": "sub", "result": {}}
        if lane == "history":
            session.send_json(
                {
                    "id": "page",
                    "method": "thread/turns/list",
                    "params": {"threadId": "session"},
                }
            )
        assert _receive_testclient_frame(session) == {
            "type": "websocket.close",
            "code": 1011,
            "reason": "",
        }
    actor.detach.assert_called_once_with(subscriber)
    original = error_log.call_args.kwargs["exc_info"]
    assert isinstance(original, ExceptionGroup)
    assert failure in original.exceptions


def test_starlette_endpoint_return_does_not_send_a_close_frame():
    from starlette.applications import Starlette
    from starlette.routing import WebSocketRoute
    from starlette.testclient import TestClient

    async def endpoint(websocket):
        await websocket.accept()
        # ASGI application return is not an application websocket.close frame.

    with (
        TestClient(Starlette(routes=[WebSocketRoute("/ws", endpoint)])) as client,
        client.websocket_connect("/ws") as session,
        pytest.raises(TimeoutError),
    ):
        _receive_testclient_frame(session)
