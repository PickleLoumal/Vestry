"""Turn paging retains the complete archive without delaying live admission."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from tests.test_chat_history_compact_replay import record
from vestry.presentation.routers.agents import (
    _bootstrap_ws_send_loop,
    _execute_ws_request,
)
from vestry.presentation.schemas.ws import CLIENT_MESSAGE_ADAPTER
from vestry.runtime.chat_turn_control import InMemoryChatTurnControl
from vestry.runtime.session_actor import SessionSubscriber


def populated_control(count, thread="thread"):
    control = InMemoryChatTurnControl(intent_store=None, event_store=None)
    values = {}
    for i in range(count):
        turn = f"turn-{i:03}"
        for offset, kind, payload in (
            (1, "turn_started", {"turn": {"id": turn, "status": "inProgress"}}),
            (
                2,
                "item_started",
                {"item": {"id": turn + "-text", "type": "agentMessage", "text": ""}},
            ),
            (
                3,
                "item_delta",
                {
                    "itemId": turn + "-text",
                    "method": "item/agentMessage/delta",
                    "delta": turn,
                },
            ),
            (
                4,
                "item_completed",
                {"item": {"id": turn + "-text", "type": "agentMessage", "text": turn}},
            ),
            (5, "turn_completed", {"turn": {"id": turn, "status": "completed"}}),
        ):
            if kind in {"item_started", "item_completed"}:
                payload["atMs"] = 1
            seq = i * 5 + offset
            values[seq] = replace(record(seq, kind, payload, turn), thread_id=thread)
    control._protocol_records[("owner", thread)] = values
    return control


def actor_for(control, thread="thread"):
    async def snapshot(**kwargs):
        return await control.replay_snapshot(thread_id=thread, **kwargs)

    async def pages(after_seq=0, **kwargs):
        async for page in control.history_record_pages(
            thread_id=thread, after_sequence=after_seq, **kwargs
        ):
            yield page

    return SimpleNamespace(
        replay_snapshot=snapshot,
        fetch_replay_pages=pages,
        transient_notifications=lambda: (),
    )


@pytest.mark.asyncio
async def test_keyset_pages_cover_every_turn_once_with_concurrent_new_turn():
    control = populated_control(60)
    cursor = None
    seen = []
    sizes = []
    while True:
        snapshot = await control.replay_snapshot(
            user_id="owner",
            thread_id="thread",
            limit=25,
            before_sequence=cursor,
        )
        sizes.append(len(snapshot.visible_turn_ids))
        page = [
            r
            async for batch in control.history_record_pages(
                user_id="owner",
                thread_id="thread",
                through_sequence=snapshot.through_sequence,
                turn_ids=snapshot.visible_turn_ids,
            )
            for r in batch
        ]
        assert {r.turn_id for r in page} == set(snapshot.visible_turn_ids)
        assert not any(r.record_kind == "item_delta" for r in page)
        seen[0:0] = snapshot.visible_turn_ids
        if len(sizes) == 1:
            # A newly admitted live turn cannot shift an older-page keyset.
            control._protocol_records[("owner", "thread")][301] = record(
                301,
                "turn_started",
                {"turn": {"id": "new", "status": "inProgress"}},
                "new",
            )
        if not snapshot.has_more:
            assert snapshot.before_sequence is None
            break
        cursor = snapshot.before_sequence
    assert sizes == [25, 25, 10]
    assert seen == [f"turn-{i:03}" for i in range(60)]
    empty = await control.replay_snapshot(
        user_id="another", thread_id="thread", limit=25
    )
    assert empty.visible_turn_ids == ()


@pytest.mark.asyncio
async def test_bootstrap_reads_only_tail_before_live_ready_and_supplies_cursor():
    control = populated_control(60)
    actor = actor_for(control)
    transient = {
        "method": "item/agentMessage/delta",
        "params": {
            "threadId": "thread",
            "turnId": "active",
            "itemId": "text",
            "delta": "partial",
            "offset": 0,
        },
    }
    actor.transient_notifications = lambda: (transient,)
    sent = []
    subscriber = SimpleNamespace(queue=asyncio.Queue(), responses=asyncio.Queue())
    ready = asyncio.Event()
    service = SimpleNamespace(get_turn_sidecars=AsyncMock(return_value=[]))
    task = asyncio.create_task(
        _bootstrap_ws_send_loop(
            SimpleNamespace(send_json=AsyncMock(side_effect=sent.append)),
            actor,
            subscriber,
            session_id="thread",
            analysis_service=service,
            actor="owner",
            after_seq=0,
            subscribe_request_id="sub",
            ready=ready,
        )
    )
    try:
        await asyncio.wait_for(ready.wait(), 1)
        replayed = [frame for frame in sent if frame.get("method") == "turn/started"]
        assert len(replayed) == 25
        assert replayed[0]["params"]["turn"]["id"] == "turn-035"
        done = next(
            frame for frame in sent if frame.get("method") == "vestry/replay/completed"
        )
        assert done["params"] == {"seq": 300, "beforeSequence": 176, "hasMore": True}
        assert len(service.get_turn_sidecars.await_args.args[0]) == 25
        assert sent[-1] == {"id": "sub", "result": {}}
        assert sent[-2] == transient
        assert sent.index(done) < sent.index(transient)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_older_page_rpc_returns_snapshots_and_sidecars():
    thread = str(uuid4())
    control = populated_control(60, thread)
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "older",
            "method": "thread/turns/list",
            "params": {"threadId": thread, "beforeSequence": 176, "limit": 25},
        }
    )
    service = SimpleNamespace(
        get_turn_sidecars=AsyncMock(
            return_value=[
                {
                    "id": "turn-010",
                    "feedback_vote": 1,
                    "proposal_groups": [],
                }
            ]
        )
    )
    execution = await _execute_ws_request(
        actor_for(control, thread),
        request,
        actor="owner",
        thread_id=thread,
        analysis_service=service,
    )
    page = execution.result
    assert page["beforeSequence"] == 51
    assert page["hasMore"] is True
    assert page["sessionState"]["feedbackVotes"] == {"turn-010": 1}
    assert len(service.get_turn_sidecars.await_args.args[0]) == 25
    assert execution.post_response_notifications == ()
    turns = [
        notification["params"]["turn"]["id"]
        for notification in page["notifications"]
        if notification["method"] == "turn/started"
    ]
    assert turns == [f"turn-{i:03}" for i in range(10, 35)]


@pytest.mark.parametrize("limit", [0, 101])
def test_wire_rejects_unbounded_history_page(limit):
    with pytest.raises(ValidationError):
        CLIENT_MESSAGE_ADAPTER.validate_python(
            {
                "id": "older",
                "method": "thread/turns/list",
                "params": {"threadId": str(uuid4()), "limit": limit},
            }
        )


@pytest.mark.asyncio
async def test_history_read_does_not_block_interrupt_and_is_cancelled_on_disconnect(
    monkeypatch,
):
    import json
    from unittest.mock import Mock

    from starlette.websockets import WebSocketDisconnect

    from vestry.presentation.routers import agents as module

    started = asyncio.Event()
    interrupted = asyncio.Event()
    cancelled = asyncio.Event()
    thread = str(uuid4())
    messages = iter(
        [
            {
                "id": "sub",
                "method": "vestry/subscribe",
                "params": {"sessionId": thread},
            },
            {
                "id": "page",
                "method": "thread/turns/list",
                "params": {"threadId": thread},
            },
            {
                "id": "stop",
                "method": "turn/interrupt",
                "params": {"threadId": thread, "turnId": "active"},
            },
        ]
    )

    class Socket:
        async def accept(self, **_kwargs):
            pass

        async def send_json(self, _message):
            pass

        async def receive_text(self):
            message = next(messages, None)
            if message is not None:
                if message["id"] == "stop":
                    await started.wait()
                return json.dumps(message)
            await interrupted.wait()
            raise WebSocketDisconnect(code=1001)

    async def bootstrap(*_args, ready, **_kwargs):
        ready.set()
        await asyncio.Future()

    async def process(_actor, _subscriber, request, **_kwargs):
        if request.method == "thread/turns/list":
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()
        elif request.method == "turn/interrupt":
            interrupted.set()

    subscriber = SessionSubscriber()
    actor = SimpleNamespace(attach=Mock(return_value=subscriber), detach=Mock())
    monkeypatch.setattr(module, "_accepted_ws_subprotocol", lambda _ws: "vestry.v2")
    monkeypatch.setattr(module, "_has_bearer_subprotocol", lambda _ws: False)
    monkeypatch.setattr(module, "_ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        module, "_authorize_ws", AsyncMock(return_value=(True, "owner"))
    )
    monkeypatch.setattr(
        module,
        "get_session_manager",
        lambda: SimpleNamespace(get_or_create=AsyncMock(return_value=actor)),
    )
    monkeypatch.setattr(module, "_bootstrap_ws_send_loop", bootstrap)
    monkeypatch.setattr(module, "_process_ws_request", process)
    await asyncio.wait_for(
        module.agents_ws(Socket(), analysis_service=None, workspace_service=None), 1
    )
    assert interrupted.is_set()
    assert cancelled.is_set()
    actor.detach.assert_called_once_with(subscriber)


@pytest.mark.asyncio
async def test_interrupt_ack_reaches_socket_while_cold_replay_is_blocked(monkeypatch):
    import json
    from unittest.mock import Mock

    from starlette.websockets import WebSocketDisconnect

    from vestry.presentation.routers import agents as module
    from vestry.runtime.session_actor import SessionSubscriber

    thread = str(uuid4())
    subscriber = SessionSubscriber()
    reading = asyncio.Event()
    replied = asyncio.Event()
    terminal_committed = asyncio.Event()
    sent = []

    async def snapshot(**_kwargs):
        reading.set()
        await asyncio.Future()

    async def submit(operation):
        # The actor's durable-commit ordering is tested separately by the real
        # orphaned-permission interrupt regression. This test isolates delivery.
        terminal_committed.set()
        subscriber.resolve_interrupts(operation.turn_id)
        return SimpleNamespace(error=None, result={})

    actor = SimpleNamespace(
        attach=Mock(return_value=subscriber),
        detach=Mock(),
        replay_snapshot=snapshot,
        submit=submit,
    )
    messages = iter(
        [
            {
                "id": "sub",
                "method": "vestry/subscribe",
                "params": {"sessionId": thread},
            },
            {
                "id": "stop",
                "method": "turn/interrupt",
                "params": {"threadId": thread, "turnId": "active"},
            },
        ]
    )

    class Socket:
        async def accept(self, **_kwargs):
            pass

        async def send_json(self, message):
            sent.append(message)
            if message.get("id") == "stop":
                assert terminal_committed.is_set()
                replied.set()

        async def receive_text(self):
            message = next(messages, None)
            if message is not None:
                if message["id"] == "stop":
                    await reading.wait()
                return json.dumps(message)
            await replied.wait()
            raise WebSocketDisconnect(code=1001)

    monkeypatch.setattr(module, "_accepted_ws_subprotocol", lambda _ws: "vestry.v2")
    monkeypatch.setattr(module, "_has_bearer_subprotocol", lambda _ws: False)
    monkeypatch.setattr(module, "_ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        module, "_authorize_ws", AsyncMock(return_value=(True, "owner"))
    )
    monkeypatch.setattr(
        module,
        "get_session_manager",
        lambda: SimpleNamespace(get_or_create=AsyncMock(return_value=actor)),
    )
    await asyncio.wait_for(
        module.agents_ws(Socket(), analysis_service=None, workspace_service=None), 1
    )
    assert sent == [{"id": "stop", "result": {}}]
    assert subscriber.pending_interrupts == {}
    actor.detach.assert_called_once_with(subscriber)
