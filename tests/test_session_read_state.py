from __future__ import annotations

import json
import uuid

import asyncpg
import pytest

from vestry.application.services.session_read_state import SessionReadStateService
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.config import get_settings
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.session_read_state import (
    PostgresSessionReadStateRepository,
)
from vestry.runtime import (
    RunCompletedEvent,
    RunOutput,
)
from vestry.runtime.accounting_barrier import (
    RunAccountingBarrierStore,
    open_accounting_manifest,
)
from vestry.runtime.chat_run_events import ChatRunEventStore


async def _memory_service_or_skip() -> MemoryService:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    service = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=False,
    )
    await service.initialize()
    async with service._connection():
        pass
    return service


def _completed(run_id: str) -> RunCompletedEvent:
    document = AnswerDocument.create(
        document_id=f"doc-{run_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="Completed response",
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
        sequence=0,
        output=RunOutput(
            document=document,
            attribution=attribution,
        ),
        final_response_identity={
            "response_id": None,
            "item_id": f"{run_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )


async def _append_protocol_attention(
    memory: MemoryService,
    *,
    user_id: str,
    session_id: str,
    turn_id: str,
    record_kind: str = "turn_completed",
) -> int:
    payload = (
        {"turn": {"id": turn_id, "status": "completed"}}
        if record_kind == "turn_completed"
        else {
            "method": "vestry/toolPermission/requested",
            "params": {"run_id": turn_id, "call_id": "permission-1"},
        }
    )
    turn_status = "completed" if record_kind == "turn_completed" else "inProgress"
    async with memory._connection() as conn, conn.transaction():
        await conn.execute(
            """
            INSERT INTO chat_turns (
                user_id, session_id, turn_id, ordinal, kind, status,
                completed_at
            )
            VALUES (
                $1, $2, $3,
                (SELECT COALESCE(MAX(ordinal) + 1, 0)
                 FROM chat_turns WHERE user_id = $1 AND session_id = $2),
                'regular', $4,
                CASE WHEN $4 = 'completed' THEN NOW() ELSE NULL END
            )
            """,
            user_id,
            session_id,
            turn_id,
            turn_status,
        )
        sequence = int(
            await conn.fetchval(
                """
                SELECT COALESCE(MAX(sequence) + 1, 1)
                FROM chat_protocol_records
                WHERE user_id = $1 AND thread_id = $2
                """,
                user_id,
                session_id,
            )
        )
        await conn.execute(
            """
            INSERT INTO chat_protocol_records (
                user_id, thread_id, turn_id, sequence,
                source_key, source_sequence, record_kind, payload,
                context_only
            )
            VALUES ($1, $2, $3, $4, $5, 0, $6, $7::jsonb, FALSE)
            """,
            user_id,
            session_id,
            turn_id,
            sequence,
            f"test:{turn_id}:{record_kind}",
            record_kind,
            json.dumps(payload),
        )
    return sequence


@pytest.mark.asyncio
async def test_read_cursor_advances_monotonically_over_persisted_attention_events() -> (
    None
):
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"read-user-{suffix}"
    session_id = f"read-session-{suffix}"
    service = SessionReadStateService(
        repository=PostgresSessionReadStateRepository(memory=memory)
    )

    try:
        await memory.register_session(session_id, user_id=user_id)
        first = await _append_protocol_attention(
            memory,
            user_id=user_id,
            session_id=session_id,
            turn_id=f"read-run-1-{suffix}",
        )

        unread = await service.get_state(session_id=session_id, user_id=user_id)
        assert unread is not None
        assert unread.latest_attention_global_seq == first
        assert unread.last_read_global_seq == 0
        assert unread.is_unread is True

        read = await service.mark_read(
            session_id=session_id,
            user_id=user_id,
            through_global_seq=first,
        )
        assert read is not None
        assert read.last_read_global_seq == first
        assert read.is_unread is False

        second = await _append_protocol_attention(
            memory,
            user_id=user_id,
            session_id=session_id,
            turn_id=f"read-run-2-{suffix}",
        )

        unread_again = await service.get_state(
            session_id=session_id,
            user_id=user_id,
        )
        assert unread_again is not None
        assert unread_again.latest_attention_global_seq == second
        assert unread_again.last_read_global_seq == first
        assert unread_again.is_unread is True

        stale_mark = await service.mark_read(
            session_id=session_id,
            user_id=user_id,
            through_global_seq=first,
        )
        assert stale_mark is not None
        assert stale_mark.last_read_global_seq == first
        assert stale_mark.is_unread is True
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_session_meta WHERE session_id = $1 AND user_id = $2",
                session_id,
                user_id,
            )
        await memory.close()


@pytest.mark.asyncio
async def test_attention_cursor_ignores_progress_but_counts_permission_and_owner() -> (
    None
):
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"attention-user-{suffix}"
    session_id = f"attention-session-{suffix}"
    run_id = f"attention-run-{suffix}"
    service = SessionReadStateService(
        repository=PostgresSessionReadStateRepository(memory=memory)
    )

    try:
        await memory.register_session(session_id, user_id=user_id)
        progress_only = await service.get_state(
            session_id=session_id,
            user_id=user_id,
        )
        assert progress_only is not None
        assert progress_only.latest_attention_global_seq == 0
        assert progress_only.is_unread is False

        permission = await _append_protocol_attention(
            memory,
            user_id=user_id,
            session_id=session_id,
            turn_id=run_id,
            record_kind="sidecar",
        )

        needs_attention = await service.get_state(
            session_id=session_id,
            user_id=user_id,
        )
        assert needs_attention is not None
        assert needs_attention.latest_attention_global_seq == permission
        assert needs_attention.is_unread is True
        assert (
            await service.get_state(session_id=session_id, user_id="different-user")
            is None
        )
        assert (
            await service.mark_read(
                session_id=session_id,
                user_id="different-user",
                through_global_seq=permission,
            )
            is None
        )
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_session_meta WHERE session_id = $1 AND user_id = $2",
                session_id,
                user_id,
            )
        await memory.close()


