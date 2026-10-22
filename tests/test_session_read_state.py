from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest

from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.automation.service import AutomationService
from vestry.automation.triggers import schedule_trigger
from vestry.config import get_settings
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.infrastructure.runtime_store.session_read_state import (
    PostgresSessionReadStateStore,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime import (
    RunCompletedEvent,
    RunOutput,
)
from vestry.runtime.accounting_barrier import (
    RunAccountingBarrierStore,
    open_accounting_manifest,
)
from vestry.runtime.chat_run_events import ChatRunEventStore


async def _memory_service_or_skip() -> RuntimeStore:
    dsn = get_settings().runtime_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    service = RuntimeStore(
        dsn=dsn,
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
    memory: RuntimeStore,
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
            ON CONFLICT (user_id, session_id, turn_id) DO UPDATE SET
                status = EXCLUDED.status, completed_at = EXCLUDED.completed_at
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
@pytest.mark.parametrize("retry", [False, True])
async def test_deleted_automation_chat_does_not_leave_an_unreachable_badge(
    automation_db,
    retry,
) -> None:
    memory, store, user_id = automation_db
    now = datetime.now(timezone.utc)
    read_service = PostgresSessionReadStateStore(memory=memory)
    service = AutomationService(
        store=store, clock=lambda: now, session_read_store=read_service
    )
    session_ids = []
    try:
        with ledger_owner_scope(user_id):
            automation = await service.create_automation(
                user_id=user_id,
                name="Unread regression",
                instruction="Summarize recent activity.",
                triggers=schedule_trigger(
                    {
                        "kind": "cron",
                        "expression": "0 9 * * *",
                        "timezone": "Asia/Hong_Kong",
                    }
                ),
            )
            await service.run_now(user_id=user_id, automation_id=automation.id)
            claimed = await service.claim_next_run(
                worker_id="unread-test",
                user_id=user_id,
                now=now,
                lease_expires_at=now + timedelta(minutes=5),
            )
            assert claimed is not None
            session_id = claimed.attempt.session_id
            session_ids.append(session_id)
            await memory.register_session(session_id, user_id=user_id)
            async with memory._connection() as conn:
                await conn.execute(
                    """
                    UPDATE rag_session_meta
                    SET source_kind = 'automation', automation_id = $3
                    WHERE session_id = $1 AND user_id = $2
                    """,
                    session_id,
                    user_id,
                    str(automation.id),
                )
            await _append_protocol_attention(
                memory,
                user_id=user_id,
                session_id=session_id,
                turn_id=claimed.attempt.chat_run_id,
            )
            if not retry:
                await service.complete_attempt(chat_run_id=claimed.attempt.chat_run_id)
            assert await service.unread_counts(user_id=user_id) == {automation.id: 1}
            assert (
                await service.list_runs(user_id=user_id, automation_id=automation.id)
            )[0].read_state.is_unread

            if retry:
                # An old unread attempt must not contribute to the badge after
                # the current attempt has been read.
                await service.fail_attempt(
                    chat_run_id=claimed.attempt.chat_run_id, error="retry", now=now
                )
                next_time = now + timedelta(minutes=10)
                next_claim = await service.claim_next_run(
                    worker_id="retry-test",
                    user_id=user_id,
                    now=next_time,
                    lease_expires_at=next_time + timedelta(minutes=5),
                )
                assert next_claim is not None
                next_session = next_claim.attempt.session_id
                session_ids.append(next_session)
                await memory.register_session(next_session, user_id=user_id)
                next_seq = await _append_protocol_attention(
                    memory,
                    user_id=user_id,
                    session_id=next_session,
                    turn_id=next_claim.attempt.chat_run_id,
                )
                await read_service.mark_read(
                    session_id=next_session,
                    user_id=user_id,
                    through_global_seq=next_seq,
                )
                assert await service.unread_counts(user_id=user_id) == {}
                detail = await service.list_runs(
                    user_id=user_id, automation_id=automation.id
                )
                assert detail[0].read_state.session_id == next_session
                assert not detail[0].read_state.is_unread

            await service.delete_automation(
                user_id=user_id, automation_id=automation.id
            )
            chat_state = (
                await read_service.get_states([session_id], user_id=user_id)
            ).get(session_id)
            assert chat_state is not None and chat_state.is_unread
            assert await service.unread_counts(user_id=user_id) == {}
    finally:
        for session_id in session_ids:
            async with memory._connection() as conn:
                await conn.execute(
                    "DELETE FROM rag_session_meta "
                    "WHERE session_id = $1 AND user_id = $2",
                    session_id,
                    user_id,
                )


@pytest.mark.asyncio
async def test_read_cursor_advances_monotonically_over_persisted_attention_events() -> (
    None
):
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"read-user-{suffix}"
    session_id = f"read-session-{suffix}"
    service = PostgresSessionReadStateStore(memory=memory)

    try:
        await memory.register_session(session_id, user_id=user_id)
        first = await _append_protocol_attention(
            memory,
            user_id=user_id,
            session_id=session_id,
            turn_id=f"read-run-1-{suffix}",
        )

        unread = (await service.get_states([session_id], user_id=user_id)).get(
            session_id
        )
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

        delayed = await service.mark_read(
            session_id=session_id, user_id=user_id, through_global_seq=0
        )
        assert delayed.last_read_global_seq == first
        future = await service.mark_read(
            session_id=session_id, user_id=user_id, through_global_seq=first + 100
        )
        assert future.last_read_global_seq == first

        second = await _append_protocol_attention(
            memory,
            user_id=user_id,
            session_id=session_id,
            turn_id=f"read-run-2-{suffix}",
        )

        unread_again = (await service.get_states([session_id], user_id=user_id)).get(
            session_id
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
    service = PostgresSessionReadStateStore(memory=memory)

    try:
        await memory.register_session(session_id, user_id=user_id)
        progress_only = (await service.get_states([session_id], user_id=user_id)).get(
            session_id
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

        needs_attention = (await service.get_states([session_id], user_id=user_id)).get(
            session_id
        )
        assert needs_attention is not None
        assert needs_attention.latest_attention_global_seq == permission
        assert needs_attention.is_unread is True
        assert (await service.get_states([session_id], user_id="different-user")).get(
            session_id
        ) is None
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
async def test_startup_backfills_only_missing_read_cursors() -> None:
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"backfill-user-{suffix}"
    other_user_id = f"backfill-other-{suffix}"
    session_id = f"backfill-session-{suffix}"
    empty_session_id = f"backfill-empty-{suffix}"
    try:
        await memory.register_session(session_id, user_id=user_id)
        await memory.register_session(session_id, user_id=other_user_id)
        await memory.register_session(empty_session_id, user_id=user_id)
        attention = await _append_protocol_attention(
            memory, user_id=user_id, session_id=session_id,
            turn_id=f"backfill-turn-{suffix}",
        )
        await _append_protocol_attention(
            memory, user_id=other_user_id, session_id=session_id,
            turn_id=f"backfill-other-turn-{suffix}", record_kind="sidecar",
        )
        async with memory._connection() as conn:
            # Simulate historical sessions predating read-state creation.
            await conn.execute(
                "DELETE FROM chat_session_read_state WHERE user_id = $1",
                user_id,
            )
            original = await conn.fetchrow(
                "SELECT * FROM chat_session_read_state "
                "WHERE user_id = $1 AND session_id = $2",
                other_user_id, session_id,
            )
            await memory._create_table_if_needed(conn)
            states = await conn.fetch(
                "SELECT user_id, session_id, last_read_global_seq "
                "FROM chat_session_read_state WHERE user_id = $1",
                user_id,
            )
            cursors = {
                row["session_id"]: row["last_read_global_seq"] for row in states
            }
            assert cursors == {
                session_id: attention, empty_session_id: 0,
            }
            # Another owner with the same session ID retains its unread cursor
            # and timestamp, even though it has newer attention events.
            assert await conn.fetchrow(
                "SELECT * FROM chat_session_read_state "
                "WHERE user_id = $1 AND session_id = $2",
                other_user_id, session_id,
            ) == original
            await memory._create_table_if_needed(conn)
            assert await conn.fetchval(
                "SELECT last_read_global_seq FROM chat_session_read_state "
                "WHERE user_id = $1 AND session_id = $2",
                user_id, session_id,
            ) == attention
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_session_meta WHERE user_id = ANY($1::text[])",
                [user_id, other_user_id],
            )
        await memory.close()


@pytest.mark.asyncio
async def test_unread_cursor_survives_memory_service_restart() -> None:
    memory = await _memory_service_or_skip()
    suffix = uuid.uuid4().hex
    user_id = f"restart-user-{suffix}"
    session_id = f"restart-session-{suffix}"
    run_id = f"restart-run-{suffix}"
    dsn = get_settings().runtime_dsn

    await memory.register_session(session_id, user_id=user_id)
    record_sequence = await _append_protocol_attention(
        memory,
        user_id=user_id,
        session_id=session_id,
        turn_id=run_id,
    )
    await memory.close()

    restarted = RuntimeStore(
        dsn=dsn,
    )
    await restarted.initialize()
    service = PostgresSessionReadStateStore(memory=restarted)
    try:
        state = (await service.get_states([session_id], user_id=user_id)).get(
            session_id
        )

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


@pytest.mark.asyncio
async def test_automation_completion_after_read_permission_is_unread(automation_db):
    memory, store, user_id = automation_db
    now = datetime.now(timezone.utc)
    cursors = PostgresSessionReadStateStore(memory=memory)
    service = AutomationService(
        store=store, clock=lambda: now, session_read_store=cursors
    )
    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Read lifecycle",
            instruction="Review activity.",
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
        )
        await service.run_now(user_id=user_id, automation_id=automation.id)
        claimed = await service.claim_next_run(
            worker_id="read-test",
            user_id=user_id,
            now=now,
            lease_expires_at=now + timedelta(minutes=5),
        )
        session_id = claimed.attempt.session_id
        try:
            await memory.register_session(session_id, user_id=user_id)
            permission_seq = await _append_protocol_attention(
                memory,
                user_id=user_id,
                session_id=session_id,
                turn_id=claimed.attempt.chat_run_id,
                record_kind="sidecar",
            )
            await service.mark_needs_approval(
                chat_run_id=claimed.attempt.chat_run_id, reason="permission", now=now
            )
            assert await service.unread_counts(user_id=user_id) == {automation.id: 1}
            await cursors.mark_read(
                session_id=session_id,
                user_id=user_id,
                through_global_seq=permission_seq,
            )
            assert await service.unread_counts(user_id=user_id) == {}
            await _append_protocol_attention(
                memory,
                user_id=user_id,
                session_id=session_id,
                turn_id=claimed.attempt.chat_run_id,
            )
            await service.complete_attempt(
                chat_run_id=claimed.attempt.chat_run_id, now=now
            )
            runs = await service.list_runs(user_id=user_id, automation_id=automation.id)
            assert runs[0].status == "succeeded"
            assert runs[0].read_state.is_unread
            assert await service.unread_counts(user_id=user_id) == {automation.id: 1}
            await cursors.mark_read(
                session_id=session_id,
                user_id=user_id,
                through_global_seq=runs[0].read_state.latest_attention_global_seq,
            )
            assert await service.unread_counts(user_id=user_id) == {}
            assert not (
                await service.list_runs(user_id=user_id, automation_id=automation.id)
            )[0].read_state.is_unread
        finally:
            async with memory._connection() as conn:
                await conn.execute(
                    "DELETE FROM rag_session_meta "
                    "WHERE session_id = $1 AND user_id = $2",
                    session_id,
                    user_id,
                )


@pytest.mark.asyncio
async def test_local_schema_removes_legacy_read_state_without_resetting_cursors(
    automation_db,
):
    from vestry.automation.schema import ensure_automation_schema

    memory, _, user_id = automation_db
    session_id = f"migration-read-{user_id}"
    await memory.register_session(session_id, user_id=user_id)
    cursors = PostgresSessionReadStateStore(memory=memory)
    try:
        seq = await _append_protocol_attention(
            memory, user_id=user_id, session_id=session_id, turn_id=f"turn-{user_id}"
        )
        await cursors.mark_read(
            session_id=session_id, user_id=user_id, through_global_seq=seq
        )
        async with memory._connection() as conn:
            transaction = conn.transaction()
            await transaction.start()
            try:
                await conn.execute(
                    "ALTER TABLE memory.automation_runs "
                    "ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ"
                )
                # Exercise upgrade from the redundant column and idempotent startup.
                await ensure_automation_schema(conn, memory_table_schema="public")
                await ensure_automation_schema(conn, memory_table_schema="public")
                assert not await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                    "WHERE table_schema='memory' AND table_name='automation_runs' "
                    "AND column_name='reviewed_at')"
                )
                assert (
                    await conn.fetchval(
                        "SELECT last_read_global_seq FROM chat_session_read_state "
                        "WHERE session_id=$1 AND user_id=$2",
                        session_id,
                        user_id,
                    )
                    == seq
                )
            finally:
                await transaction.rollback()
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_session_meta WHERE session_id=$1 AND user_id=$2",
                session_id,
                user_id,
            )
