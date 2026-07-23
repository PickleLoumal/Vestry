"""VES-168 characterization tests for active-chain WS replay filtering.

These regression tests pin the *already-committed* behavior of:

* ``MemoryService.get_active_chain_interaction_ids`` -- the active-branch id set
  that drives replay filtering (discarded edit/regenerate siblings excluded).
* ``ChatRunEventStore.list_events(run_ids=...)`` -- run-id whitelist filter.
* ``ChatRunEventStore.running_run_ids`` -- runs without a terminal event.
* ``SessionActor.fetch_replay`` / ``_allowed_replay_run_ids`` -- the composed
  whitelist (active chain + running runs + ``_active_run_id``) and its
  degrade-to-unfiltered fallbacks.
* ``agents._build_ws_session_state`` -- ``transcript_source`` selection plus the
  feedback-vote / proposal sidecar.

DB-backed tests use the live RAG Postgres (skipped when unreachable), mirroring
``tests/test_structured_history_storage.py``. The agents tests are pure-logic
unit tests with the dependency providers monkeypatched.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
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
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    RuntimeStreamEvent,
    WorkActivityEvent,
)
from vestry.runtime.session_actor import SessionActor, SessionManager


def test_ws_work_activity_requires_explicit_client_capability() -> None:
    event = {"event": "work_activity", "run_id": "run-1", "sequence": 1}

    assert not agents_module._ws_event_supported(event, frozenset())
    assert agents_module._ws_event_supported(
        event,
        frozenset({"work_activity"}),
    )
    assert agents_module._ws_event_supported(
        {"event": "run_completed"},
        frozenset(),
    )


@pytest.mark.asyncio
async def test_ws_live_tail_skips_optional_activity_but_advances_cursor() -> None:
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
            "type": "event",
            "seq": 5,
            "data": {"event": "work_activity", "run_id": "run-1"},
        }
    )
    await subscriber.queue.put(
        {
            "type": "event",
            "seq": 6,
            "data": {"event": "run_completed", "run_id": "run-1"},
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
            "type": "event",
            "seq": 6,
            "data": {"event": "run_completed", "run_id": "run-1"},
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
    parent_id: str | None,
    branch_id: str,
    created_at: datetime,
) -> None:
    async with memory._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_conversations
                (id, user_id, session_id, parent_interaction_id, branch_id,
                 query, response_summary, created_at)
            VALUES ($1, $2, $3, $4, $5, 'q', 'a', $6)
            ON CONFLICT (id) DO UPDATE SET
                parent_interaction_id = EXCLUDED.parent_interaction_id,
                branch_id = EXCLUDED.branch_id,
                created_at = EXCLUDED.created_at
            """,
            conv_id,
            user_id,
            session_id,
            parent_id,
            branch_id,
            created_at,
        )


