from __future__ import annotations

import json
from datetime import UTC, datetime
from types import TracebackType
from typing import Any
from unittest.mock import AsyncMock

import pytest

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
    AttributionRunSnapshot,
)
from vestry.runtime.chat_run_events import (
    ITEM_KIND_ATTRIBUTION_FRONTIER,
    ITEM_KIND_CONTEXT_CHECKPOINT,
    ITEM_KIND_EMITTED_EVENT,
    ITEM_KIND_RESPONSE_ITEM,
    ChatRunEventStore,
)
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    AssistantMessageDeltaEvent,
    AssistantMessageEvent,
    AssistantMessageStartedEvent,
    RunCompletedEvent,
    RunOutput,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    response_item_from_message,
)


class _FakeConnection:
    def __init__(self) -> None:
        self.fetch_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.fetchval_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.execute_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.transaction_depth = 0
        self.transaction_count = 0
        self._global_seq = 0
        self.rows: list[dict[str, Any]] = []
        self.max_insert_rows: int | None = None

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.fetch_calls.append((sql, args))
        if "INSERT INTO chat_run_events" not in sql:
            run_id = str(args[0])
            item_kind = str(args[1])
            rows = [
                row
                for row in self.rows
                if row["run_id"] == run_id and row["item_kind"] == item_kind
            ]
            if "event->>'event' = ANY" in sql:
                names = set(args[2])
                rows = [
                    row
                    for row in rows
                    if row["event"].get("event") in names
                ]
            elif "seq = ANY" in sql:
                seqs = set(args[2])
                rows = [row for row in rows if row["seq"] in seqs]
            return sorted(rows, key=lambda row: row["seq"])

        run_id = str(args[0])
        session_id = str(args[1])
        user_id = args[2]
        item_kind = str(args[3])
        seqs = list(args[4])
        rows: list[dict[str, Any]] = []
        payloads = [json.loads(value) for value in args[5]]
        pairs = list(zip(seqs, payloads, strict=True))
        if self.max_insert_rows is not None:
            pairs = pairs[: self.max_insert_rows]
        for seq, payload in pairs:
            self._global_seq += 1
            row = {
                    "global_seq": self._global_seq,
                    "run_id": run_id,
                    "session_id": session_id,
                    "user_id": user_id,
                    "seq": seq,
                    "item_kind": item_kind,
                    "event": payload,
                    "created_at": datetime(2026, 5, 30, tzinfo=UTC),
                }
            rows.append(row)
            self.rows.append(row)
        return rows

    async def fetchval(self, sql: str, *args: Any) -> int:
        self.fetchval_calls.append((sql, args))
        return 3

    async def execute(self, sql: str, *args: Any) -> None:
        self.execute_calls.append((sql, args))

    def transaction(self) -> _TransactionContext:
        return _TransactionContext(self)


class _TransactionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    async def __aenter__(self) -> None:
        self._conn.transaction_depth += 1
        self._conn.transaction_count += 1

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._conn.transaction_depth -= 1


class _ConnectionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    async def __aenter__(self) -> _FakeConnection:
        return self._conn

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


class _FakeMemory:
    def __init__(self) -> None:
        self.conn = _FakeConnection()

    def _connection(self) -> _ConnectionContext:
        return _ConnectionContext(self.conn)


