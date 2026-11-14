from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import asyncpg
import pytest

from vestry.config import get_settings
from vestry.infrastructure.runtime_store.chat_hardcut_migration import (
    AssistantPhaseHardcutReport,
    migrate_assistant_phase_hardcut,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20260816030000_assistant_phase_hardcut_v2.sql"
MIGRATION_NAME = "20260816-assistant-phase-hardcut-v2"
V1_MIGRATION_NAME = "20260816-assistant-phase-hardcut-v1"
FAILURE_CODE = "LEGACY_FINAL_RESPONSE_IDENTITY_UNRESOLVED"
IDENTITY = {
    "response_id": None,
    "item_id": "answer-final",
    "output_index": 2,
    "provider_turn": 4,
    "phase": "final_answer",
}


def _json_object(value: Any) -> dict[str, Any]:
    parsed = json.loads(value) if isinstance(value, str) else value
    assert isinstance(parsed, dict)
    return parsed


def test_phase_hardcut_v2_is_one_archive_based_cloud_local_contract() -> None:
    migration = MIGRATION.read_text(encoding="utf-8").lower()
    bootstrap = (
        (ROOT / "supabase/bootstrap/002_memory_schema.sql")
        .read_text(encoding="utf-8")
        .lower()
    )
    local = (
        (ROOT / "vestry/infrastructure/runtime_store/chat_hardcut_migration.py")
        .read_text(encoding="utf-8")
        .lower()
    )

    for source in (migration, bootstrap):
        assert "chat_run_events_assistant_phase_required" in source
        assert "chat_run_events_final_response_identity_required" in source
        assert "chat_protocol_records_assistant_phase_required" in source
        assert "chat_protocol_records_answer_document_identity_required" in source
        assert "chat_hardcut_archive" in source
        assert "chat_hardcut_archive_migrations" in source
    assert "vestry-assistant-phase-hardcut:core:start" in migration
    assert "20260816030000_assistant_phase_hardcut_v2.sql" in local
    assert "assistant-phase-hardcut:v2" in local
    assert "quote_ident(current_schema()) || ', memory, public'" in local
    assert "legacy_event_normalization_sql" not in local
    assert "to_regclass('rag_memory_entity')" in migration
    assert "to_regclass('rag_memory_short')" in migration
    assert "to_regclass('rag_memory_long')" in migration
    assert "purge_candidates" not in migration
    assert "permanently purged" not in migration
    assert "assistant-phase-hardcut-v1" not in local


@pytest.mark.asyncio
async def test_memory_initialize_archives_before_legacy_and_provider_cutovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.infrastructure.runtime_store import (
        assistant_stream_phase_migration,
        automation_model_mode_migration,
        chat_hardcut_migration,
        deepseek_flash_vision_migration,
        deepseek_reasoning_migration,
        goal_automation_capability_migration,
        memory_v2_migration,
        responses_loop_state_migration,
    )

    memory = RuntimeStore()
    memory._schema_bootstrap_enabled = True
    calls: list[str] = []

    class Connection:
        @asynccontextmanager
        async def transaction(self):
            yield

        async def execute(self, sql: str) -> None:
            from vestry import notifications

            schema = Path(notifications.__file__).with_name("schema.sql").read_text()
            assert sql == schema
            calls.append("notifications")

    @asynccontextmanager
    async def use_connection() -> AsyncIterator[Connection]:
        yield Connection()

    async def legacy(_memory: RuntimeStore) -> bool:
        calls.append("legacy")
        return False

    async def replay(_memory: RuntimeStore) -> bool:
        calls.append("replay")
        return False

    async def phase(_memory: RuntimeStore) -> AssistantPhaseHardcutReport:
        calls.append("phase")
        return AssistantPhaseHardcutReport(applied=False)

    async def stream_phase(_memory: RuntimeStore) -> bool:
        calls.append("stream_phase")
        return True

    async def deepseek(_memory: RuntimeStore) -> bool:
        calls.append("deepseek")
        return True

    async def automation(_memory: RuntimeStore) -> bool:
        calls.append("automation")
        return True

    async def deepseek_flash_vision(_memory: RuntimeStore) -> bool:
        calls.append("deepseek_flash_vision")
        return True

    async def loop_state(_memory: RuntimeStore) -> bool:
        calls.append("loop_state_v10")
        return True

    async def goal_automation(_memory: RuntimeStore) -> bool:
        calls.append("goal_automation")
        return True

    monkeypatch.setattr(memory, "_connection", use_connection)
    monkeypatch.setattr(chat_hardcut_migration, "migrate_legacy_chat_hardcut", legacy)
    monkeypatch.setattr(
        chat_hardcut_migration,
        "migrate_canonical_replay_order",
        replay,
    )
    monkeypatch.setattr(
        chat_hardcut_migration,
        "migrate_assistant_phase_hardcut",
        phase,
    )
    monkeypatch.setattr(
        assistant_stream_phase_migration,
        "migrate_assistant_stream_phase",
        stream_phase,
    )
    monkeypatch.setattr(
        deepseek_reasoning_migration,
        "migrate_deepseek_reasoning_effort",
        deepseek,
    )
    monkeypatch.setattr(
        automation_model_mode_migration,
        "migrate_automation_model_modes",
        automation,
    )
    monkeypatch.setattr(
        deepseek_flash_vision_migration,
        "migrate_deepseek_flash_vision",
        deepseek_flash_vision,
    )
    monkeypatch.setattr(
        responses_loop_state_migration,
        "migrate_responses_loop_state_v10",
        loop_state,
    )
    monkeypatch.setattr(
        goal_automation_capability_migration,
        "migrate_goal_automation_capabilities",
        goal_automation,
    )

    for version in (11, 12, 13, 14, 15, 16):
        async def migrate(_memory, version=version):
            calls.append(f"loop_state_v{version}")
            return True
        monkeypatch.setattr(
            responses_loop_state_migration,
            f"migrate_responses_loop_state_v{version}",
            migrate,
        )
    async def native_memory(_memory):
        calls.append("memory_v2")
    monkeypatch.setattr(memory_v2_migration, "migrate_memory_v2", native_memory)

    from vestry.infrastructure.runtime_store import (
        response_history_records,
        vql_observation_migration,
    )

    async def response_history(_conn):
        calls.append("response_history")

    async def vql_observations(_conn):
        calls.append("vql_observations")
        return 0

    monkeypatch.setattr(
        response_history_records, "migrate_response_histories", response_history
    )
    monkeypatch.setattr(
        vql_observation_migration, "migrate_vql_observations", vql_observations
    )

    await memory.initialize()

    assert calls == [
        "phase",
        "stream_phase",
        "legacy",
        "replay",
        "deepseek",
        "automation",
        "deepseek_flash_vision",
        "loop_state_v10",
        "loop_state_v11",
        "loop_state_v12",
        "loop_state_v13",
        "loop_state_v14",
        "loop_state_v15",
        "loop_state_v16",
        "goal_automation",
        "memory_v2",
        "notifications",
        "response_history",
        "vql_observations",
    ]


async def _postgres_connection_or_skip() -> asyncpg.Connection:
    dsn = os.environ.get("VESTRY_TEST_RAG_POSTGRES_DSN", get_settings().runtime_dsn)
    try:
        return await asyncpg.connect(dsn, timeout=3.0)
    except Exception:
        pytest.skip("RAG PostgreSQL 16 is not available")


@asynccontextmanager
async def _isolated_schema() -> AsyncIterator[asyncpg.Connection]:
    conn = await _postgres_connection_or_skip()
    schema = f"phase_v2_{uuid.uuid4().hex}"
    try:
        await conn.execute(f'CREATE SCHEMA "{schema}"')
        await conn.execute(f'SET search_path TO "{schema}", public')
        await _create_runtime_schema(conn)
        yield conn
    finally:
        await conn.execute("RESET search_path")
        await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await conn.close()


async def _create_runtime_schema(conn: asyncpg.Connection) -> None:
    """Mirror the production columns and constraints crossed by this cutover."""

    await conn.execute(
        """
        CREATE TABLE chat_schema_migrations (
            name TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE rag_session_meta (
            session_id TEXT PRIMARY KEY,
            user_id TEXT,
            title TEXT NOT NULL,
            updated_at TIMESTAMPTZ DEFAULT NOW(),
            UNIQUE (user_id, session_id)
        );
        CREATE TABLE chat_run_events (
            global_seq BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            item_kind TEXT NOT NULL DEFAULT 'emitted_event',
            event JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            user_id TEXT
        );
        CREATE TABLE chat_turns (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            ordinal BIGINT NOT NULL CHECK (ordinal >= 0),
            kind TEXT NOT NULL CHECK (kind IN ('regular', 'automation')),
            status TEXT NOT NULL CHECK (
                status IN ('inProgress', 'completed', 'interrupted', 'failed')
            ),
            client_user_message_id TEXT,
            error JSONB,
            interrupt_requested_at TIMESTAMPTZ,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            completed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id, turn_id),
            CHECK ((status = 'failed') = (error IS NOT NULL)),
            CHECK ((status = 'inProgress') = (completed_at IS NULL))
        );
        CREATE TABLE chat_turn_inputs (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            ordinal BIGINT NOT NULL CHECK (ordinal >= 0),
            client_user_message_id TEXT,
            input JSONB NOT NULL CHECK (jsonb_typeof(input) = 'array'),
            state TEXT NOT NULL CHECK (
                state IN ('pending', 'committed', 'cancelled')
            ),
            accepted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            committed_at TIMESTAMPTZ,
            PRIMARY KEY (user_id, session_id, turn_id, ordinal),
            FOREIGN KEY (user_id, session_id, turn_id)
                REFERENCES chat_turns (user_id, session_id, turn_id)
                ON DELETE CASCADE,
            CHECK ((state = 'committed') = (committed_at IS NOT NULL))
        );
        CREATE TABLE chat_session_turn_state (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            active_turn_id TEXT,
            interrupt_requested_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id),
            FOREIGN KEY (user_id, session_id, active_turn_id)
                REFERENCES chat_turns (user_id, session_id, turn_id)
        );
        CREATE TABLE chat_protocol_records (
            user_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            sequence BIGINT NOT NULL CHECK (sequence >= 1),
            source_key TEXT NOT NULL CHECK (source_key <> ''),
            source_sequence BIGINT NOT NULL CHECK (source_sequence >= 0),
            record_kind TEXT NOT NULL CHECK (record_kind IN (
                'turn_started', 'turn_completed', 'item_started', 'item_delta',
                'item_completed', 'error', 'sidecar', 'context_marker'
            )),
            payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
            context_only BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, thread_id, sequence),
            UNIQUE (user_id, thread_id, source_key, source_sequence),
            FOREIGN KEY (user_id, thread_id, turn_id)
                REFERENCES chat_turns (user_id, session_id, turn_id)
                ON DELETE CASCADE,
            CHECK ((record_kind = 'context_marker') = context_only)
        );
        CREATE TABLE chat_protocol_thread_state (
            user_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            next_sequence BIGINT NOT NULL CHECK (next_sequence >= 1),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, thread_id)
        );
        CREATE TABLE chat_session_read_state (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            last_read_global_seq BIGINT NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id)
        );
        CREATE TABLE rag_run_accounting_barriers (
            user_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            terminal_event TEXT NOT NULL CHECK (
                terminal_event IN ('run_completed', 'run_interrupted', 'run_failed')
            ),
            terminal_global_seq BIGINT NOT NULL REFERENCES chat_run_events (
                global_seq
            ) ON DELETE RESTRICT,
            expected_job_count INTEGER NOT NULL CHECK (expected_job_count >= 0),
            manifest_fingerprint TEXT NOT NULL CHECK (
                manifest_fingerprint ~ '^sha256:[0-9a-f]{64}$'
            ),
            sealed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, run_id),
            UNIQUE (user_id, session_id, run_id)
        );
        CREATE TABLE rag_run_accounting_jobs (
            user_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            job_kind TEXT NOT NULL,
            status TEXT NOT NULL,
            registered_at TIMESTAMPTZ,
            started_at TIMESTAMPTZ,
            terminal_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, run_id, job_id),
            FOREIGN KEY (user_id, run_id)
                REFERENCES rag_run_accounting_barriers (user_id, run_id)
                ON DELETE CASCADE
        );
        CREATE TABLE rag_run_accounting_events (
            event_seq BIGSERIAL PRIMARY KEY,
            user_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            job_id TEXT,
            job_kind TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            FOREIGN KEY (user_id, session_id, run_id)
                REFERENCES rag_run_accounting_barriers (
                    user_id, session_id, run_id
                ) ON DELETE CASCADE
        );
        CREATE FUNCTION enforce_run_accounting_barrier_state()
        RETURNS TRIGGER LANGUAGE plpgsql AS $body$
        BEGIN
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        $body$;
        CREATE TRIGGER trg_run_accounting_barrier_state
        BEFORE INSERT OR UPDATE OR DELETE ON rag_run_accounting_barriers
        FOR EACH ROW EXECUTE FUNCTION enforce_run_accounting_barrier_state();
        """
    )
    await conn.execute(
        """
        CREATE TABLE rag_conversations (
            id TEXT PRIMARY KEY,
            user_id TEXT,
            session_id TEXT NOT NULL,
            query TEXT NOT NULL,
            response_summary TEXT NOT NULL,
            answer_plain_text TEXT,
            interaction_kind TEXT,
            document JSONB,
            attribution JSONB,
            success BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE rag_interaction_feedback (
            interaction_id TEXT PRIMARY KEY REFERENCES rag_conversations(id)
                ON DELETE CASCADE,
            user_id TEXT,
            session_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            vote SMALLINT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE rag_memory_short (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            query TEXT NOT NULL,
            response_summary TEXT NOT NULL,
            answer_plain_text TEXT,
            interaction_kind TEXT,
            document JSONB,
            attribution JSONB,
            success BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE rag_memory_long (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            summary TEXT NOT NULL,
            tool_runtime_state JSONB,
            created_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE rag_memory_entity (
            id TEXT PRIMARY KEY,
            entity_name TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            source_type TEXT NOT NULL,
            source_session_id TEXT,
            source_interaction_id TEXT,
            metadata JSONB DEFAULT '{}'::jsonb,
            first_seen_at TIMESTAMPTZ DEFAULT NOW(),
            last_seen_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE rag_tool_continuations (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            call_id TEXT NOT NULL,
            run_id TEXT,
            status TEXT NOT NULL CHECK (
                status IN ('pending', 'resolved', 'claimed', 'completed')
            ),
            snapshot JSONB NOT NULL,
            version BIGINT NOT NULL DEFAULT 1,
            decision_id UUID,
            resolved_at TIMESTAMPTZ,
            lease_id UUID,
            lease_expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id, call_id)
        );
        CREATE TABLE rag_intent_checkpoints (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('active', 'claimed', 'completed', 'abandoned')
            ),
            frontier_index BIGINT NOT NULL DEFAULT 0,
            checkpoint JSONB NOT NULL,
            checkpoint_hash TEXT NOT NULL,
            version BIGINT NOT NULL DEFAULT 1,
            lease_id UUID,
            lease_expires_at TIMESTAMPTZ,
            cancel_requested_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id, run_id)
        );
        CREATE TABLE rag_intent_tool_executions (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            call_id TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            provider_turn BIGINT NOT NULL,
            arguments_hash TEXT NOT NULL,
            read_only BOOLEAN NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('executing', 'completed', 'uncertain')
            ),
            lease_id UUID NOT NULL,
            output JSONB,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id, run_id, call_id),
            FOREIGN KEY (user_id, session_id, run_id)
                REFERENCES rag_intent_checkpoints (user_id, session_id, run_id)
                ON DELETE CASCADE
        );
        CREATE TABLE rag_intent_tool_execution_attempts (
            event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            attempt_id UUID NOT NULL,
            provider_call_id TEXT NOT NULL,
            journal_call_id TEXT,
            lease_id UUID NOT NULL,
            provider_turn BIGINT NOT NULL,
            tool_name TEXT NOT NULL,
            arguments_hash TEXT NOT NULL,
            semantic_key TEXT NOT NULL,
            read_only BOOLEAN NOT NULL,
            stage TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE rag_tool_result_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            interaction_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            call_id TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            arguments_hash TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            canonicalization_version TEXT NOT NULL,
            extractor_version TEXT NOT NULL,
            payload JSONB NOT NULL,
            captured_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE rag_posthoc_verifications (
            verification_id TEXT PRIMARY KEY,
            interaction_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            graph_id TEXT NOT NULL,
            graph_hash TEXT NOT NULL,
            algorithm_version TEXT NOT NULL,
            input_digest TEXT NOT NULL,
            payload JSONB NOT NULL,
            verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE rag_attribution_evaluations (
            result_id TEXT PRIMARY KEY,
            graph_id TEXT NOT NULL,
            graph_hash TEXT NOT NULL,
            run_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            document_revision INTEGER NOT NULL,
            evaluator_version TEXT NOT NULL,
            payload JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )
    await conn.execute(
        """
        CREATE TABLE automations (
            id UUID PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL
        );
        CREATE TABLE automation_runs (
            id UUID PRIMARY KEY,
            automation_id UUID NOT NULL REFERENCES automations(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL,
            trigger TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN (
                'queued', 'running', 'needs_approval', 'succeeded', 'failed',
                'cancelled'
            )),
            occurrence_key TEXT NOT NULL,
            instruction_snapshot TEXT NOT NULL,
            config_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
            grants_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb,
            trigger_evidence_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb,
            contributing_event_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            error TEXT,
            lease_owner TEXT,
            lease_expires_at TIMESTAMPTZ,
            started_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE automation_run_attempts (
            id UUID PRIMARY KEY,
            run_id UUID NOT NULL REFERENCES automation_runs(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL,
            attempt_no INTEGER NOT NULL,
            chat_run_id TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL CHECK (status IN (
                'running', 'needs_approval', 'succeeded', 'failed', 'cancelled'
            )),
            lease_owner TEXT NOT NULL,
            lease_expires_at TIMESTAMPTZ NOT NULL,
            heartbeat_at TIMESTAMPTZ NOT NULL,
            error TEXT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            completed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )


async def _add_event(
    conn: asyncpg.Connection,
    run_id: str,
    session_id: str,
    seq: int,
    event: dict[str, Any],
    *,
    item_kind: str = "emitted_event",
) -> int:
    return int(
        await conn.fetchval(
            """
            INSERT INTO chat_run_events (
                run_id, session_id, user_id, seq, item_kind, event
            ) VALUES ($1, $2, 'user-1', $3, $4, $5::jsonb)
            RETURNING global_seq
            """,
            run_id,
            session_id,
            seq,
            item_kind,
            json.dumps({"run_id": run_id, "sequence": seq, **event}),
        )
    )


async def _add_turn(
    conn: asyncpg.Connection,
    run_id: str,
    session_id: str,
    *,
    ordinal: int = 0,
    status: str = "completed",
    kind: str = "regular",
) -> None:
    completed = "NOW()" if status != "inProgress" else "NULL"
    await conn.execute(
        f"""
        INSERT INTO chat_turns (
            user_id, session_id, turn_id, ordinal, kind, status,
            client_user_message_id, started_at, completed_at
        ) VALUES (
            'user-1', $1, $2, $3, $4, $5, $2 || ':client',
            NOW() - INTERVAL '2 minutes', {completed}
        )
        """,
        session_id,
        run_id,
        ordinal,
        kind,
        status,
    )
    await conn.execute(
        """
        INSERT INTO chat_turn_inputs (
            user_id, session_id, turn_id, ordinal, client_user_message_id,
            input, state, committed_at
        ) VALUES (
            'user-1', $1, $2, 0, $2 || ':client',
            $3::jsonb, 'committed', NOW() - INTERVAL '2 minutes'
        )
        """,
        session_id,
        run_id,
        json.dumps([{"type": "text", "text": f"question for {run_id}"}]),
    )


async def _add_protocol(
    conn: asyncpg.Connection,
    session_id: str,
    run_id: str,
    *,
    source_key: str,
    source_sequence: int,
    kind: str,
    payload: dict[str, Any],
    context_only: bool = False,
) -> None:
    sequence = int(
        await conn.fetchval(
            """
            SELECT COALESCE(MAX(sequence), 0) + 1
            FROM chat_protocol_records
            WHERE user_id = 'user-1' AND thread_id = $1
            """,
            session_id,
        )
    )
    await conn.execute(
        """
        INSERT INTO chat_protocol_records (
            user_id, thread_id, turn_id, sequence, source_key,
            source_sequence, record_kind, payload, context_only
        ) VALUES ('user-1', $1, $2, $3, $4, $5, $6, $7::jsonb, $8)
        """,
        session_id,
        run_id,
        sequence,
        source_key,
        source_sequence,
        kind,
        json.dumps(payload),
        context_only,
    )
    await conn.execute(
        """
        INSERT INTO chat_protocol_thread_state (user_id, thread_id, next_sequence)
        VALUES ('user-1', $1, $2)
        ON CONFLICT (user_id, thread_id) DO UPDATE
        SET next_sequence = EXCLUDED.next_sequence
        """,
        session_id,
        sequence + 1,
    )


async def _seed_authoritative_repairs(conn: asyncpg.Connection) -> None:
    session = "thread-authority"
    run = "run-authority"
    await _add_turn(conn, run, session)
    await _add_event(
        conn,
        run,
        session,
        1,
        {"event": "assistant_message_started", "item_id": "commentary-1"},
    )
    await _add_event(
        conn,
        run,
        session,
        2,
        {
            "event": "assistant_message",
            "item_id": "commentary-1",
            "phase": "commentary",
            "text": "working",
        },
    )
    await _add_event(
        conn,
        run,
        session,
        3,
        {
            "event": "answer_document",
            "document": {"plain_text": "verified answer"},
            "final_response_identity": {
                "item_id": "answer-final",
                "phase": "commentary",
            },
        },
    )
    await _add_event(
        conn,
        run,
        session,
        3,
        {
            "type": "message",
            "role": "assistant",
            "content": "verified answer",
            **IDENTITY,
        },
        item_kind="response_item",
    )
    await _add_event(
        conn,
        run,
        session,
        4,
        {"event": "run_completed", "output": {"legacy": True}},
    )
    await _add_protocol(
        conn,
        session,
        run,
        source_key="authority-commentary-start",
        source_sequence=1,
        kind="item_started",
        payload={"item": {"type": "agentMessage", "id": "commentary-1", "text": ""}},
    )
    await _add_protocol(
        conn,
        session,
        run,
        source_key="authority-commentary-complete",
        source_sequence=2,
        kind="item_completed",
        payload={
            "item": {
                "type": "agentMessage",
                "id": "commentary-1",
                "text": "working",
                "phase": "commentary",
            }
        },
    )
    await _add_protocol(
        conn,
        session,
        run,
        source_key="authority-answer-sidecar",
        source_sequence=3,
        kind="sidecar",
        payload={"method": "vestry/answer/document", "params": {}},
    )


async def _seed_unresolved_completed(
    conn: asyncpg.Connection,
    run: str,
    session: str,
    *,
    terminal_slots: bool,
) -> int:
    await _add_turn(conn, run, session)
    started = await _add_event(
        conn, run, session, 0, {"event": "run_started", "input": "legacy"}
    )
    user = await _add_event(
        conn,
        run,
        session,
        0,
        {
            "type": "userMessage",
            "id": f"{run}:user:0",
            "content": [{"type": "text", "text": "legacy"}],
        },
        item_kind="thread_item",
    )
    output = await _add_event(
        conn,
        run,
        session,
        1,
        {"event": "assistant_message_started", "item_id": f"{run}:answer"},
    )
    terminal = await _add_event(
        conn,
        run,
        session,
        2,
        {"event": "run_completed", "output": {"legacy": True}},
    )
    await _add_protocol(
        conn,
        session,
        run,
        source_key=f"rollout:{run}:emitted_event:0",
        source_sequence=started,
        kind="turn_started",
        payload={"turn": {"id": run, "status": "inProgress"}},
    )
    await _add_protocol(
        conn,
        session,
        run,
        source_key=f"rollout:{run}:thread_item:0",
        source_sequence=user,
        kind="item_started",
        payload={"item": {"type": "userMessage", "id": f"{run}:user:0"}},
    )
    await _add_protocol(
        conn,
        session,
        run,
        source_key=f"rollout:{run}:thread_item:1",
        source_sequence=user,
        kind="item_completed",
        payload={"item": {"type": "userMessage", "id": f"{run}:user:0"}},
    )
    await _add_protocol(
        conn,
        session,
        run,
        source_key=f"rollout:{run}:assistant:0",
        source_sequence=output,
        kind="item_started",
        payload={"item": {"type": "agentMessage", "id": f"{run}:answer", "text": ""}},
    )
    if terminal_slots:
        await _add_protocol(
            conn,
            session,
            run,
            source_key=f"rollout:{run}:emitted_event:0",
            source_sequence=terminal,
            kind="turn_completed",
            payload={"turn": {"id": run, "status": "completed"}},
        )
        await _add_protocol(
            conn,
            session,
            run,
            source_key=f"rollout:{run}:emitted_event:1",
            source_sequence=terminal,
            kind="context_marker",
            payload={"markerKind": "emitted_event"},
            context_only=True,
        )
    return terminal


async def _copy_turn_to_fork(
    conn: asyncpg.Connection,
    run: str,
    source_session: str,
    fork_session: str,
) -> None:
    await _add_turn(conn, run, fork_session)
    rows = await conn.fetch(
        """
        SELECT source_key, source_sequence, record_kind, payload, context_only
        FROM chat_protocol_records
        WHERE user_id = 'user-1' AND thread_id = $1 AND turn_id = $2
        ORDER BY sequence
        """,
        source_session,
        run,
    )
    for row in rows:
        stored_payload = row["payload"]
        payload = (
            json.loads(stored_payload)
            if isinstance(stored_payload, str)
            else dict(stored_payload)
        )
        await _add_protocol(
            conn,
            fork_session,
            run,
            source_key=str(row["source_key"]),
            source_sequence=int(row["source_sequence"]),
            kind=str(row["record_kind"]),
            payload=payload,
            context_only=bool(row["context_only"]),
        )
    await _add_protocol(
        conn,
        fork_session,
        run,
        source_key=f"fork:{source_session}:{fork_session}:{run}:turn_aborted",
        source_sequence=0,
        kind="context_marker",
        payload={"type": "turn_aborted", "turnId": run},
        context_only=True,
    )


async def _seed_active_no_terminal(conn: asyncpg.Connection) -> None:
    run = "run-active"
    session = "thread-active"
    await _add_turn(conn, run, session, status="inProgress")
    await _add_event(conn, run, session, 0, {"event": "run_started"})
    await _add_event(
        conn,
        run,
        session,
        1,
        {"event": "assistant_message_started", "item_id": "active-answer"},
    )
    await conn.execute(
        """
        INSERT INTO chat_turn_inputs (
            user_id, session_id, turn_id, ordinal, input, state
        ) VALUES (
            'user-1', $1, $2, 1, '[{"type":"text","text":"steer"}]', 'pending'
        )
        """,
        session,
        run,
    )
    await conn.execute(
        """
        INSERT INTO chat_session_turn_state (
            user_id, session_id, active_turn_id
        ) VALUES ('user-1', $1, $2)
        """,
        session,
        run,
    )


async def _seed_v1_ghost(conn: asyncpg.Connection) -> None:
    run = "run-v1-ghost"
    session = "thread-v1-ghost"
    await _add_turn(conn, run, session)
    await conn.execute(
        """
        INSERT INTO chat_schema_migrations (name, applied_at)
        VALUES ($1, NOW() + INTERVAL '1 minute')
        """,
        V1_MIGRATION_NAME,
    )
    await conn.execute(
        """
        INSERT INTO chat_protocol_thread_state (user_id, thread_id, next_sequence)
        VALUES ('user-1', $1, 1)
        """,
        session,
    )
    await conn.execute(
        """
        INSERT INTO chat_session_read_state (
            user_id, session_id, last_read_global_seq
        ) VALUES ('user-1', $1, 0)
        """,
        session,
    )


async def _seed_side_state(
    conn: asyncpg.Connection,
    *,
    run: str,
    session: str,
) -> None:
    lease = uuid.uuid4()
    attempt = uuid.uuid4()
    automation_id = uuid.uuid4()
    automation_run = uuid.uuid4()
    automation_attempt = uuid.uuid4()
    await conn.execute(
        """
        INSERT INTO rag_conversations (
            id, user_id, session_id, query, response_summary,
            answer_plain_text, interaction_kind, success
        ) VALUES ($1, 'user-1', $2, 'q', 'legacy answer', 'legacy answer',
                  'chat_turn', FALSE)
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_interaction_feedback (
            interaction_id, user_id, session_id, actor, vote
        ) VALUES ($1, 'user-1', $2, 'user', 1)
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_memory_short (
            id, session_id, query, response_summary, answer_plain_text,
            interaction_kind, success
        ) VALUES ($1, $2, 'q', 'legacy answer', 'legacy answer', 'chat_turn', FALSE)
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_memory_long (id, session_id, summary, tool_runtime_state)
        VALUES ('long-' || $1, $2, 'legacy answer', '{"active":true}')
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_memory_entity (
            id, entity_name, entity_type, source_type,
            source_session_id, source_interaction_id
        ) VALUES ('entity-' || $1, 'legacy', 'fact', 'chat', $2, $1)
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_tool_continuations (
            user_id, session_id, call_id, run_id, status, snapshot
        ) VALUES ('user-1', $2, 'permission-call', $1, 'pending',
                  '{"kind":"tool_permission"}')
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_intent_checkpoints (
            user_id, session_id, run_id, status, checkpoint,
            checkpoint_hash, lease_id
        ) VALUES ('user-1', $2, $1, 'active', '{"schema_version":9}',
                  'sha256:checkpoint', $3)
        """,
        run,
        session,
        lease,
    )
    await conn.execute(
        """
        INSERT INTO rag_intent_tool_executions (
            user_id, session_id, run_id, call_id, tool_name, provider_turn,
            arguments_hash, read_only, status, lease_id
        ) VALUES ('user-1', $2, $1, 'permission-call', 'ledger_write', 1,
                  'sha256:arguments', FALSE, 'executing', $3)
        """,
        run,
        session,
        lease,
    )
    await conn.execute(
        """
        INSERT INTO rag_intent_tool_execution_attempts (
            user_id, session_id, run_id, attempt_id, provider_call_id,
            journal_call_id, lease_id, provider_turn, tool_name,
            arguments_hash, semantic_key, read_only, stage
        ) VALUES ('user-1', $2, $1, $4, 'permission-call', 'permission-call',
                  $3, 1, 'ledger_write', $5, 'semantic', FALSE, 'physical_started')
        """,
        run,
        session,
        lease,
        attempt,
        "sha256:" + ("a" * 64),
    )
    await conn.execute(
        """
        INSERT INTO rag_tool_result_snapshots (
            snapshot_id, interaction_id, user_id, session_id, run_id, call_id,
            tool_name, arguments_hash, payload_hash, canonicalization_version,
            extractor_version, payload, captured_at
        ) VALUES ('snapshot-' || $1, $1, 'user-1', $2, $1, 'permission-call',
                  'ledger_write', 'sha256:arguments', 'sha256:payload', 'v1',
                  'v1', '{}', NOW())
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_posthoc_verifications (
            verification_id, interaction_id, user_id, session_id, graph_id,
            graph_hash, algorithm_version, input_digest, payload
        ) VALUES ('verification-' || $1, $1, 'user-1', $2, 'graph', 'hash',
                  'v1', 'digest', '{}')
        """,
        run,
        session,
    )
    await conn.execute(
        """
        INSERT INTO rag_attribution_evaluations (
            result_id, graph_id, graph_hash, run_id, session_id, document_id,
            document_revision, evaluator_version, payload
        ) VALUES ('evaluation-' || $1, 'graph', 'hash', $1, $2, 'document',
                  1, 'v1', '{}')
        """,
        run,
        session,
    )
    await conn.execute(
        "INSERT INTO automations (id, user_id, name) VALUES ($1, 'user-1', 'fixture')",
        automation_id,
    )
    await conn.execute(
        """
        INSERT INTO automation_runs (
            id, automation_id, user_id, trigger, status, occurrence_key,
            instruction_snapshot, lease_owner, lease_expires_at, started_at
        ) VALUES ($1, $2, 'user-1', 'scheduled', 'running', 'fixture', 'run',
                  'worker', NOW() + INTERVAL '1 minute', NOW())
        """,
        automation_run,
        automation_id,
    )
    await conn.execute(
        """
        INSERT INTO automation_run_attempts (
            id, run_id, user_id, attempt_no, chat_run_id, status, lease_owner,
            lease_expires_at, heartbeat_at
        ) VALUES ($1, $2, 'user-1', 1, $3, 'running', 'worker',
                  NOW() + INTERVAL '1 minute', NOW())
        """,
        automation_attempt,
        automation_run,
        run,
    )


def _memory_using(
    conn: asyncpg.Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> RuntimeStore:
    memory = RuntimeStore(
        default_user_id="user-1",
    )

    @asynccontextmanager
    async def use_connection() -> AsyncIterator[asyncpg.Connection]:
        yield conn

    monkeypatch.setattr(memory, "_connection", use_connection)
    return memory


@pytest.mark.asyncio
async def test_phase_v2_repairs_only_authoritative_successes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated_schema() as conn:
        await _seed_authoritative_repairs(conn)
        report = await migrate_assistant_phase_hardcut(_memory_using(conn, monkeypatch))

        assert report.applied is True
        assert report.archived_run_count == 0
        phases = await conn.fetch(
            """
            SELECT event->>'event' AS event_name, event->>'phase' AS phase
            FROM chat_run_events
            WHERE run_id = 'run-authority'
              AND event->>'event' LIKE 'assistant_message%'
            ORDER BY global_seq
            """
        )
        assert [(row["event_name"], row["phase"]) for row in phases] == [
            ("assistant_message_started", "commentary"),
            ("assistant_message", "commentary"),
        ]
        identities = await conn.fetch(
            """
            SELECT event->'final_response_identity' AS identity
            FROM chat_run_events
            WHERE run_id = 'run-authority'
              AND event->>'event' IN ('answer_document', 'run_completed')
            ORDER BY global_seq
            """
        )
        assert [_json_object(row["identity"]) for row in identities] == [
            IDENTITY,
            IDENTITY,
        ]
        assert (
            await conn.fetchval(
                "SELECT status FROM chat_turns WHERE turn_id = 'run-authority'"
            )
            == "completed"
        )
        assert await conn.fetchval("SELECT COUNT(*) FROM chat_hardcut_archive") == 0


@pytest.mark.asyncio
async def test_phase_v2_archives_and_tombstones_every_recoverable_legacy_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated_schema() as conn:
        await _seed_authoritative_repairs(conn)
        terminal = await _seed_unresolved_completed(
            conn,
            "run-intact",
            "thread-intact",
            terminal_slots=True,
        )
        await _add_turn(
            conn,
            "run-canonical-neighbor",
            "thread-intact",
            ordinal=1,
        )
        neighbor_started = await _add_event(
            conn,
            "run-canonical-neighbor",
            "thread-intact",
            0,
            {"event": "run_started", "input": "canonical neighbor"},
        )
        neighbor_user = await _add_event(
            conn,
            "run-canonical-neighbor",
            "thread-intact",
            0,
            {
                "type": "userMessage",
                "id": "run-canonical-neighbor:user:0",
                "content": [{"type": "text", "text": "canonical neighbor"}],
            },
            item_kind="thread_item",
        )
        await _add_event(
            conn,
            "run-canonical-neighbor",
            "thread-intact",
            1,
            {
                "type": "message",
                "role": "assistant",
                "content": "canonical answer",
                **IDENTITY,
            },
            item_kind="response_item",
        )
        await _add_event(
            conn,
            "run-canonical-neighbor",
            "thread-intact",
            1,
            {
                "event": "answer_document",
                "document": {"plain_text": "canonical answer"},
                "final_response_identity": IDENTITY,
            },
        )
        neighbor_terminal = await _add_event(
            conn,
            "run-canonical-neighbor",
            "thread-intact",
            2,
            {
                "event": "run_completed",
                "output": {},
                "final_response_identity": IDENTITY,
            },
        )
        await _add_protocol(
            conn,
            "thread-intact",
            "run-canonical-neighbor",
            source_key="neighbor:start",
            source_sequence=neighbor_started,
            kind="turn_started",
            payload={"turn": {"id": "run-canonical-neighbor"}},
        )
        await _add_protocol(
            conn,
            "thread-intact",
            "run-canonical-neighbor",
            source_key="neighbor:user:0",
            source_sequence=neighbor_user,
            kind="item_started",
            payload={"item": {"type": "userMessage", "id": "neighbor-user"}},
        )
        await _add_protocol(
            conn,
            "thread-intact",
            "run-canonical-neighbor",
            source_key="neighbor:user:1",
            source_sequence=neighbor_user,
            kind="item_completed",
            payload={"item": {"type": "userMessage", "id": "neighbor-user"}},
        )
        await _add_protocol(
            conn,
            "thread-intact",
            "run-canonical-neighbor",
            source_key="neighbor:terminal:0",
            source_sequence=neighbor_terminal,
            kind="turn_completed",
            payload={"turn": {"id": "run-canonical-neighbor"}},
        )
        await _add_protocol(
            conn,
            "thread-intact",
            "run-canonical-neighbor",
            source_key="neighbor:terminal:1",
            source_sequence=neighbor_terminal,
            kind="context_marker",
            payload={"markerKind": "emitted_event"},
            context_only=True,
        )
        neighbor_before = await conn.fetchrow(
            """
            SELECT sequence, payload
            FROM chat_protocol_records
            WHERE user_id = 'user-1' AND thread_id = 'thread-intact'
              AND source_key = 'neighbor:terminal:0'
            """
        )
        assert neighbor_before is not None
        await _seed_unresolved_completed(
            conn,
            "run-missing-slots",
            "thread-missing-slots",
            terminal_slots=False,
        )
        await _seed_unresolved_completed(
            conn,
            "run-forked",
            "thread-source",
            terminal_slots=True,
        )
        await _copy_turn_to_fork(
            conn,
            "run-forked",
            "thread-source",
            "thread-fork",
        )
        await _seed_active_no_terminal(conn)
        await _seed_v1_ghost(conn)
        await _seed_side_state(
            conn,
            run="run-intact",
            session="thread-intact",
        )
        await conn.execute(
            """
            INSERT INTO rag_session_meta (session_id, user_id, title)
            VALUES ('thread-intact', 'user-1', 'fixture')
            """
        )
        await conn.execute(
            """
            INSERT INTO rag_run_accounting_barriers (
                user_id, run_id, session_id, terminal_event,
                terminal_global_seq, expected_job_count, manifest_fingerprint
            ) VALUES (
                'user-1', 'run-intact', 'thread-intact', 'run_completed',
                $1, 1, $2
            )
            """,
            terminal,
            "sha256:" + ("0" * 64),
        )
        await conn.execute(
            """
            INSERT INTO rag_run_accounting_jobs (
                user_id, run_id, job_id, job_kind, status, registered_at,
                started_at, terminal_at
            ) VALUES (
                'user-1', 'run-intact', 'shadow', 'shadow_evaluation',
                'completed', NOW(), NOW(), NOW()
            )
            """
        )
        await conn.execute(
            """
            INSERT INTO rag_run_accounting_events (
                user_id, run_id, session_id, event_type, job_id, job_kind
            ) VALUES (
                'user-1', 'run-intact', 'thread-intact', 'job_completed',
                'shadow', 'shadow_evaluation'
            )
            """,
        )

        memory = _memory_using(conn, monkeypatch)
        report = await migrate_assistant_phase_hardcut(memory)

        assert report.applied is True
        # Only the five unauthoritative lifecycles are tombstoned. The
        # canonical neighbor's original protocol rows are still archived under
        # the relation manifest before their sequence numbers are rebuilt.
        assert report.archived_run_count == 5
        assert report.prior_destructive_cutover is True
        assert report.manifest_checksum is not None
        assert report.manifest_checksum.startswith("sha256:")

        failed_runs = {
            "run-intact",
            "run-missing-slots",
            "run-forked",
            "run-active",
            "run-v1-ghost",
        }
        rows = await conn.fetch(
            """
            SELECT turn_id, session_id, status, error
            FROM chat_turns
            WHERE turn_id = ANY($1::text[])
            ORDER BY turn_id, session_id
            """,
            list(failed_runs),
        )
        assert rows
        assert {str(row["status"]) for row in rows} == {"failed"}
        assert all(
            _json_object(row["error"])["codexErrorInfo"] == "other" for row in rows
        )

        for run in failed_runs:
            assert (
                await conn.fetchval(
                    """
                SELECT COUNT(*)
                FROM chat_run_events
                WHERE run_id = $1 AND item_kind = 'emitted_event'
                  AND event->>'event' = 'run_failed'
                  AND event->'error'->>'code' = $2
                """,
                    run,
                    FAILURE_CODE,
                )
                == 1
            )
            assert (
                await conn.fetchval(
                    """
                SELECT COUNT(*) FROM chat_run_events
                WHERE run_id = $1 AND item_kind = 'emitted_event'
                  AND event->>'event' = 'run_started'
                """,
                    run,
                )
                == 1
            ), run
            assert (
                await conn.fetchval(
                    """
                SELECT COUNT(*) FROM chat_run_events
                WHERE run_id = $1 AND item_kind = 'thread_item'
                  AND event->>'type' = 'userMessage'
                """,
                    run,
                )
                == 1
            ), run
        assert (
            await conn.fetchval(
                """
            SELECT global_seq FROM chat_run_events
            WHERE run_id = 'run-intact' AND event->>'event' = 'run_failed'
            """
            )
            == terminal
        )
        assert (
            await conn.fetchval(
                """
            SELECT row_data->'event'->>'event'
            FROM chat_hardcut_archive
            WHERE migration_name = $1
              AND relation_name = 'chat_run_events'
              AND (row_data->>'global_seq')::bigint = $2
            """,
                MIGRATION_NAME,
                int(terminal),
            )
            == "run_completed"
        )
        assert (
            await conn.fetchval(
                """
            SELECT row_identity = jsonb_build_object('global_seq', $2::bigint)
            FROM chat_hardcut_archive
            WHERE migration_name = $1
              AND relation_name = 'chat_run_events'
              AND (row_data->>'global_seq')::bigint = $2
            """,
                MIGRATION_NAME,
                int(terminal),
            )
            is True
        )
        assert (
            await conn.fetchval(
                """
            SELECT row_data->>'status'
            FROM chat_hardcut_archive
            WHERE migration_name = $1 AND relation_name = 'chat_turns'
              AND row_data->>'turn_id' = 'run-active'
            """,
                MIGRATION_NAME,
            )
            == "inProgress"
        )
        assert (
            await conn.fetchval(
                """
            SELECT row_data->>'status'
            FROM chat_hardcut_archive
            WHERE migration_name = $1 AND relation_name = 'chat_turns'
              AND row_data->>'turn_id' = 'run-v1-ghost'
            """,
                MIGRATION_NAME,
            )
            == "completed"
        )

        protocol_terminals = await conn.fetch(
            """
            SELECT turn_id, thread_id,
                   COUNT(*) FILTER (WHERE record_kind = 'turn_started') AS starts,
                   COUNT(*) FILTER (WHERE record_kind = 'error') AS errors,
                   COUNT(*) FILTER (WHERE record_kind = 'turn_completed') AS terminals
            FROM chat_protocol_records
            WHERE turn_id = ANY($1::text[])
            GROUP BY turn_id, thread_id
            ORDER BY turn_id, thread_id
            """,
            list(failed_runs),
        )
        assert protocol_terminals
        assert all(int(row["starts"]) == 1 for row in protocol_terminals)
        assert all(int(row["errors"]) == 1 for row in protocol_terminals)
        assert all(int(row["terminals"]) == 1 for row in protocol_terminals)
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM chat_run_events
            WHERE run_id = ANY($1::text[])
              AND item_kind = 'emitted_event'
              AND event->>'event' LIKE 'assistant_message%'
            """,
                list(failed_runs),
            )
            == 0
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM chat_protocol_records
            WHERE turn_id = ANY($1::text[])
              AND (
                  payload->'item'->>'type' = 'agentMessage'
                  OR payload->>'method' = 'item/agentMessage/delta'
              )
            """,
                list(failed_runs),
            )
            == 0
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM chat_protocol_records
            WHERE thread_id = 'thread-fork'
              AND source_key = 'fork:thread-source:thread-fork:run-forked:turn_aborted'
              AND record_kind = 'context_marker'
            """
            )
            == 1
        )
        neighbor_after = await conn.fetchrow(
            """
            SELECT payload
            FROM chat_protocol_records
            WHERE user_id = 'user-1' AND thread_id = 'thread-intact'
              AND source_key = 'neighbor:terminal:0'
            """
        )
        thread_after = await conn.fetch(
            """
            SELECT turn_id, source_key, record_kind
            FROM chat_protocol_records
            WHERE user_id = 'user-1' AND thread_id = 'thread-intact'
            ORDER BY sequence
            """
        )
        assert neighbor_after is not None, [dict(row) for row in thread_after]
        assert _json_object(neighbor_after["payload"]) == _json_object(
            neighbor_before["payload"]
        )
        archived_neighbor = await conn.fetchrow(
            """
            SELECT row_identity, row_data, reason_code
            FROM chat_hardcut_archive
            WHERE migration_name = $1
              AND relation_name = 'chat_protocol_records'
              AND row_data->>'source_key' = 'neighbor:terminal:0'
            """,
            MIGRATION_NAME,
        )
        assert archived_neighbor is not None
        assert _json_object(archived_neighbor["row_identity"]) == {
            "user_id": "user-1",
            "thread_id": "thread-intact",
            "sequence": int(neighbor_before["sequence"]),
        }
        assert archived_neighbor["reason_code"] == "protocol_resequence"
        assert _json_object(archived_neighbor["row_data"])["payload"] == (
            _json_object(neighbor_before["payload"])
        )

        assert (
            await conn.fetchval(
                """
            SELECT state FROM chat_turn_inputs
            WHERE turn_id = 'run-active' AND ordinal = 1
            """
            )
            == "cancelled"
        )
        assert (
            await conn.fetchval(
                """
            SELECT active_turn_id FROM chat_session_turn_state
            WHERE session_id = 'thread-active'
            """
            )
            is None
        )

        assert (
            await conn.fetchval(
                """
            SELECT terminal_event FROM rag_run_accounting_barriers
            WHERE run_id = 'run-intact'
            """
            )
            == "run_failed"
        )
        assert (
            await conn.fetchval(
                """
                SELECT COUNT(*) FROM rag_run_accounting_jobs
                WHERE run_id = 'run-intact'
                """
            )
            == 1
        )
        assert (
            await conn.fetchval(
                """
                SELECT COUNT(*) FROM rag_run_accounting_events
                WHERE run_id = 'run-intact'
                """
            )
            == 1
        )

        for relation, predicate in (
            ("rag_conversations", "id = 'run-intact'"),
            ("rag_memory_short", "id = 'run-intact'"),
            ("rag_memory_long", "session_id = 'thread-intact'"),
            ("rag_memory_entity", "source_interaction_id = 'run-intact'"),
            ("rag_tool_result_snapshots", "run_id = 'run-intact'"),
            ("rag_posthoc_verifications", "interaction_id = 'run-intact'"),
            ("rag_attribution_evaluations", "run_id = 'run-intact'"),
        ):
            assert (
                await conn.fetchval(
                    f"SELECT COUNT(*) FROM {relation} WHERE {predicate}"
                )
                == 0
            )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM rag_tool_continuations
            WHERE run_id = 'run-intact'
              AND status IN ('pending', 'resolved', 'claimed')
            """
            )
            == 0
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM rag_intent_checkpoints
            WHERE run_id = 'run-intact' AND status IN ('active', 'claimed')
            """
            )
            == 0
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM rag_intent_tool_executions
            WHERE run_id = 'run-intact' AND status = 'executing'
            """
            )
            == 0
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM rag_intent_tool_execution_attempts
            WHERE run_id = 'run-intact'
            """
            )
            == 1
        )
        assert (
            await conn.fetchval(
                """
            SELECT status FROM automation_run_attempts
            WHERE chat_run_id = 'run-intact'
            """
            )
            == "failed"
        )
        assert (
            await conn.fetchval(
                """
            SELECT completed_at IS NOT NULL AND error IS NOT NULL
            FROM automation_run_attempts
            WHERE chat_run_id = 'run-intact'
            """
            )
            is True
        )
        assert (
            await conn.fetchval(
                """
            SELECT run.status
            FROM automation_runs AS run
            JOIN automation_run_attempts AS attempt ON attempt.run_id = run.id
            WHERE attempt.chat_run_id = 'run-intact'
            """
            )
            == "failed"
        )
        assert (
            await conn.fetchval(
                """
            SELECT run.lease_owner IS NULL AND run.lease_expires_at IS NULL
            FROM automation_runs AS run
            JOIN automation_run_attempts AS attempt ON attempt.run_id = run.id
            WHERE attempt.chat_run_id = 'run-intact'
            """
            )
            is True
        )

        manifest_relations = set((report.relation_manifest or {}).keys())
        assert {
            "chat_run_events",
            "chat_protocol_records",
            "chat_turns",
            "chat_turn_inputs",
            "rag_run_accounting_barriers",
            "rag_conversations",
            "rag_interaction_feedback",
            "rag_memory_short",
            "rag_memory_long",
            "rag_memory_entity",
            "rag_tool_continuations",
            "rag_intent_checkpoints",
            "rag_intent_tool_executions",
            "rag_intent_tool_execution_attempts",
            "rag_tool_result_snapshots",
            "rag_posthoc_verifications",
            "rag_attribution_evaluations",
            "automation_runs",
            "automation_run_attempts",
        } <= manifest_relations
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) = COUNT(DISTINCT row_checksum)
            FROM chat_hardcut_archive
            WHERE migration_name = $1
            """,
                MIGRATION_NAME,
            )
            is True
        )
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            await conn.execute(
                "DELETE FROM chat_hardcut_archive WHERE migration_name = $1",
                MIGRATION_NAME,
            )

        before = await conn.fetchval(
            "SELECT COUNT(*) FROM chat_hardcut_archive WHERE migration_name = $1",
            MIGRATION_NAME,
        )
        second = await migrate_assistant_phase_hardcut(memory)
        assert second == AssistantPhaseHardcutReport(applied=False)
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_hardcut_archive WHERE migration_name = $1",
                MIGRATION_NAME,
            )
            == before
        )


