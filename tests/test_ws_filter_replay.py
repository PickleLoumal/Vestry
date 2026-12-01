"""Canonical active-Turn replay and mutable session-sidecar contracts.

The runtime transcript is filtered only by ``chat_turns`` lineage. Completed,
interrupted, failed, and in-progress Turns replay from the same event log;
discarded edit/regenerate siblings never re-enter through a RAG fallback.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import asyncpg
import pytest

import vestry.presentation.routers.agents as agents_module
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.config import get_settings
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import ChatProtocolRecord, ChatReplaySnapshot
from vestry.runtime.contracts import (
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunInterruptedEvent,
    RunOutput,
    RunStartedEvent,
    RuntimeStreamEvent,
    WorkActivityEvent,
)
from vestry.runtime.session_actor import SessionActor, SessionManager, SessionSubscriber


@pytest.mark.asyncio
async def test_ws_live_tail_delivers_work_activity_as_an_explicit_sidecar() -> None:
    class SendStopped(Exception):
        pass

    class WebSocketStub:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []

        async def send_json(self, message: dict[str, Any]) -> None:
            self.sent.append(message)
            if len(self.sent) == 2:
                raise SendStopped

    class SubscriberStub:
        def __init__(self) -> None:
            self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    websocket = WebSocketStub()
    subscriber = SubscriberStub()
    await subscriber.queue.put(
        {
            "type": "protocol_record",
            "seq": 5,
            "data": {
                "method": "vestry/work/activity",
                "params": {"run_id": "run-1"},
                "seq": 5,
            },
        }
    )
    await subscriber.queue.put(
        {
            "type": "protocol_record",
            "seq": 6,
            "data": {
                "method": "turn/completed",
                "params": {"threadId": "thread-1", "turn": {"id": "run-1"}},
                "seq": 6,
            },
        }
    )

    with pytest.raises(SendStopped):
        await agents_module._ws_send_loop(
            websocket,  # type: ignore[arg-type]
            subscriber,
            after_seq=4,
        )

    assert websocket.sent == [
        {
            "method": "vestry/work/activity",
            "params": {"run_id": "run-1"},
            "seq": 5,
        },
        {
            "method": "turn/completed",
            "params": {"threadId": "thread-1", "turn": {"id": "run-1"}},
            "seq": 6,
        },
    ]


# ---------------------------------------------------------------------------
# DB fixtures (mirror tests/test_structured_history_storage.py)
# ---------------------------------------------------------------------------


async def _rag_connect_or_skip() -> str:
    dsn = get_settings().runtime_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    return dsn


@pytest.fixture
async def memory_service():
    dsn = await _rag_connect_or_skip()
    svc = RuntimeStore(
        dsn=dsn,
    )
    await svc.initialize()
    async with svc._connection():
        pass
    yield svc
    await svc.close()


# ---------------------------------------------------------------------------
# DB insert helpers
# ---------------------------------------------------------------------------

_BASE_TIME = datetime(2026, 5, 30, 12, 0, tzinfo=UTC)


async def _insert_conversation(
    memory: RuntimeStore,
    *,
    conv_id: str,
    session_id: str,
    user_id: str,
    created_at: datetime,
) -> None:
    async with memory._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_conversations
                (id, user_id, session_id, query, response_summary,
                 interaction_kind, created_at)
            VALUES ($1, $2, $3, 'q', 'a', 'tool_permission_decision', $4)
            ON CONFLICT (id) DO UPDATE SET
                created_at = EXCLUDED.created_at
            """,
            conv_id,
            user_id,
            session_id,
            created_at,
        )


async def _append(
    store: ChatRunEventStore,
    session_id: str,
    run_id: str,
    *events: RuntimeStreamEvent,
    user_id: str | None = None,
) -> None:
    terminals = [
        event
        for event in events
        if isinstance(event, (RunCompletedEvent, RunInterruptedEvent, RunFailedEvent))
    ]
    nonterminals = [event for event in events if event not in terminals]
    if nonterminals:
        await store.append_batch(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            events=nonterminals,
        )
    if len(terminals) > 1:
        raise AssertionError("test helper accepts at most one terminal")
    if terminals:
        await store.commit_terminal(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            items=(),
            terminal=terminals[0],
        )


