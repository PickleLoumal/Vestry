"""Canonical active-Turn replay and mutable session-sidecar contracts.

The runtime transcript is filtered only by ``chat_turns`` lineage. Completed,
interrupted, failed, and in-progress Turns replay from the same event log;
discarded edit/regenerate siblings never re-enter through a RAG fallback.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import asyncpg
import pytest

import vestry.presentation.dependencies.providers as providers_module
import vestry.presentation.routers.agents as agents_module
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.config import get_settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.contracts import (
    ReasoningDeltaEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunInterruptedEvent,
    RunOutput,
    RunStartedEvent,
    RuntimeStreamEvent,
    WorkActivityEvent,
)
from vestry.runtime.session_actor import SessionActor, SessionManager


@pytest.mark.asyncio
async def test_ws_live_tail_delivers_work_activity_as_an_explicit_sidecar() -> None:
    class SendStopped(Exception):
        pass

    class WebSocketStub:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []

        async def send_json(self, message: dict[str, Any]) -> None:
            self.sent.append(message)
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
                "params": {"seq": 5, "run_id": "run-1"},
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
            "params": {"seq": 5, "run_id": "run-1"},
        }
    ]


# ---------------------------------------------------------------------------
# DB fixtures (mirror tests/test_structured_history_storage.py)
# ---------------------------------------------------------------------------


async def _rag_connect_or_skip() -> str:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    return dsn


@pytest.fixture
async def memory_service():
    dsn = await _rag_connect_or_skip()
    svc = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=False,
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
    memory: MemoryService,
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
                (id, user_id, session_id, query, response_summary, created_at)
            VALUES ($1, $2, $3, 'q', 'a', $4)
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
    await store.append_batch(
        run_id=run_id,
        session_id=session_id,
        user_id=user_id,
        events=list(events),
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
    )


def _failed(run_id: str, seq: int) -> RunFailedEvent:
    return RunFailedEvent(
        run_id=run_id,
        sequence=seq,
        error=RunError(code="X", message="boom", retryable=False),
    )


@pytest.mark.asyncio
async def test_get_interaction_requires_matching_user(
    memory_service: MemoryService,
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
    memory_service: MemoryService,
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
    memory_service: MemoryService,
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
    memory_service: MemoryService,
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
    memory_service: MemoryService,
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
    memory: MemoryService,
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


class _TurnChainStub:
    def __init__(self, turn_ids: tuple[str, ...]) -> None:
        self.turn_ids = turn_ids

    async def thread_turn_ids(self, **_kwargs: Any) -> tuple[str, ...]:
        return self.turn_ids


@pytest.mark.asyncio
async def test_session_manager_separates_same_session_id_by_owner(
    memory_service: MemoryService,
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
async def test_fetch_replay_uses_turn_chain_and_keeps_interrupted_reasoning(
    memory_service: MemoryService,
) -> None:
    """Interrupted turns stay in the canonical chain; replaced siblings do not."""
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"
    root = f"{pfx}-root"
    sibling = f"{pfx}-sibling"
    interrupted = f"{pfx}-interrupted"

    actor = _actor(memory_service, session_id, owner_user_id=user_id)
    actor._turn_control = _TurnChainStub((root, interrupted))  # type: ignore[assignment]
    store = actor._store
    await _append(
        store,
        session_id,
        root,
        _started(root, 0),
        _completed(root, 1),
        user_id=user_id,
    )
    await _append(
        store,
        session_id,
        sibling,
        _started(sibling, 0),
        _completed(sibling, 1),
        user_id=user_id,
    )
    await _append(
        store,
        session_id,
        interrupted,
        _started(interrupted, 0),
        ReasoningDeltaEvent(
            run_id=interrupted,
            sequence=1,
            window_id=f"{interrupted}:reasoning",
            delta="中断前的完整思考",
        ),
        RunInterruptedEvent(run_id=interrupted, sequence=2),
        user_id=user_id,
    )

    records = await actor.fetch_replay(after_seq=0, user_id=user_id)
    seen = {r.run_id for r in records}

    assert seen == {root, interrupted}
    assert sibling not in seen
    assert any(
        record.event.get("event") == "reasoning_delta"
        and record.event.get("delta") == "中断前的完整思考"
        for record in records
    )
    record_seqs = [r.global_seq for r in records]
    assert record_seqs == sorted(record_seqs)


@pytest.mark.asyncio
async def test_fetch_replay_with_no_canonical_turns_is_empty(
    memory_service: MemoryService,
) -> None:
    """There is no fallback that revives unowned rollout rows."""
    session_id = f"sess-{uuid.uuid4().hex}"
    user_id = f"user-{uuid.uuid4().hex}"
    actor = _actor(memory_service, session_id, owner_user_id=user_id)
    actor._turn_control = _TurnChainStub(())  # type: ignore[assignment]
    store = actor._store
    run_a = f"{session_id}-a"
    run_b = f"{session_id}-b"

    await _append(
        store,
        session_id,
        run_a,
        _started(run_a, 0),
        _completed(run_a, 1),
        user_id=user_id,
    )
    await _append(store, session_id, run_b, _started(run_b, 0), user_id=user_id)
    records = await actor.fetch_replay(after_seq=0, user_id=user_id)

    assert records == []


@pytest.mark.asyncio
async def test_fetch_replay_fails_closed_on_turn_chain_error(
    memory_service: MemoryService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lineage failure cannot leak discarded or foreign branches."""
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"

    actor = _actor(memory_service, session_id, owner_user_id=user_id)
    store = actor._store
    run_a = f"{pfx}-a"
    run_b = f"{pfx}-b"
    await _append(store, session_id, run_a, _started(run_a, 0), user_id=user_id)
    await _append(store, session_id, run_b, _started(run_b, 0), user_id=user_id)

    actor._turn_control = _TurnChainStub(())  # type: ignore[assignment]

    async def _boom(**_kwargs: Any) -> tuple[str, ...]:
        raise RuntimeError("turn chain query failed")

    monkeypatch.setattr(actor._turn_control, "thread_turn_ids", _boom)

    with pytest.raises(RuntimeError, match="turn chain query failed"):
        await actor.fetch_replay(after_seq=0, user_id=user_id)