@pytest.mark.asyncio
async def test_phase_v2_synthesizes_missing_terminal_protocol_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated_schema() as conn:
        terminal = await _seed_unresolved_completed(
            conn,
            "run-missing-slots-only",
            "thread-missing-slots-only",
            terminal_slots=False,
        )

        report = await migrate_assistant_phase_hardcut(_memory_using(conn, monkeypatch))

        assert report.applied is True
        assert report.archived_run_count == 1
        assert (
            await conn.fetchval(
                """
            SELECT event->>'event' FROM chat_run_events
            WHERE global_seq = $1
            """,
                terminal,
            )
            == "run_failed"
        )
        terminal_records = await conn.fetch(
            """
            SELECT record_kind, source_key, source_sequence, context_only
            FROM chat_protocol_records
            WHERE thread_id = 'thread-missing-slots-only'
              AND turn_id = 'run-missing-slots-only'
              AND record_kind IN ('error', 'turn_completed')
            ORDER BY sequence
            """
        )
        assert [row["record_kind"] for row in terminal_records] == [
            "error",
            "turn_completed",
        ]
        assert [int(row["source_sequence"]) for row in terminal_records] == [
            terminal,
            terminal,
        ]
        assert all(not bool(row["context_only"]) for row in terminal_records)


@pytest.mark.asyncio
async def test_phase_v2_closes_active_turn_before_any_assistant_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated_schema() as conn:
        run = "run-active-before-assistant"
        session = "thread-active-before-assistant"
        await _add_turn(conn, run, session, status="inProgress")
        started = await _add_event(
            conn,
            run,
            session,
            0,
            {"event": "run_started", "input": "question before assistant output"},
        )
        await conn.execute(
            """
            INSERT INTO chat_session_turn_state (
                user_id, session_id, active_turn_id
            ) VALUES ('user-1', $1, $2)
            """,
            session,
            run,
        )

        report = await migrate_assistant_phase_hardcut(_memory_using(conn, monkeypatch))
        assert report.applied is True
        assert report.archived_run_count == 1
        assert (
            await conn.fetchval(
                "SELECT status FROM chat_turns WHERE turn_id = $1",
                run,
            )
            == "failed"
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM chat_run_events
            WHERE run_id = $1 AND item_kind = 'emitted_event'
              AND event->>'event' = 'run_failed'
              AND event->'error'->>'code' = $2
            """,
                run,
                FAILURE_CODE,
            )
            == 1
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM chat_run_events
            WHERE run_id = $1 AND item_kind = 'emitted_event'
              AND event->>'event' LIKE 'assistant_message%'
            """,
                run,
            )
            == 0
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*) FROM chat_run_events
            WHERE run_id = $1 AND item_kind = 'thread_item'
              AND event->>'type' = 'userMessage'
            """,
                run,
            )
            == 1
        )
        assert (
            await conn.fetchval(
                """
            SELECT active_turn_id FROM chat_session_turn_state
            WHERE user_id = 'user-1' AND session_id = $1
            """,
                session,
            )
            is None
        )
        assert (
            await conn.fetchval(
                """
            SELECT row_identity = jsonb_build_object('global_seq', $3::bigint)
            FROM chat_hardcut_archive
            WHERE migration_name = $1 AND relation_name = 'chat_run_events'
              AND row_data->>'run_id' = $2
              AND row_data->'event'->>'event' = 'run_started'
            """,
                MIGRATION_NAME,
                run,
                started,
            )
            is True
        )
        protocol = await conn.fetch(
            """
            SELECT record_kind, payload, context_only
            FROM chat_protocol_records
            WHERE user_id = 'user-1' AND thread_id = $1 AND turn_id = $2
            ORDER BY sequence
            """,
            session,
            run,
        )
        assert [str(row["record_kind"]) for row in protocol] == [
            "turn_started",
            "item_started",
            "item_completed",
            "error",
            "turn_completed",
        ]
        assert all(not bool(row["context_only"]) for row in protocol)


@pytest.mark.asyncio
async def test_phase_v2_resolves_nullable_continuations_without_guessing_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated_schema() as conn:
        cases = (
            ("run-permission-zero", "thread-permission-zero"),
            ("run-permission-one", "thread-permission-one"),
            ("run-permission-many-a", "thread-permission-many"),
            ("run-permission-many-b", "thread-permission-many"),
        )
        for run_id, session_id in cases[:-1]:
            await _seed_unresolved_completed(
                conn,
                run_id,
                session_id,
                terminal_slots=False,
            )

        # This second ambiguous owner is otherwise a canonical active request:
        # it has no phase-less assistant item, turn, checkpoint, or terminal.
        # The shared nullable continuation is the only durable edge connecting
        # it to the already-unresolved peer, so the migration must fail both
        # request owners closed instead of merely dropping the continuation.
        await _add_event(
            conn,
            "run-permission-many-b",
            "thread-permission-many",
            0,
            {"event": "run_started", "input": "ambiguous permission owner"},
        )

        await _add_event(
            conn,
            "run-permission-one",
            "thread-permission-one",
            3,
            {"event": "tool_permission_request", "call_id": "call-one"},
        )
        for run_id in ("run-permission-many-a", "run-permission-many-b"):
            await _add_event(
                conn,
                run_id,
                "thread-permission-many",
                3,
                {"event": "tool_permission_request", "call_id": "call-many"},
            )

        lease_ids = [uuid.uuid4(), uuid.uuid4(), uuid.uuid4()]
        await conn.executemany(
            """
            INSERT INTO rag_tool_continuations (
                user_id, session_id, call_id, run_id, status, snapshot,
                lease_id, lease_expires_at
            ) VALUES (
                'user-1', $1, $2, NULL, $3,
                jsonb_build_object('legacy_call', $2::text), $4,
                NOW() + INTERVAL '5 minutes'
            )
            """,
            [
                ("thread-permission-zero", "call-zero", "pending", lease_ids[0]),
                ("thread-permission-one", "call-one", "resolved", lease_ids[1]),
                ("thread-permission-many", "call-many", "claimed", lease_ids[2]),
            ],
        )

        report = await migrate_assistant_phase_hardcut(_memory_using(conn, monkeypatch))
        assert report.applied is True
        assert report.archived_run_count == 4

        continuations = await conn.fetch(
            """
            SELECT call_id, run_id, status, snapshot, lease_id, lease_expires_at
            FROM rag_tool_continuations
            ORDER BY call_id
            """
        )
        by_call = {str(row["call_id"]): row for row in continuations}
        assert set(by_call) == {"call-zero", "call-one", "call-many"}
        assert by_call["call-zero"]["run_id"] is None
        assert by_call["call-one"]["run_id"] == "run-permission-one"
        assert by_call["call-many"]["run_id"] is None
        assert all(str(row["status"]) == "completed" for row in continuations)
        assert all(_json_object(row["snapshot"]) == {} for row in continuations)
        assert all(row["lease_id"] is None for row in continuations)
        assert all(row["lease_expires_at"] is None for row in continuations)

        archived = await conn.fetch(
            """
            SELECT
                row_data->>'call_id' AS call_id,
                row_data->>'status' AS prior_status,
                row_data->>'run_id' AS prior_run_id,
                affected_run_ids,
                reason_code
            FROM chat_hardcut_archive
            WHERE migration_name = $1
              AND relation_name = 'rag_tool_continuations'
            ORDER BY call_id
            """,
            MIGRATION_NAME,
        )
        archived_by_call = {str(row["call_id"]): row for row in archived}
        assert set(archived_by_call) == {"call-zero", "call-one", "call-many"}
        assert {str(row["prior_status"]) for row in archived} == {
            "pending",
            "resolved",
            "claimed",
        }
        assert all(row["prior_run_id"] is None for row in archived)
        assert archived_by_call["call-zero"]["affected_run_ids"] == [
            "run-permission-zero"
        ]
        assert archived_by_call["call-one"]["affected_run_ids"] == [
            "run-permission-one"
        ]
        assert archived_by_call["call-many"]["affected_run_ids"] == [
            "run-permission-many-a",
            "run-permission-many-b",
        ]
        assert archived_by_call["call-zero"]["reason_code"] == (
            "unresolved_resume_state_missing_permission_authority"
        )
        assert archived_by_call["call-one"]["reason_code"] == (
            "unresolved_resume_state_unique_permission_authority"
        )
        assert archived_by_call["call-many"]["reason_code"] == (
            "unresolved_resume_state_ambiguous_permission_authority"
        )

        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*)
            FROM chat_turns
            WHERE turn_id = ANY($1::text[]) AND status = 'failed'
            """,
                [run_id for run_id, _session_id in cases],
            )
            == 4
        )
        assert (
            await conn.fetchval(
                """
            SELECT COUNT(*)
            FROM rag_tool_continuations
            WHERE status IN ('pending', 'resolved', 'claimed')
            """
            )
            == 0
        )