@pytest.mark.asyncio
async def test_unread_cursor_survives_memory_service_restart() -> None:
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"restart-user-{suffix}"
    session_id = f"restart-session-{suffix}"
    run_id = f"restart-run-{suffix}"
    dsn = get_settings().rag_dsn

    await memory.register_session(session_id, user_id=user_id)
    record_sequence = await _append_protocol_attention(
        memory,
        user_id=user_id,
        session_id=session_id,
        turn_id=run_id,
    )
    await memory.close()

    restarted = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=False,
    )
    await restarted.initialize()
    service = SessionReadStateService(
        repository=PostgresSessionReadStateRepository(memory=restarted)
    )
    try:
        state = await service.get_state(session_id=session_id, user_id=user_id)

        assert state is not None
        assert state.latest_attention_global_seq == record_sequence
        assert state.last_read_global_seq == 0
        assert state.is_unread is True
    finally:
        async with restarted._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_session_meta WHERE session_id = $1 AND user_id = $2",
                session_id,
                user_id,
            )
        await restarted.close()


@pytest.mark.asyncio
async def test_session_deletion_removes_read_cursor_and_event_log() -> None:
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"delete-user-{suffix}"
    session_id = f"delete-session-{suffix}"
    run_id = f"delete-run-{suffix}"

    try:
        await memory.register_session(session_id, user_id=user_id)
        await ChatRunEventStore(memory=memory).commit_terminal(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            items=(),
            terminal=_completed(run_id),
        )
        await open_accounting_manifest(
            store=RunAccountingBarrierStore(memory=memory),
            user_id=user_id,
            session_id=session_id,
            run_id=run_id,
            terminal_event="run_completed",
            job_kinds=(),
        )

        await memory.delete_session(session_id, user_id=user_id)

        async with memory._connection() as conn:
            cursor_count = await conn.fetchval(
                "SELECT COUNT(*) FROM chat_session_read_state WHERE session_id = $1",
                session_id,
            )
            event_count = await conn.fetchval(
                "SELECT COUNT(*) FROM chat_run_events WHERE session_id = $1",
                session_id,
            )
            accounting_count = await conn.fetchval(
                """
                SELECT
                    (SELECT COUNT(*) FROM rag_run_accounting_barriers
                     WHERE session_id = $1)
                  + (SELECT COUNT(*) FROM rag_run_accounting_events
                     WHERE session_id = $1)
                """,
                session_id,
            )
        assert cursor_count == 0
        assert event_count == 0
        assert accounting_count == 0
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM chat_run_events WHERE session_id = $1 AND user_id = $2",
                session_id,
                user_id,
            )
            await conn.execute(
                "DELETE FROM rag_session_meta WHERE session_id = $1 AND user_id = $2",
                session_id,
                user_id,
            )
        await memory.close()