# ===========================================================================
# 5. agents._build_ws_session_state (pure logic, deps monkeypatched)
# ===========================================================================


def _patch_session_state_deps(
    monkeypatch: pytest.MonkeyPatch,
    *,
    rows: list[dict[str, Any]],
) -> None:
    class _FakeAnalysis:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            del args, kwargs

        async def get_turn_history(
            self, turn_ids: list[str], *, user_id: str | None = None
        ) -> list[dict[str, Any]]:
            del turn_ids, user_id
            return rows

    monkeypatch.setattr(agents_module, "AnalysisService", _FakeAnalysis)
    monkeypatch.setattr(agents_module, "get_proposal_service", lambda: object())
    monkeypatch.setattr(
        providers_module, "get_session_history_service", lambda: object()
    )


@pytest.mark.asyncio
async def test_session_state_has_no_transcript_source_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [{"id": "i1", "feedback_vote": 1, "proposal_groups": []}]
    _patch_session_state_deps(monkeypatch, rows=rows)

    message = await agents_module._build_ws_session_state(
        "session-1",
        actor="user-1",
        active_tip_turn_id="tip-1",
        visible_turn_ids=("i1",),
    )

    assert message["sessionId"] == "session-1"
    assert message["feedbackVotes"] == {"i1": 1}
    assert "transcript_source" not in message


@pytest.mark.asyncio
async def test_session_state_votes_and_proposal_sidecar_filtering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    _patch_session_state_deps(monkeypatch, rows=rows)

    message = await agents_module._build_ws_session_state(
        "session-1",
        actor="user-1",
        active_tip_turn_id="tip-xyz",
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
