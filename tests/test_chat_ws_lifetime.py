from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.presentation.routers import agents
from vestry.presentation.schemas.ws import SubscribeRequestModel
from vestry.runtime.chat_turn_control import ChatReplaySnapshot
from vestry.runtime.session_actor import (
    SessionActor,
    SessionSubscriber,
    SessionSubscriberClosed,
    ThreadForkOp,
)


class Socket:
    def __init__(self, *, blocked=False, after_seq=0):
        self.first = True
        self.blocked = blocked
        self.ready = asyncio.Event()
        self.sending = asyncio.Event()
        self.receiving = asyncio.Event()
        self.closed = []
        self.sent = []
        self.incoming = asyncio.Queue()
        self.after_seq = after_seq

    async def accept(self, **_kwargs):
        pass

    async def receive_text(self):
        if self.first:
            self.first = False
            return json.dumps(
                {
                    "id": "subscribe",
                    "method": "vestry/subscribe",
                    "params": {"sessionId": "thread", "afterSeq": self.after_seq},
                }
            )
        self.receiving.set()
        return json.dumps(await self.incoming.get())

    async def send_json(self, message):
        self.sent.append(message)
        if message.get("id") == "subscribe":
            self.ready.set()
        if message.get("method") == "probe" or message.get("id") == "response":
            self.sending.set()
            if self.blocked:
                await asyncio.Future()
            raise ConnectionError("peer stopped receiving")

    async def close(self, *, code):
        self.closed.append(code)


async def connect(monkeypatch, socket, actor=None):
    if actor is None:
        actor = SessionActor(
            "thread", owner_user_id="owner", coordinator=object(), event_store=object()
        )
        actor.replay_snapshot = AsyncMock(
            return_value=ChatReplaySnapshot(
                through_sequence=0,
                visible_turn_ids=(),
                active_turn_id=None,
                before_sequence=None,
                has_more=False,
            )
        )

        async def pages(**_kwargs):
            if False:
                yield ()

        actor.fetch_replay_pages = pages
    monkeypatch.setattr(agents, "_accepted_ws_subprotocol", lambda _ws: "vestry.v2")
    monkeypatch.setattr(agents, "_has_bearer_subprotocol", lambda _ws: False)
    monkeypatch.setattr(agents, "_ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        agents, "_authorize_ws", AsyncMock(return_value=(True, "owner"))
    )
    monkeypatch.setattr(
        agents,
        "get_session_manager",
        lambda: SimpleNamespace(get_or_create=AsyncMock(return_value=actor)),
    )
    route = asyncio.create_task(
        agents.agents_ws(
            socket,
            analysis_service=SimpleNamespace(
                get_turn_sidecars=AsyncMock(return_value=[])
            ),
            workspace_service=None,
        )
    )
    await asyncio.wait_for(socket.ready.wait(), 1)
    await asyncio.wait_for(socket.receiving.wait(), 1)
    (subscriber,) = actor._subscribers
    return actor, subscriber, route


@pytest.mark.asyncio
@pytest.mark.parametrize("lane", ["notification", "response"])
async def test_sender_failure_closes_receive_and_detaches_without_new_request(
    monkeypatch, lane
):
    socket = Socket()
    actor, subscriber, route = await connect(monkeypatch, socket)
    try:
        subscriber.put(
            {"id": "response", "result": {}}
            if lane == "response"
            else {"method": "probe", "params": {}}
        )
        await asyncio.wait_for(socket.sending.wait(), 1)
        done, _ = await asyncio.wait({route}, timeout=0.1)
        assert route in done, "failed sender left receive alive and subscriber attached"
        await route
        assert actor.subscriber_count == 0
        assert not actor.closed
    finally:
        route.cancel()
        await asyncio.gather(route, return_exceptions=True)


@pytest.mark.parametrize("lane", ["responses", "interrupts"])
def test_response_lane_and_waiting_interrupt_receipts_are_bounded(lane):
    subscriber = SessionSubscriber()
    with pytest.raises(SessionSubscriberClosed, match="capacity"):
        for request_id in range(1000):
            if lane == "responses":
                subscriber.put({"id": request_id, "result": {}})
            else:
                subscriber.register_interrupt("turn", request_id)
    assert subscriber.closed.is_set()
    assert subscriber.close_code == 1013
    assert subscriber.responses.qsize() <= subscriber.responses.maxsize
    assert subscriber.pending_interrupts == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("disconnect", ["sender_failure", "caller_cancel"])