def _run_output(text: str, *, run_id: str, duration_ms: int) -> RunOutput:
    document = AnswerDocument.create(
        document_id=f"doc-{run_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text=text,
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{run_id}",
        run_id=run_id,
        session_id="session-1",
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
    return RunOutput(
        document=document,
        attribution=attribution,
        duration_ms=duration_ms,
    )


def _final_identity(run_id: str) -> dict[str, object]:
    return {
        "response_id": None,
        "item_id": f"{run_id}:assistant",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


def test_durable_event_payload_preserves_required_nullable_response_id() -> None:
    output = _run_output("done", run_id="run-null-response", duration_ms=1)
    identity = _final_identity("run-null-response")
    answer = AnswerDocumentEvent(
        run_id="run-null-response",
        sequence=1,
        document=output.document,
        attribution=output.attribution,
        final_response_identity=identity,
    )
    terminal = RunCompletedEvent(
        run_id="run-null-response",
        sequence=2,
        output=output,
        final_response_identity=identity,
    )

    assert ChatRunEventStore._event_payload(answer)[
        "final_response_identity"
    ]["response_id"] is None
    assert ChatRunEventStore._event_payload(terminal)[
        "final_response_identity"
    ]["response_id"] is None


@pytest.mark.asyncio
async def test_durable_assistant_preview_preserves_explicit_null_phase() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    shared = {
        "run_id": "run-preview",
        "item_id": "item-preview",
        "phase": None,
        "output_index": 0,
    }
    events = [
        AssistantMessageStartedEvent(sequence=1, **shared),
        AssistantMessageDeltaEvent(
            sequence=2, delta="Visible before completion", **shared
        ),
        AssistantMessageEvent(
            sequence=3, text="Visible before completion", status="retracted", **shared
        ),
    ]
    records = await store.append_batch(
        run_id="run-preview", session_id="session-preview", events=events
    )
    assert len(records) == len(events)
    for record, event in zip(records, events, strict=True):
        assert "phase" in record.event
        assert record.event["phase"] is None
        assert type(event).model_validate(record.event) == event


@pytest.mark.asyncio
async def test_append_response_items_uses_kind_scoped_seq() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    items = [
        response_item_from_message(role="user", content="u1", run_id="run-1"),
        response_item_from_message(role="assistant", content="a1", run_id="run-1"),
    ]

    records = await store.append_response_items(
        run_id="run-1",
        session_id="session-1",
        items=items,
    )

    assert [record.item_kind for record in records] == [
        ITEM_KIND_RESPONSE_ITEM,
        ITEM_KIND_RESPONSE_ITEM,
    ]
    assert [record.seq for record in records] == [4, 5]
    sql, args = memory.conn.fetch_calls[-1]
    assert "ON CONFLICT (run_id, item_kind, seq) DO NOTHING" in sql
    assert args[3] == ITEM_KIND_RESPONSE_ITEM


@pytest.mark.asyncio
async def test_append_context_checkpoint_uses_context_checkpoint_kind(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.chat_turn_control.append_protocol_records_on_connection",
        AsyncMock(),
    )
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    checkpoint = ContextCheckpointItem(
        message="Summary",
        replacement_history=[
            response_item_from_message(role="user", content="kept", run_id="r2")
        ],
        original_item_count=6,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-compact",
    )

    records = await store.append_context_checkpoint(
        run_id="run-compact",
        session_id="session-1",
        user_id="owner",
        checkpoint=checkpoint,
    )

    assert len(records) == 1
    assert records[0].item_kind == ITEM_KIND_CONTEXT_CHECKPOINT
    assert records[0].seq == 4
    assert records[0].event["replacement_history"][0]["content"] == "kept"
    sql, args = memory.conn.fetch_calls[-1]
    assert "ON CONFLICT (run_id, item_kind, seq) DO NOTHING" in sql
    assert args[3] == ITEM_KIND_CONTEXT_CHECKPOINT


@pytest.mark.asyncio
async def test_append_context_checkpoint_rejects_run_mismatch() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    checkpoint = ContextCheckpointItem(
        message="Summary",
        replacement_history=[],
        original_item_count=0,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="different-run",
    )

    with pytest.raises(ValueError, match="created_for_run_id must match"):
        await store.append_context_checkpoint(
            run_id="run-compact",
            session_id="session-1",
            user_id="owner",
            checkpoint=checkpoint,
        )

    assert memory.conn.fetch_calls == []


@pytest.mark.asyncio
async def test_append_context_checkpoint_is_idempotent_for_same_replacement(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.chat_turn_control.append_protocol_records_on_connection",
        AsyncMock(),
    )
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    checkpoint = ContextCheckpointItem(
        message="Summary",
        replacement_history=[
            response_item_from_message(role="user", content="kept", run_id="r2")
        ],
        original_item_count=6,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-compact",
    )

    first = await store.append_context_checkpoint(
        run_id="run-compact",
        session_id="session-1",
        user_id="owner",
        checkpoint=checkpoint,
    )
    second = await store.append_context_checkpoint(
        run_id="run-compact",
        session_id="session-1",
        user_id="owner",
        checkpoint=checkpoint,
    )

    assert second == first
    assert len(memory.conn.rows) == 1


@pytest.mark.asyncio
async def test_commit_terminal_commits_items_before_terminal_atomically() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    items = [
        response_item_from_message(role="user", content="u1", run_id="run-1"),
        response_item_from_message(
            role="assistant",
            content="a1",
            run_id="run-1",
            phase="final_answer",
        ),
    ]
    terminal = RunCompletedEvent(
        run_id="run-1",
        sequence=9,
        output=_run_output("a1", run_id="run-1", duration_ms=12),
        attribution_frontier=AttributionRunSnapshot(
            run_id="run-1",
            session_id="session-1",
        ),
        final_response_identity=_final_identity("run-1"),
    )

    records = await store.commit_terminal(
        run_id="run-1",
        session_id="session-1",
        items=items,
        terminal=terminal,
    )

    assert memory.conn.transaction_count == 1
    assert [record.item_kind for record in records] == [
        ITEM_KIND_RESPONSE_ITEM,
        ITEM_KIND_RESPONSE_ITEM,
        ITEM_KIND_ATTRIBUTION_FRONTIER,
        ITEM_KIND_EMITTED_EVENT,
    ]
    assert [record.global_seq for record in records] == [1, 2, 3, 4]
    assert records[-1].event["event"] == "run_completed"
    assert records[-1].event["final_response_identity"]["response_id"] is None
    assert memory.conn.execute_calls
    assert "pg_advisory_xact_lock" in memory.conn.execute_calls[0][0]


@pytest.mark.asyncio
async def test_commit_terminal_is_idempotent_after_terminal_commit() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    terminal = RunCompletedEvent(
        run_id="run-1",
        sequence=9,
        output=_run_output("done", run_id="run-1", duration_ms=12),
        final_response_identity=_final_identity("run-1"),
    )

    items = [response_item_from_message(role="user", content="u1")]
    await store.commit_terminal(
        run_id="run-1",
        session_id="session-1",
        items=items,
        terminal=terminal,
    )
    records = await store.commit_terminal(
        run_id="run-1",
        session_id="session-1",
        items=items,
        terminal=terminal,
    )

    assert records == []


@pytest.mark.asyncio
async def test_commit_terminal_rejects_partial_response_item_insert() -> None:
    memory = _FakeMemory()
    memory.conn.max_insert_rows = 1
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    terminal = RunCompletedEvent(
        run_id="run-1",
        sequence=9,
        output=_run_output("done", run_id="run-1", duration_ms=12),
        final_response_identity=_final_identity("run-1"),
    )

    with pytest.raises(RuntimeError, match="response-item insert was incomplete"):
        await store.commit_terminal(
            run_id="run-1",
            session_id="session-1",
            items=[
                response_item_from_message(role="user", content="u1"),
                response_item_from_message(role="assistant", content="a1"),
            ],
            terminal=terminal,
        )

    assert memory.conn.transaction_depth == 0


@pytest.mark.asyncio
async def test_read_session_rollout_uses_exact_run_ids_across_inherited_sessions() -> None:
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)  # type: ignore[arg-type]
    store.list_events = AsyncMock(return_value=[])  # type: ignore[method-assign]

    records = await store.read_session_rollout(
        "session-1",
        after_seq=7,
        run_ids=("run-main", "run-live"),
        user_id="user-1",
    )

    assert records == []
    store.list_events.assert_awaited_once_with(
        session_id=None,
        after_seq=7,
        item_kinds=(
            ITEM_KIND_EMITTED_EVENT,
            ITEM_KIND_RESPONSE_ITEM,
            ITEM_KIND_CONTEXT_CHECKPOINT,
            ITEM_KIND_ATTRIBUTION_FRONTIER,
        ),
        run_ids=("run-main", "run-live"),
        user_id="user-1",
    )

@pytest.mark.asyncio
async def test_terminal_work_closure_is_atomic_and_idempotent() -> None:
    from vestry.runtime.contracts import RunInterruptedEvent, WorkActivityEvent

    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)
    activity = WorkActivityEvent(
        run_id="run-1",
        sequence=8,
        item_id="checking",
        activity_key="checking_evidence",
        status="failed",
    )
    terminal = RunInterruptedEvent(run_id="run-1", sequence=9, reason="interrupted")
    kwargs = {
        "run_id": "run-1",
        "session_id": "session-1",
        "items": [],
        "terminal": terminal,
        "preceding_events": [activity],
    }
    records = await store.commit_terminal(**kwargs)
    assert memory.conn.transaction_count == 1
    assert [record.event["event"] for record in records] == [
        "work_activity",
        "run_interrupted",
    ]
    assert [record.seq for record in records] == [8, 9]
    assert await store.commit_terminal(**kwargs) == []
    assert len(memory.conn.rows) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "updates", [{"run_id": "other-run"}, {"sequence": 7}, {"status": "started"}]
)
async def test_terminal_rejects_invalid_work_closure(updates) -> None:
    from vestry.runtime.contracts import RunInterruptedEvent, WorkActivityEvent

    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)
    activity = WorkActivityEvent(
        run_id="run-1",
        sequence=8,
        item_id="checking",
        activity_key="checking_evidence",
        status="failed",
    ).model_copy(update=updates)
    with pytest.raises(ValueError, match=r"same run|in sequence"):
        await store.commit_terminal(
            run_id="run-1",
            session_id="session-1",
            items=[],
            terminal=RunInterruptedEvent(
                run_id="run-1", sequence=9, reason="interrupted"
            ),
            preceding_events=[activity],
        )
    assert memory.conn.rows == []