async def _set_session_meta(
    memory: MemoryService,
    *,
    session_id: str,
    user_id: str,
    active_branch_id: str | None,
    active_tip: str | None,
) -> None:
    async with memory._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_session_meta
                (session_id, user_id, title, active_branch_id,
                 active_tip_interaction_id, updated_at)
            VALUES ($1, $2, '', $3, $4, NOW())
            ON CONFLICT (session_id) DO UPDATE SET
                active_branch_id = EXCLUDED.active_branch_id,
                active_tip_interaction_id = EXCLUDED.active_tip_interaction_id
            """,
            session_id,
            user_id,
            active_branch_id,
            active_tip,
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


# ===========================================================================
# 1. memory.get_active_chain_interaction_ids
# ===========================================================================


@pytest.mark.asyncio
async def test_active_chain_excludes_discarded_edit_sibling(
    memory_service: MemoryService,
) -> None:
    """The recursive chain returns the active branch; the original child that an
    edit displaced (now on a *different* branch off the same parent) is gone."""
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"
    root = f"{pfx}-root"
    sibling = f"{pfx}-sibling"  # original child, discarded by the edit
    edited = f"{pfx}-edited"  # edit result, the new active tip

    await _insert_conversation(
        memory_service,
        conv_id=root,
        session_id=session_id,
        user_id=user_id,
        parent_id=None,
        branch_id="branch-main",
        created_at=_BASE_TIME,
    )
    await _insert_conversation(
        memory_service,
        conv_id=sibling,
        session_id=session_id,
        user_id=user_id,
        parent_id=root,
        branch_id="branch-main",
        created_at=_BASE_TIME + timedelta(minutes=1),
    )
    await _insert_conversation(
        memory_service,
        conv_id=edited,
        session_id=session_id,
        user_id=user_id,
        parent_id=root,
        branch_id="branch-edit",
        created_at=_BASE_TIME + timedelta(minutes=2),
    )
    await _set_session_meta(
        memory_service,
        session_id=session_id,
        user_id=user_id,
        active_branch_id="branch-edit",
        active_tip=edited,
    )

    ids = await memory_service.get_active_chain_interaction_ids(
        session_id, user_id=user_id
    )

    assert ids == {root, edited}
    assert sibling not in ids


@pytest.mark.asyncio
async def test_active_chain_returns_none_when_no_active_tip(
    memory_service: MemoryService,
) -> None:
    """Actual committed contract: no active tip -> ``None`` (not an empty set);
    the caller reads that as 'replay unfiltered'."""
    session_id = f"sess-{uuid.uuid4().hex}"

    ids = await memory_service.get_active_chain_interaction_ids(
        session_id, user_id=f"user-{uuid.uuid4().hex}"
    )

    assert ids is None


@pytest.mark.asyncio
async def test_active_chain_falls_back_to_user_history_when_active_tip_is_dangling(
    memory_service: MemoryService,
) -> None:
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"
    root = f"{pfx}-root"
    child = f"{pfx}-child"

    await _insert_conversation(
        memory_service,
        conv_id=root,
        session_id=session_id,
        user_id=user_id,
        parent_id=None,
        branch_id="branch-main",
        created_at=_BASE_TIME,
    )
    await _insert_conversation(
        memory_service,
        conv_id=child,
        session_id=session_id,
        user_id=user_id,
        parent_id=root,
        branch_id="branch-main",
        created_at=_BASE_TIME + timedelta(minutes=1),
    )
    await _set_session_meta(
        memory_service,
        session_id=session_id,
        user_id=user_id,
        active_branch_id="branch-main",
        active_tip=f"{pfx}-other-user-tip",
    )

    ids = await memory_service.get_active_chain_interaction_ids(
        session_id, user_id=user_id
    )
    history = await memory_service.get_active_session_history(
        session_id, limit=5, user_id=user_id
    )

    assert ids == {root, child}
    assert [item.interaction_id for item in history] == [child, root]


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
        parent_id=None,
        branch_id="branch-main",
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


@pytest.mark.asyncio
async def test_active_tip_requires_matching_user(
    memory_service: MemoryService,
) -> None:
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    owner = f"user-{pfx}"
    tip = f"{pfx}-tip"
    await _set_session_meta(
        memory_service,
        session_id=session_id,
        user_id=owner,
        active_branch_id="branch-main",
        active_tip=tip,
    )

    assert (
        await memory_service.get_active_tip_interaction_id(
            session_id,
            user_id=owner,
        )
        == tip
    )
    assert (
        await memory_service.get_active_tip_interaction_id(
            session_id,
            user_id=f"user-foreign-{pfx}",
        )
        is None
    )


# ===========================================================================
# 2. chat_run_events.list_events(run_ids=...)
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
async def test_fetch_replay_filters_sibling_keeps_inflight_and_running(
    memory_service: MemoryService,
) -> None:
    """Composite of (a) discarded sibling excluded, (b) in-flight ``_active_run_id``
    kept even though it is absent from rag_conversations and already terminal,
    (c) a not-yet-persisted running run kept via ``running_run_ids``."""
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"
    root = f"{pfx}-root"
    sibling = f"{pfx}-sibling"
    edited = f"{pfx}-edited"
    inflight = f"{pfx}-inflight"
    orphan = f"{pfx}-orphan"

    # Active chain root -> edited; sibling is the discarded original child.
    for conv_id, parent, branch, minute in (
        (root, None, "branch-main", 0),
        (sibling, root, "branch-main", 1),
        (edited, root, "branch-edit", 2),
    ):
        await _insert_conversation(
            memory_service,
            conv_id=conv_id,
            session_id=session_id,
            user_id=user_id,
            parent_id=parent,
            branch_id=branch,
            created_at=_BASE_TIME + timedelta(minutes=minute),
        )
    await _set_session_meta(
        memory_service,
        session_id=session_id,
        user_id=user_id,
        active_branch_id="branch-edit",
        active_tip=edited,
    )

    actor = _actor(memory_service, session_id, owner_user_id=user_id)
    store = actor._store

    # run_id == interaction_id on the main path; both terminal.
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
        edited,
        _started(edited, 0),
        _completed(edited, 1),
        user_id=user_id,
    )
    # In-flight run: terminal AND absent from rag_conversations, so only the
    # _active_run_id whitelist (not running_run_ids) can keep it.
    await _append(
        store,
        session_id,
        inflight,
        _started(inflight, 0),
        _completed(inflight, 1),
        user_id=user_id,
    )
    # Orphan run: no terminal, absent from rag_conversations -> running_run_ids.
    await _append(store, session_id, orphan, _started(orphan, 0), user_id=user_id)

    actor._active_run_id = inflight

    records = await actor.fetch_replay(after_seq=0, user_id=user_id)
    seen = {r.run_id for r in records}

    assert sibling not in seen  # (a)
    assert inflight in seen  # (b)
    assert orphan in seen  # (c)
    assert {root, edited} <= seen
    assert seen == {root, edited, inflight, orphan}
    # ordered by global_seq ASC throughout
    record_seqs = [r.global_seq for r in records]
    assert record_seqs == sorted(record_seqs)


@pytest.mark.asyncio
async def test_fetch_replay_user_scoped_when_no_active_tip(
    memory_service: MemoryService,
) -> None:
    """(d) No active tip -> get_active_chain_interaction_ids returns None ->
    replay keeps current-user runs but does not cross actor boundaries."""
    session_id = f"sess-{uuid.uuid4().hex}"
    user_id = f"user-{uuid.uuid4().hex}"
    actor = _actor(memory_service, session_id, owner_user_id=user_id)
    store = actor._store
    run_a = f"{session_id}-a"
    run_b = f"{session_id}-b"
    run_other = f"{session_id}-other"

    await _append(
        store,
        session_id,
        run_a,
        _started(run_a, 0),
        _completed(run_a, 1),
        user_id=user_id,
    )
    await _append(store, session_id, run_b, _started(run_b, 0), user_id=user_id)
    await _append(
        store,
        session_id,
        run_other,
        _started(run_other, 0),
        user_id=f"user-{uuid.uuid4().hex}",
    )

    records = await actor.fetch_replay(after_seq=0, user_id=user_id)

    assert {r.run_id for r in records} == {run_a, run_b}


@pytest.mark.asyncio
async def test_fetch_replay_degrades_to_unfiltered_on_chain_error(
    memory_service: MemoryService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(e) If get_active_chain_interaction_ids raises, replay degrades to
    unfiltered rather than returning a blank transcript."""
    pfx = uuid.uuid4().hex
    session_id = f"sess-{pfx}"
    user_id = f"user-{pfx}"

    # Even with a real active tip, the chain lookup error must not blank replay.
    root = f"{pfx}-root"
    await _insert_conversation(
        memory_service,
        conv_id=root,
        session_id=session_id,
        user_id=user_id,
        parent_id=None,
        branch_id="branch-main",
        created_at=_BASE_TIME,
    )
    await _set_session_meta(
        memory_service,
        session_id=session_id,
        user_id=user_id,
        active_branch_id="branch-main",
        active_tip=root,
    )

    actor = _actor(memory_service, session_id, owner_user_id=user_id)
    store = actor._store
    run_a = f"{pfx}-a"
    run_b = f"{pfx}-b"
    run_other = f"{pfx}-other"
    await _append(store, session_id, run_a, _started(run_a, 0), user_id=user_id)
    await _append(store, session_id, run_b, _started(run_b, 0), user_id=user_id)
    await _append(
        store,
        session_id,
        run_other,
        _started(run_other, 0),
        user_id=f"user-{uuid.uuid4().hex}",
    )

    async def _boom(*args: Any, **kwargs: Any) -> set[str] | None:
        del args, kwargs
        raise RuntimeError("chain query failed")

    monkeypatch.setattr(memory_service, "get_active_chain_interaction_ids", _boom)

    records = await actor.fetch_replay(after_seq=0, user_id=user_id)

    assert {r.run_id for r in records} == {run_a, run_b}