async def test_connection_cleanup_does_not_cancel_an_actor_owned_submission(
    monkeypatch, disconnect
):
    socket = Socket()
    actor, subscriber, route = await connect(monkeypatch, socket)
    committed, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def dispatch(_op):
        committed.set()
        await release.wait()
        completed.set()
        return {}

    actor._dispatch = dispatch
    actor._loop_task = asyncio.create_task(actor._submission_loop())

    async def execute(handle, _request, **_kwargs):
        receipt = await handle.submit(
            ThreadForkOp(
                kind="thread/fork", actor="owner", new_thread_id="fork", metadata={}
            )
        )
        return agents._WsExecution(receipt.result)

    monkeypatch.setattr(agents, "_execute_ws_request", execute)
    try:
        socket.incoming.put_nowait(
            {
                "id": "mutation",
                "method": "thread/fork",
                "params": {"threadId": "thread"},
            }
        )
        await asyncio.wait_for(committed.wait(), 1)
        if disconnect == "sender_failure":
            subscriber.put({"id": "response", "result": {}})
            await asyncio.wait_for(route, 1)
        else:
            route.cancel()
            with pytest.raises(asyncio.CancelledError):
                await route
        assert actor.subscriber_count == 0
        assert not actor._loop_task.done()
        release.set()
        await asyncio.wait_for(completed.wait(), 1)
        assert not actor.closed
    finally:
        route.cancel()
        actor._loop_task.cancel()
        await asyncio.gather(route, actor._loop_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_overflow_reconnect_replays_canonical_history_from_last_sequence(
    monkeypatch,
):
    from tests.test_chat_turn_history_paging import populated_control
    from vestry.runtime.chat_protocol import protocol_record_notification

    control = populated_control(0)
    actor = SessionActor(
        "thread",
        owner_user_id="owner",
        coordinator=object(),
        event_store=object(),
        turn_control=control,
    )
    socket = Socket(blocked=True)
    _, subscriber, route = await connect(monkeypatch, socket, actor)
    resumed = None
    try:
        actor._broadcast({"method": "probe", "params": {}})
        await asyncio.wait_for(socket.sending.wait(), 1)
        # This committed source remains independent of the saturated delivery lane.
        control._protocol_records = populated_control(70)._protocol_records
        for sequence, record in control._protocol_records[("owner", "thread")].items():
            actor._broadcast(
                {
                    "type": "protocol_record",
                    "seq": sequence,
                    "data": protocol_record_notification(record),
                }
            )
        await asyncio.wait_for(route, 1)
        assert socket.closed == [1013]
        assert subscriber.closed.is_set()
        resumed_socket = Socket(after_seq=5)
        _, _, resumed = await connect(monkeypatch, resumed_socket, actor)
        completed_items = [
            message["params"]["item"]["id"]
            for message in resumed_socket.sent
            if message.get("method") == "item/completed"
        ]
        assert len(completed_items) == len(set(completed_items)) == 69
        assert "turn-000-text" not in completed_items
        assert "turn-069-text" in completed_items
        assert any(
            message.get("method") == "vestry/replay/completed"
            and message["params"]["seq"] == 350
            for message in resumed_socket.sent
        )
    finally:
        route.cancel()
        if resumed is not None:
            resumed.cancel()
        await asyncio.gather(
            route, *([resumed] if resumed else []), return_exceptions=True
        )


@pytest.mark.asyncio
async def test_slow_connection_is_bounded_and_closed_for_canonical_replay(monkeypatch):
    socket = Socket(blocked=True)
    actor, subscriber, route = await connect(monkeypatch, socket)
    try:
        actor._broadcast({"method": "probe", "params": {}})
        await asyncio.wait_for(socket.sending.wait(), 1)
        for sequence in range(1000):
            actor._broadcast(
                {
                    "type": "protocol_record",
                    "seq": sequence + 1,
                    "data": {"method": "item/started", "params": {}},
                }
            )
        assert subscriber.queue.qsize() < 1000, "unbounded slow subscriber backlog"
        done, _ = await asyncio.wait({route}, timeout=0.1)
        assert route in done
        await route
        assert actor.subscriber_count == 0
        assert socket.closed == [1013]
        assert not actor.closed
    finally:
        route.cancel()
        await asyncio.gather(route, return_exceptions=True)


def request(request_id, method):
    params = {"threadId": "thread"}
    if method == "turn/start":
        params["input"] = [{"type": "text", "text": "Continue"}]
    elif method == "turn/interrupt":
        params["turnId"] = "active"
    return {"id": request_id, "method": method, "params": params}


def start_dispatcher(socket, subscriber):
    socket.first = False
    return asyncio.create_task(
        agents._run_ws_connection(
            socket,
            object(),
            subscriber,
            first_request=SubscribeRequestModel.model_validate(
                {
                    "id": "subscribe",
                    "method": "vestry/subscribe",
                    "params": {"sessionId": "thread"},
                }
            ),
            actor="owner",
            analysis_service=None,
            workspace_service=None,
            bootstrap_ready=asyncio.Event(),
        )
    )


@pytest.mark.asyncio
async def test_stop_bypasses_queued_mutations_before_replay_and_mutations_stay_ordered(
    monkeypatch,
):
    release_replay, stop = asyncio.Event(), asyncio.Event()
    first_started, release_first, second_finished = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    entered = []

    async def bootstrap(*_args, ready, **_kwargs):
        await release_replay.wait()
        ready.set()
        await asyncio.Future()

    async def process(_actor, _subscriber, request, **_kwargs):
        entered.append(request.id)
        if request.id == "stop":
            stop.set()
        elif request.id == "first":
            first_started.set()
            await release_first.wait()
        else:
            second_finished.set()

    monkeypatch.setattr(agents, "_bootstrap_ws_send_loop", bootstrap)
    monkeypatch.setattr(agents, "_process_ws_request", process)
    socket = Socket()
    for identity, method in (
        ("first", "turn/start"),
        ("second", "turn/start"),
        ("stop", "turn/interrupt"),
    ):
        socket.incoming.put_nowait(request(identity, method))
    route = start_dispatcher(socket, SessionSubscriber())
    try:
        await asyncio.wait_for(stop.wait(), 1)
        assert entered == ["stop"]
        release_replay.set()
        await asyncio.wait_for(first_started.wait(), 1)
        assert not second_finished.is_set()
        release_first.set()
        await asyncio.wait_for(second_finished.wait(), 1)
        assert entered == ["stop", "first", "second"]
    finally:
        route.cancel()
        await asyncio.gather(route, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["thread/turns/list", "turn/start"])
async def test_request_flood_is_bounded_rejected_and_does_not_block_stop(
    monkeypatch, method
):
    started, stopped, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
    entered = []

    async def bootstrap(*_args, ready, **_kwargs):
        ready.set()
        await asyncio.Future()

    async def process(_actor, _subscriber, value, **_kwargs):
        if value.method == "turn/interrupt":
            stopped.set()
            return
        entered.append(value.id)
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(agents, "_bootstrap_ws_send_loop", bootstrap)
    monkeypatch.setattr(agents, "_process_ws_request", process)
    socket, subscriber = Socket(), SessionSubscriber()
    route = start_dispatcher(socket, subscriber)
    try:
        socket.incoming.put_nowait(request("first", method))
        await asyncio.wait_for(started.wait(), 1)
        for number in range(80):
            socket.incoming.put_nowait(request(number, method))
        socket.incoming.put_nowait(request("stop", "turn/interrupt"))
        await asyncio.wait_for(stopped.wait(), 1)
        # One worker per lane; capacity limits queued work before any DB result.
        assert entered == ["first"]
        # Let the independent response worker publish all correlated rejections.
        while subscriber.responses.qsize():
            await asyncio.sleep(0)
        rejected = {
            item["id"]
            for item in socket.sent
            if item.get("error", {}).get("data", {}).get("code")
            == "CHAT_REQUEST_QUEUE_FULL"
        }
        assert rejected == set(range(agents._WS_REQUEST_QUEUE_MAXSIZE, 80))
        assert socket.closed == []
    finally:
        route.cancel()
        await asyncio.gather(route, return_exceptions=True)
    assert cancelled.is_set()