@pytest.mark.asyncio
async def test_final_document_and_rollout_seal_are_one_atomic_idempotent_commit():
    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)
    output = _run_output("verified", run_id="run-1", duration_ms=12)
    identity = _final_identity("run-1")
    answer = AnswerDocumentEvent(
        run_id="run-1", sequence=8, document=output.document,
        attribution=output.attribution, final_response_identity=identity,
    )
    terminal = RunCompletedEvent(
        run_id="run-1", sequence=9, output=output, final_response_identity=identity,
    )
    kwargs = {
        "run_id": "run-1", "session_id": "session-1",
        "items": [response_item_from_message(
            role="assistant", content="verified", run_id="run-1", phase="final_answer"
        )], "terminal": terminal, "preceding_events": [answer],
    }
    records = await store.commit_terminal(**kwargs)
    assert memory.conn.transaction_count == 1
    assert [record.item_kind for record in records] == [
        "response_item", "emitted_event", "emitted_event",
    ]
    assert [record.event.get("event") for record in records] == [
        None, "answer_document", "run_completed",
    ]
    assert await store.commit_terminal(**kwargs) == []
    assert len(memory.conn.rows) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", ["terminal", "identity", "sequence", "document"])
async def test_final_document_seal_rejects_mismatched_pair(mismatch):
    from vestry.runtime.contracts import RunInterruptedEvent

    memory = _FakeMemory()
    store = ChatRunEventStore(memory=memory)
    output = _run_output("verified", run_id="run-1", duration_ms=12)
    answer = AnswerDocumentEvent(
        run_id="run-1", sequence=8, document=output.document,
        attribution=output.attribution,
        final_response_identity=_final_identity("run-1"),
    )
    terminal = RunCompletedEvent(
        run_id="run-1", sequence=9, output=output,
        final_response_identity=_final_identity("run-1"),
    )
    if mismatch == "terminal":
        terminal = RunInterruptedEvent(run_id="run-1", sequence=9, reason="interrupted")
    elif mismatch == "identity":
        answer = answer.model_copy(update={
            "final_response_identity": answer.final_response_identity.model_copy(
                update={"item_id": "different"}
            )
        })
    elif mismatch == "sequence":
        answer = answer.model_copy(update={"sequence": 7})
    else:
        answer = answer.model_copy(update={
            "document": _run_output("other", run_id="run-1", duration_ms=12).document
        })
    with pytest.raises(ValueError):
        await store.commit_terminal(
            run_id="run-1", session_id="session-1", items=[], terminal=terminal,
            preceding_events=[answer],
        )
    assert memory.conn.rows == []