def _started(run_id: str, seq: int, *, text: str = "hello") -> RunStartedEvent:
    return RunStartedEvent(run_id=run_id, sequence=seq, input=text)


def _work_activity(run_id: str, seq: int) -> WorkActivityEvent:
    return WorkActivityEvent(
        run_id=run_id,
        sequence=seq,
        item_id=f"{run_id}:starting-analysis",
        activity_key="starting_analysis",
        status="started",
    )


def _completed(run_id: str, seq: int) -> RunCompletedEvent:
    document = AnswerDocument.create(
        document_id=f"doc-{run_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="done",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{run_id}",
        run_id=run_id,
        session_id=f"session-{run_id}",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    return RunCompletedEvent(
        run_id=run_id,
        sequence=seq,
        output=RunOutput(document=document, attribution=attribution),
        final_response_identity={
            "response_id": None,
            "item_id": f"{run_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )


def _failed(run_id: str, seq: int) -> RunFailedEvent:
    return RunFailedEvent(
        run_id=run_id,
        sequence=seq,
        error=RunError(code="X", message="boom", retryable=False),
    )


@pytest.mark.asyncio
async def test_get_interaction_requires_matching_user(
    memory_service: RuntimeStore,
) -> None:
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    owner = f"user-{pfx}"
    foreign = f"user-foreign-{pfx}"
    interaction_id = f"{pfx}-turn"
    await _insert_conversation(
        memory_service,
        conv_id=interaction_id,
        session_id=session_id,
        user_id=owner,
        created_at=_BASE_TIME,
    )

    owner_row = await memory_service.get_interaction(
        session_id=session_id,
        interaction_id=interaction_id,
        user_id=owner,
    )

    assert owner_row.interaction_id == interaction_id
    with pytest.raises(KeyError):
        await memory_service.get_interaction(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=foreign,
        )


# ===========================================================================
# chat_run_events.list_events(run_ids=...)
# ===========================================================================


@pytest.mark.asyncio
async def test_list_events_run_ids_filters_and_preserves_order(
    memory_service: RuntimeStore,
) -> None:
    store = ChatRunEventStore(memory=memory_service)
    session_id = f"sess-{uuid.uuid4().hex}"
    run_x = f"{session_id}-x"
    run_y = f"{session_id}-y"

    # Interleave inserts so global_seq ordering crosses run boundaries.
    await _append(store, session_id, run_x, _started(run_x, 0))
    await _append(store, session_id, run_y, _started(run_y, 0))
    await _append(store, session_id, run_x, _completed(run_x, 1))
    await _append(store, session_id, run_y, _completed(run_y, 1))

    everything = await store.list_events(session_id=session_id)
    assert [r.run_id for r in everything] == [run_x, run_y, run_x, run_y]
    seqs = [r.global_seq for r in everything]
    assert seqs == sorted(seqs)

    only_x = await store.list_events(session_id=session_id, run_ids={run_x})
    assert {r.run_id for r in only_x} == {run_x}
    assert len(only_x) == 2
    x_seqs = [r.global_seq for r in only_x]
    assert x_seqs == sorted(x_seqs)

    none_filter = await store.list_events(session_id=session_id, run_ids=None)
    assert len(none_filter) == 4


@pytest.mark.asyncio
async def test_list_events_filters_by_user_id(
    memory_service: RuntimeStore,
) -> None:
    store = ChatRunEventStore(memory=memory_service)
    session_id = f"sess-{uuid.uuid4().hex}"
    run_owner = f"{session_id}-owner"
    run_other = f"{session_id}-other"

    await _append(
        store,
        session_id,
        run_owner,
        _started(run_owner, 0),
        user_id="owner-user",
    )
    await _append(
        store,
        session_id,
        run_other,
        _started(run_other, 0),
        user_id="other-user",
    )

    owner_records = await store.list_events(
        session_id=session_id,
        user_id="owner-user",
    )

    assert [record.run_id for record in owner_records] == [run_owner]


@pytest.mark.asyncio
async def test_list_events_empty_run_ids_matches_nothing(
    memory_service: RuntimeStore,
) -> None:
    store = ChatRunEventStore(memory=memory_service)
    session_id = f"sess-{uuid.uuid4().hex}"
    run_id = f"{session_id}-r"
    await _append(store, session_id, run_id, _started(run_id, 0))

    empty = await store.list_events(session_id=session_id, run_ids=set())
    assert empty == []


# ===========================================================================
# 3. chat_run_events.running_run_ids
# ===========================================================================


@pytest.mark.asyncio
async def test_running_run_ids_excludes_terminal_runs(
    memory_service: RuntimeStore,
) -> None:
    """Terminal == an event row with ``event`` in {run_completed, run_failed}.
    Only runs lacking such a row are 'running'."""
    store = ChatRunEventStore(memory=memory_service)
    session_id = f"sess-{uuid.uuid4().hex}"
    run_completed = f"{session_id}-completed"
    run_failed = f"{session_id}-failed"
    run_live = f"{session_id}-live"

    await _append(
        store,
        session_id,
        run_completed,
        _started(run_completed, 0),
        _completed(run_completed, 1),
    )
    await _append(
        store, session_id, run_failed, _started(run_failed, 0), _failed(run_failed, 1)
    )
    await _append(
        store,
        session_id,
        run_live,
        _started(run_live, 0),
        _work_activity(run_live, 1),
    )

    running = await store.running_run_ids(session_id)

    assert set(running) == {run_live}
    assert run_completed not in running
    assert run_failed not in running


# ===========================================================================
# 4. session_actor.fetch_replay / _allowed_replay_run_ids
# ===========================================================================


def _actor(
    memory: RuntimeStore,
    session_id: str,
    *,
    owner_user_id: str = "dev-token",
) -> SessionActor:
    store = ChatRunEventStore(memory=memory)
    return SessionActor(
        session_id,
        owner_user_id=owner_user_id,
        coordinator=None,  # type: ignore[arg-type]  # unused by fetch_replay
        event_store=store,
    )


class _ProtocolRecordStub:
    def __init__(
        self,
        records: tuple[ChatProtocolRecord, ...] = (),
        error: Exception | None = None,
    ) -> None:
        self.records = records
        self.error = error

    async def protocol_records(self, **_kwargs: Any) -> tuple[ChatProtocolRecord, ...]:
        if self.error is not None:
            raise self.error
        return self.records


def _protocol_record(
    *,
    thread_id: str,
    turn_id: str,
    sequence: int,
    record_kind: str,
    payload: dict[str, Any],
) -> ChatProtocolRecord:
    return ChatProtocolRecord(
        user_id=f"user-{thread_id}",
        thread_id=thread_id,
        turn_id=turn_id,
        sequence=sequence,
        source_key=f"test:{turn_id}:{sequence}",
        source_sequence=sequence,
        record_kind=record_kind,  # type: ignore[arg-type]
        payload=payload,
        context_only=False,
        created_at=_BASE_TIME,
    )


def _replay_actor(
    *,
    session_id: str,
    user_id: str,
    stub: _ProtocolRecordStub,
) -> SessionActor:
    actor = SessionActor(
        session_id,
        owner_user_id=user_id,
        coordinator=None,  # type: ignore[arg-type]
        event_store=SimpleNamespace(),  # type: ignore[arg-type]
        turn_control=stub,  # type: ignore[arg-type]
    )
    actor._chat_protocol = ChatProtocolProjector(stub)  # type: ignore[arg-type]
    return actor


@pytest.mark.asyncio
async def test_session_manager_separates_same_session_id_by_owner(
    memory_service: RuntimeStore,
) -> None:
    store = ChatRunEventStore(memory=memory_service)
    manager = SessionManager(
        coordinator=None,  # type: ignore[arg-type]
        event_store=store,
    )
    session_id = f"sess-{uuid.uuid4().hex}"

    owner_a = await manager.get_or_create(session_id, owner_user_id="user-a")
    owner_b = await manager.get_or_create(session_id, owner_user_id="user-b")
    owner_a_again = await manager.get_or_create(session_id, owner_user_id="user-a")

    assert owner_a is owner_a_again
    assert owner_a is not owner_b
    with pytest.raises(PermissionError):
        owner_a.attach(actor="user-b")

    await manager.shutdown()


@pytest.mark.asyncio
async def test_fetch_replay_uses_turn_chain_and_keeps_interrupted_reasoning() -> None:
    """Interrupted turns stay in the canonical chain; replaced siblings do not."""
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"
    root = f"{pfx}-root"
    sibling = f"{pfx}-sibling"
    interrupted = f"{pfx}-interrupted"

    actor = _replay_actor(
        session_id=session_id,
        user_id=user_id,
        stub=_ProtocolRecordStub(
            (
                _protocol_record(
                    thread_id=session_id,
                    turn_id=root,
                    sequence=1,
                    record_kind="turn_completed",
                    payload={"turn": {"id": root, "status": "completed"}},
                ),
                _protocol_record(
                    thread_id=session_id,
                    turn_id=interrupted,
                    sequence=2,
                    record_kind="item_delta",
                    payload={
                        "method": "item/reasoning/textDelta",
                        "itemId": f"{interrupted}:reasoning",
                        "contentIndex": 0,
                        "delta": "中断前的完整思考",
                    },
                ),
                _protocol_record(
                    thread_id=session_id,
                    turn_id=interrupted,
                    sequence=3,
                    record_kind="turn_completed",
                    payload={"turn": {"id": interrupted, "status": "interrupted"}},
                ),
            )
        ),
    )

    records = await actor.fetch_replay(after_seq=0, user_id=user_id)
    seen = {record.turn_id for record in records}

    assert seen == {root, interrupted}
    assert sibling not in seen
    assert any(
        record.record_kind == "item_delta"
        and record.payload.get("delta") == "中断前的完整思考"
        for record in records
    )
    record_seqs = [record.sequence for record in records]
    assert record_seqs == sorted(record_seqs)


@pytest.mark.asyncio
async def test_fetch_replay_with_no_canonical_turns_is_empty() -> None:
    """There is no fallback that revives unowned rollout rows."""
    session_id = f"sess-{uuid.uuid4().hex}"
    user_id = f"user-{uuid.uuid4().hex}"
    actor = _replay_actor(
        session_id=session_id,
        user_id=user_id,
        stub=_ProtocolRecordStub(),
    )
    records = await actor.fetch_replay(after_seq=0, user_id=user_id)

    assert records == []


@pytest.mark.asyncio
async def test_fetch_replay_fails_closed_on_turn_chain_error() -> None:
    """A lineage failure cannot leak discarded or foreign branches."""
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"

    actor = _replay_actor(
        session_id=session_id,
        user_id=user_id,
        stub=_ProtocolRecordStub(error=RuntimeError("canonical replay query failed")),
    )

    with pytest.raises(RuntimeError, match="canonical replay query failed"):
        await actor.fetch_replay(after_seq=0, user_id=user_id)


# ===========================================================================
# 5. agents._build_ws_session_state (pure logic, deps monkeypatched)
# ===========================================================================


def _session_state_analysis(rows: list[dict[str, Any]]) -> Any:
    class _FakeAnalysis:
        async def get_turn_sidecars(
            self, turn_ids: list[str], *, user_id: str | None = None
        ) -> list[dict[str, Any]]:
            del turn_ids, user_id
            return rows

    return _FakeAnalysis()


@pytest.mark.asyncio
async def test_session_state_history_failure_is_not_reported_as_empty() -> None:
    class _FailingAnalysis:
        async def get_turn_sidecars(
            self, turn_ids: list[str], *, user_id: str | None = None
        ) -> list[dict[str, Any]]:
            del turn_ids, user_id
            raise RuntimeError("session sidecar unavailable")

    with pytest.raises(RuntimeError, match="session sidecar unavailable"):
        await agents_module._build_ws_session_state(
            "session-1",
            analysis_service=_FailingAnalysis(),
            actor="user-1",
            active_tip_turn_id="tip-1",
            active_turn_id=None,
            visible_turn_ids=("i1",),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure,retryable,close_code",
    [
        (RuntimeError("invalid sidecar"), False, 4400),
        (TimeoutError("db timeout"), True, 1011),
    ],
)
async def test_session_state_bootstrap_failure_rejects_subscription(
    failure, retryable, close_code
) -> None:
    class _WebSocket:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self.closed: list[int] = []

        async def send_json(self, message: dict[str, Any]) -> None:
            self.sent.append(message)

        async def close(self, *, code: int) -> None:
            self.closed.append(code)

    class _ActorHandle:
        async def replay_snapshot(self, *, user_id: str, limit: int):
            del user_id, limit
            return ChatReplaySnapshot(0, ("i1",), None)

        async def fetch_replay_pages(
            self,
            *,
            after_seq: int,
            user_id: str,
            through_sequence: int,
            turn_ids: tuple[str, ...] | None,
        ):
            del after_seq, user_id, through_sequence, turn_ids
            for page in []:
                yield page

        def transient_notifications(self):
            return ()

        async def active_tip_turn_id(self, *, user_id: str) -> str | None:
            del user_id
            return "tip-1"

        async def active_turn_id(self, *, user_id: str) -> str | None:
            del user_id
            return None

        async def visible_turn_ids(self, *, user_id: str) -> tuple[str, ...]:
            del user_id
            return ("i1",)

    class _Subscriber:
        def __init__(self) -> None:
            self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    class _FailingAnalysis:
        async def get_turn_sidecars(
            self, turn_ids: list[str], *, user_id: str | None = None
        ) -> list[dict[str, Any]]:
            del turn_ids, user_id
            raise failure

    websocket = _WebSocket()
    ready = asyncio.Event()
    await agents_module._bootstrap_ws_send_loop(
        websocket,  # type: ignore[arg-type]
        _ActorHandle(),
        _Subscriber(),
        session_id="session-1",
        analysis_service=_FailingAnalysis(),
        actor="user-1",
        after_seq=0,
        subscribe_request_id="subscribe-1",
        ready=ready,
    )

    assert ready.is_set()
    assert websocket.sent == [
        {
            "id": "subscribe-1",
            "error": {
                "code": -32603,
                "message": "Chat session bootstrap failed",
                "data": {
                    "code": "CHAT_BOOTSTRAP_FAILED",
                    "retryable": retryable,
                    "stage": "hydrate_sidecars",
                    "failure_type": type(failure).__name__,
                },
            },
        }
    ]
    assert websocket.closed == [close_code]


@pytest.mark.asyncio
async def test_socket_owner_retrieves_sender_disconnect_before_detaching(monkeypatch):
    import json
    from unittest.mock import Mock

    from starlette.websockets import WebSocketDisconnect

    sender_started = asyncio.Event()
    sender_tasks = []

    async def disconnected_sender(*_args, **_kwargs):
        sender_tasks.append(asyncio.current_task())
        sender_started.set()
        raise WebSocketDisconnect(code=1001)

    class Socket:
        first = True

        async def send_json(self, _message):
            pass

        async def accept(self, **_kwargs):
            pass

        async def receive_text(self):
            if self.first:
                self.first = False
                return json.dumps(
                    {
                        "id": "subscribe",
                        "method": "vestry/subscribe",
                        "params": {"sessionId": "session-1"},
                    }
                )
            await sender_started.wait()
            raise WebSocketDisconnect(code=1001)

    subscriber = SessionSubscriber()
    actor = SimpleNamespace(attach=Mock(return_value=subscriber), detach=Mock())
    monkeypatch.setattr(
        agents_module, "_accepted_ws_subprotocol", lambda _ws: "vestry.v2"
    )
    monkeypatch.setattr(agents_module, "_has_bearer_subprotocol", lambda _ws: False)
    monkeypatch.setattr(agents_module, "_ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        agents_module, "_authorize_ws", AsyncMock(return_value=(True, "user-1"))
    )
    monkeypatch.setattr(
        agents_module,
        "get_session_manager",
        lambda: SimpleNamespace(
            get_or_create=AsyncMock(return_value=actor),
        ),
    )
    monkeypatch.setattr(agents_module, "_bootstrap_ws_send_loop", disconnected_sender)
    await agents_module.agents_ws(
        Socket(), analysis_service=None, workspace_service=None
    )
    actor.detach.assert_called_once_with(subscriber)
    assert sender_tasks[0].done()
    # asyncio sets this flag until the failed task's result is retrieved.
    assert not sender_tasks[0]._log_traceback


@pytest.mark.asyncio
async def test_failed_bootstrap_does_not_admit_buffered_mutation(monkeypatch):
    import json
    from unittest.mock import AsyncMock, Mock

    class Socket:
        def __init__(self):
            self.requests = iter(
                [
                    {
                        "id": "subscribe",
                        "method": "vestry/subscribe",
                        "params": {"sessionId": "session-1"},
                    },
                    {
                        "id": "start",
                        "method": "turn/start",
                        "params": {
                            "threadId": "session-1",
                            "input": [{"type": "text", "text": "Do not execute"}],
                        },
                    },
                ]
            )
            self.closed = []

        async def accept(self, **_kwargs):
            pass

        async def receive_text(self):
            request = next(self.requests, None)
            if request is None:
                await asyncio.Future()
            return json.dumps(request)

        async def send_json(self, _message):
            pass

        async def close(self, *, code):
            self.closed.append(code)

    subscriber = SessionSubscriber()
    actor = SimpleNamespace(
        attach=Mock(return_value=subscriber),
        detach=Mock(),
        replay_snapshot=AsyncMock(side_effect=ValueError("invalid history")),
        fetch_replay_pages=Mock(side_effect=ValueError("invalid history")),
    )
    admitted = AsyncMock()
    monkeypatch.setattr(
        agents_module, "_accepted_ws_subprotocol", lambda _ws: "vestry.v2"
    )
    monkeypatch.setattr(agents_module, "_has_bearer_subprotocol", lambda _ws: False)
    monkeypatch.setattr(agents_module, "_ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        agents_module, "_authorize_ws", AsyncMock(return_value=(True, "user-1"))
    )
    monkeypatch.setattr(
        agents_module,
        "get_session_manager",
        lambda: SimpleNamespace(get_or_create=AsyncMock(return_value=actor)),
    )
    monkeypatch.setattr(agents_module, "_process_ws_request", admitted)
    socket = Socket()
    await agents_module.agents_ws(socket, analysis_service=None, workspace_service=None)
    admitted.assert_not_awaited()
    assert socket.closed == [4400]


@pytest.mark.parametrize(
    "error,retryable",
    [
        (ValueError("invalid persisted contract"), False),
        (TimeoutError("database timeout"), True),
        (asyncpg.CannotConnectNowError("starting"), True),
    ],
)
def test_bootstrap_retryability_classifies_the_underlying_failure(error, retryable):
    wrapped = RuntimeError("sidecars unavailable")
    wrapped.__cause__ = error
    assert agents_module.ws_dependency_unavailable(wrapped) is retryable


@pytest.mark.asyncio
async def test_session_state_has_no_transcript_source_switch() -> None:
    rows = [{"id": "i1", "feedback_vote": 1, "proposal_groups": []}]

    message = await agents_module._build_ws_session_state(
        "session-1",
        analysis_service=_session_state_analysis(rows),
        actor="user-1",
        active_tip_turn_id="tip-1",
        active_turn_id=None,
        visible_turn_ids=("i1",),
    )

    assert message["sessionId"] == "session-1"
    assert message["feedbackVotes"] == {"i1": 1}
    assert "transcript_source" not in message


@pytest.mark.asyncio
async def test_session_state_votes_and_proposal_sidecar_filtering() -> None:
    posthoc_verification = {
        "result": {
            "verification_id": "verification-i4",
            "interaction_id": "i4",
            "graph_hash": "a" * 64,
            "status": "passed",
        },
        "verified_at": "2026-07-22T03:00:00+00:00",
    }
    rows = [
        {
            "id": "i1",
            "feedback_vote": 1,
            "proposal_groups": [{"group_id": "g1"}],
        },
        {"id": "i2", "feedback_vote": -1, "proposal_groups": []},
        {
            "id": "i3",
            "feedback_vote": None,
            "proposal_groups": [],
        },
        {
            "id": "i4",
            "feedback_vote": 0,
            "proposal_groups": [],
            "posthoc_verification": posthoc_verification,
        },
    ]
    message = await agents_module._build_ws_session_state(
        "session-1",
        analysis_service=_session_state_analysis(rows),
        actor="user-1",
        active_tip_turn_id="tip-xyz",
        active_turn_id="turn-live",
        visible_turn_ids=("i1", "i2", "i3", "i4"),
    )

    # Only 1 / -1 votes are recorded; 0 and None are dropped.
    assert message["feedbackVotes"] == {"i1": 1, "i2": -1}
    # Interactions carry every mutable answer-side state needed after event replay.
    by_id = {item["interaction_id"]: item for item in message["interactions"]}
    assert set(by_id) == {"i1", "i4"}
    assert by_id["i1"]["proposal_groups"] == [{"group_id": "g1"}]
    assert by_id["i4"]["posthoc_verification"] == posthoc_verification
    assert message["activeTipTurnId"] == "tip-xyz"
    assert message["activeTurnId"] == "turn-live"


@pytest.mark.asyncio
async def test_paged_bootstrap_orders_boundary_before_buffered_live_and_deduplicates():
    from tests.test_chat_history_compact_replay import record
    from vestry.runtime.chat_protocol import protocol_record_notification

    first = record(
        1, "turn_started", {"turn": {"id": "turn-1", "status": "inProgress"}}
    )
    second = record(
        2, "turn_completed", {"turn": {"id": "turn-1", "status": "completed"}}
    )
    third = record(
        3, "turn_started", {"turn": {"id": "turn-2", "status": "inProgress"}}
    )
    subscriber = SimpleNamespace(queue=asyncio.Queue(), responses=asyncio.Queue())
    visible = AsyncMock(return_value=("turn-1", "turn-2"))

    async def pages(**_kwargs):
        yield (first,)
        for value in [second, third]:
            subscriber.queue.put_nowait(
                {
                    "type": "protocol_record",
                    "seq": value.sequence,
                    "data": protocol_record_notification(value),
                }
            )
        yield (second,)

    actor = SimpleNamespace(
        replay_snapshot=AsyncMock(
            return_value=ChatReplaySnapshot(2, ("turn-1",), None)
        ),
        fetch_replay_pages=pages,
        transient_notifications=lambda: (),
        visible_turn_ids=visible,
        active_turn_id=AsyncMock(return_value="turn-2"),
    )
    sent = []
    delivered = asyncio.Event()

    async def send(message):
        sent.append(message)
        if message.get("seq") == 3:
            delivered.set()

    websocket = SimpleNamespace(send_json=send)
    ready = asyncio.Event()
    task = asyncio.create_task(
        agents_module._bootstrap_ws_send_loop(
            websocket,
            actor,
            subscriber,
            session_id="thread",
            actor="owner",
            after_seq=0,
            analysis_service=SimpleNamespace(
                get_turn_sidecars=AsyncMock(return_value=[])
            ),
            subscribe_request_id="subscribe",
            ready=ready,
        )
    )
    try:
        await asyncio.wait_for(delivered.wait(), 1)
        assert ready.is_set()
        assert [message.get("seq") for message in sent if "seq" in message] == [1, 2, 3]
        assert [message.get("method") for message in sent] == [
            "turn/started",
            "turn/completed",
            "vestry/session/state",
            "vestry/replay/completed",
            None,
            "turn/started",
        ]
        visible.assert_not_awaited()
        assert sent[2]["params"]["activeTurnId"] is None
        assert sent[2]["params"]["activeTipTurnId"] == "turn-1"
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.parametrize("after_seq", [0, 1])
@pytest.mark.parametrize("terminal_status", ["completed", "interrupted", "failed"])
@pytest.mark.parametrize("next_turn", [False, True])
@pytest.mark.asyncio
async def test_bootstrap_lifecycle_stays_at_canonical_watermark(
    after_seq, terminal_status, next_turn
):
    """Raw commit and a new admission cannot get ahead of the replay prefix."""
    from dataclasses import replace

    from tests.test_chat_history_compact_replay import record
    from vestry.runtime.chat_protocol import protocol_record_notification
    from vestry.runtime.chat_turn_control import InMemoryChatTurnControl

    control = InMemoryChatTurnControl(intent_store=None, event_store=None)
    started = record(
        1, "turn_started", {"turn": {"id": "turn", "status": "inProgress"}}
    )
    started = replace(started, turn_id="turn")
    terminal = replace(
        record(
            2, "turn_completed", {"turn": {"id": "turn", "status": terminal_status}}
        ),
        turn_id="turn",
    )
    admitted = replace(
        record(3, "turn_started", {"turn": {"id": "next", "status": "inProgress"}}),
        turn_id="next",
    )
    canonical = {1: started}
    control._protocol_records[("owner", "thread")] = canonical
    # Model the actual split commit: raw ownership has already advanced while
    # canonical publication is still at the old in-progress turn.
    control._active[("owner", "thread")] = "next" if next_turn else None
    snapshot = await control.replay_snapshot(user_id="owner", thread_id="thread")
    assert snapshot == ChatReplaySnapshot(1, ("turn",), "turn")
    subscriber = SimpleNamespace(queue=asyncio.Queue(), responses=asyncio.Queue())
    tail = [terminal, admitted] if next_turn else [terminal]

    async def pages(**kwargs):
        assert kwargs["through_sequence"] == 1
        # Canonical append commits after capture but before any page payload.
        for value in tail:
            canonical[value.sequence] = value
            subscriber.queue.put_nowait(
                {
                    "type": "protocol_record",
                    "seq": value.sequence,
                    "data": protocol_record_notification(value),
                }
            )
        async for page in control.history_record_pages(
            user_id="owner",
            thread_id="thread",
            after_sequence=kwargs["after_seq"],
            through_sequence=kwargs["through_sequence"],
        ):
            yield page

    sent = []
    delivered = asyncio.Event()

    async def send(message):
        sent.append(message)
        if message.get("seq") == tail[-1].sequence:
            delivered.set()

    handle = SimpleNamespace(
        replay_snapshot=AsyncMock(return_value=snapshot),
        fetch_replay_pages=pages,
        transient_notifications=lambda: (),
        active_turn_id=AsyncMock(side_effect=AssertionError("raw state is ahead")),
        visible_turn_ids=AsyncMock(
            side_effect=AssertionError("raw admission is ahead")
        ),
    )
    task = asyncio.create_task(
        agents_module._bootstrap_ws_send_loop(
            SimpleNamespace(send_json=send),
            handle,
            subscriber,
            session_id="thread",
            actor="owner",
            after_seq=after_seq,
            analysis_service=SimpleNamespace(
                get_turn_sidecars=AsyncMock(return_value=[])
            ),
            subscribe_request_id="subscribe",
            ready=asyncio.Event(),
        )
    )
    try:
        await asyncio.wait_for(delivered.wait(), 1)
        state = next(
            m["params"] for m in sent if m.get("method") == "vestry/session/state"
        )
        assert state["activeTurnId"] == state["activeTipTurnId"] == "turn"
        boundary = next(
            i
            for i, m in enumerate(sent)
            if m.get("method") == "vestry/replay/completed"
        )
        assert sent[boundary]["params"]["seq"] == 1
        assert [m["seq"] for m in sent[:boundary] if "seq" in m] == (
            [1] if not after_seq else []
        )
        assert [m["seq"] for m in sent[boundary:] if "seq" in m] == [
            v.sequence for v in tail
        ]
        latest = await control.replay_snapshot(user_id="owner", thread_id="thread")
        assert latest.active_turn_id == ("next" if next_turn else None)
        assert latest.visible_turn_ids == (("turn", "next") if next_turn else ("turn",))
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