# ===========================================================================
# 5. agents._build_ws_session_state (pure logic, deps monkeypatched)
# ===========================================================================


class _StubMemory:
    def __init__(self, active_tip: str | None) -> None:
        self._tip = active_tip

    async def get_active_tip_interaction_id(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> str | None:
        del session_id, user_id
        return self._tip


def _patch_session_state_deps(
    monkeypatch: pytest.MonkeyPatch,
    *,
    rows: list[dict[str, Any]],
    active_tip: str | None = "tip-1",
) -> None:
    class _FakeAnalysis:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            del args, kwargs

        async def get_session_history(
            self, session_id: str, *, limit: int = 50, user_id: str | None = None
        ) -> list[dict[str, Any]]:
            del session_id, limit, user_id
            return rows

    monkeypatch.setattr(agents_module, "AnalysisService", _FakeAnalysis)
    monkeypatch.setattr(
        agents_module, "get_memory_service", lambda: _StubMemory(active_tip)
    )
    monkeypatch.setattr(agents_module, "get_proposal_service", lambda: object())
    monkeypatch.setattr(
        providers_module, "get_session_history_service", lambda: object()
    )


@pytest.mark.asyncio
async def test_session_state_legacy_for_fresh_subscribe_with_rest_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [{"id": "i1", "feedback_vote": 1, "proposal_groups": [], "approvals": []}]
    _patch_session_state_deps(monkeypatch, rows=rows)

    message, transcript_source = await agents_module._build_ws_session_state(
        "session-1",
        actor="user-1",
        had_replay_events=False,
        is_fresh_subscribe=True,
    )

    assert transcript_source == "legacy"
    assert message["type"] == "session_state"
    assert message["session_id"] == "session-1"
    assert message["feedback_votes"] == {"i1": 1}


@pytest.mark.asyncio
async def test_session_state_events_for_fresh_subscribe_empty_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_session_state_deps(monkeypatch, rows=[])

    message, transcript_source = await agents_module._build_ws_session_state(
        "session-1",
        actor="user-1",
        had_replay_events=False,
        is_fresh_subscribe=True,
    )

    assert transcript_source == "events"
    assert message["feedback_votes"] == {}
    assert message["interactions"] == []


@pytest.mark.asyncio
async def test_session_state_events_when_replay_had_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [{"id": "i1", "feedback_vote": 1, "proposal_groups": [], "approvals": []}]
    _patch_session_state_deps(monkeypatch, rows=rows)

    _, transcript_source = await agents_module._build_ws_session_state(
        "session-1",
        actor="user-1",
        had_replay_events=True,
        is_fresh_subscribe=True,
    )

    assert transcript_source == "events"


@pytest.mark.asyncio
async def test_session_state_events_when_not_fresh_subscribe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [{"id": "i1", "feedback_vote": 1, "proposal_groups": [], "approvals": []}]
    _patch_session_state_deps(monkeypatch, rows=rows)

    _, transcript_source = await agents_module._build_ws_session_state(
        "session-1",
        actor="user-1",
        had_replay_events=False,
        is_fresh_subscribe=False,
    )

    assert transcript_source == "events"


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
            "approvals": [],
        },
        {"id": "i2", "feedback_vote": -1, "proposal_groups": [], "approvals": []},
        {
            "id": "i3",
            "feedback_vote": None,
            "proposal_groups": [],
            "approvals": [{"call_id": "c1"}],
        },
        {
            "id": "i4",
            "feedback_vote": 0,
            "proposal_groups": [],
            "approvals": [],
            "posthoc_verification": posthoc_verification,
        },
    ]
    _patch_session_state_deps(monkeypatch, rows=rows, active_tip="tip-xyz")

    message, _ = await agents_module._build_ws_session_state(
        "session-1",
        actor="user-1",
        had_replay_events=True,
        is_fresh_subscribe=True,
    )

    # Only 1 / -1 votes are recorded; 0 and None are dropped.
    assert message["feedback_votes"] == {"i1": 1, "i2": -1}
    # Interactions carry every mutable answer-side state needed after event replay.
    by_id = {item["interaction_id"]: item for item in message["interactions"]}
    assert set(by_id) == {"i1", "i3", "i4"}
    assert by_id["i1"]["proposal_groups"] == [{"group_id": "g1"}]
    assert by_id["i3"]["approvals"] == [{"call_id": "c1"}]
    assert by_id["i4"]["posthoc_verification"] == posthoc_verification
    assert message["active_tip_interaction_id"] == "tip-xyz"