@pytest.mark.asyncio
async def test_phase_v2_archive_conflict_rolls_back_active_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated_schema() as conn:
        terminal = await _seed_unresolved_completed(
            conn,
            "run-conflict",
            "thread-conflict",
            terminal_slots=True,
        )
        await conn.execute(
            """
            CREATE TABLE chat_hardcut_archive (
                archive_id BIGSERIAL PRIMARY KEY,
                migration_name TEXT NOT NULL,
                relation_name TEXT NOT NULL,
                user_id TEXT,
                session_id TEXT,
                affected_run_ids TEXT[] NOT NULL,
                row_identity JSONB NOT NULL,
                row_data JSONB NOT NULL,
                reason_code TEXT NOT NULL,
                row_checksum TEXT NOT NULL,
                archived_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (migration_name, relation_name, row_identity)
            );
            CREATE TABLE chat_hardcut_archive_migrations (
                migration_name TEXT PRIMARY KEY,
                reason_code TEXT NOT NULL,
                run_count BIGINT NOT NULL,
                row_count BIGINT NOT NULL,
                relation_manifest JSONB NOT NULL,
                manifest_checksum TEXT NOT NULL,
                prior_destructive_cutover BOOLEAN NOT NULL DEFAULT FALSE,
                ghost_run_count BIGINT NOT NULL DEFAULT 0,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        await conn.execute(
            """
            INSERT INTO chat_hardcut_archive (
                migration_name, relation_name, user_id, session_id,
                affected_run_ids, row_identity, row_data, reason_code,
                row_checksum
            ) VALUES (
                $1, 'chat_run_events', 'user-1', 'thread-conflict',
                ARRAY['run-conflict'],
                jsonb_build_object('global_seq', $2::bigint),
                '{"conflicting":true}', 'wrong-before-image', $3
            )
            """,
            MIGRATION_NAME,
            terminal,
            "sha256:" + ("f" * 64),
        )

        with pytest.raises(
            asyncpg.RaiseError,
            match="archive verification failed",
        ):
            await migrate_assistant_phase_hardcut(_memory_using(conn, monkeypatch))

        assert (
            await conn.fetchval(
                """
            SELECT event->>'event' FROM chat_run_events
            WHERE global_seq = $1
            """,
                terminal,
            )
            == "run_completed"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM chat_turns WHERE turn_id = 'run-conflict'"
            )
            == "completed"
        )
        assert (
            await conn.fetchval("SELECT COUNT(*) FROM chat_hardcut_archive_migrations")
            == 0
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_schema_migrations WHERE name = $1",
                MIGRATION_NAME,
            )
            == 0
        )


@pytest.mark.asyncio
async def test_phase_v2_unprovable_owner_fails_closed_without_partial_archive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _isolated_schema() as conn:
        terminal = int(
            await conn.fetchval(
                """
                INSERT INTO chat_run_events (
                    run_id, session_id, user_id, seq, item_kind, event
                ) VALUES (
                    'run-unbound', '', '', 0, 'emitted_event',
                    '{"event":"run_completed","run_id":"run-unbound",'
                    '"sequence":0,"output":{"legacy":true}}'::jsonb
                )
                RETURNING global_seq
                """
            )
        )

        with pytest.raises(
            asyncpg.RaiseError,
            match="cannot prove lifecycle owner/session",
        ):
            await migrate_assistant_phase_hardcut(_memory_using(conn, monkeypatch))

        assert (
            await conn.fetchval(
                "SELECT event->>'event' FROM chat_run_events WHERE global_seq = $1",
                terminal,
            )
            == "run_completed"
        )
        assert (
            await conn.fetchval(
                """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = 'chat_hardcut_archive'
            )
            """
            )
            is False
        )
