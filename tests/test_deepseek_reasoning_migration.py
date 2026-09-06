from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import asyncpg
import pytest

from vestry.config import get_settings
from vestry.infrastructure.rag.deepseek_reasoning_migration import (
    deepseek_reasoning_cutover_sql,
    migrate_deepseek_reasoning_effort,
)
from vestry.infrastructure.rag.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
)
from vestry.infrastructure.rag.responses_loop_state_migration import (
    responses_loop_state_hardcut_sql,
    responses_loop_state_v11_hardcut_sql,
)
from vestry.runtime.loop_state import ResponsesLoopState

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT
    / "supabase"
    / "migrations"
    / "20260816040000_deepseek_reasoning_effort_cutover_v2.sql"
)


def test_deepseek_reasoning_cutover_covers_every_durable_mode_surface() -> None:
    migration = MIGRATION.read_text(encoding="utf-8")
    core = deepseek_reasoning_cutover_sql()
    memory = (ROOT / "vestry/infrastructure/rag/memory.py").read_text(encoding="utf-8")

    assert core in migration
    assert "CREATE TABLE IF NOT EXISTS rag_user_model_preferences" in migration
    assert "rag_user_model_preferences_owner_all" in migration
    assert "ON rag_user_model_preferences TO vestry_memory" in migration
    assert "SET LOCAL lock_timeout = '10s'" in migration
    assert "SET LOCAL statement_timeout = '10min'" in migration
    assert "canonical_deepseek_thread_mode" in core
    assert "deepseek_frontier_requires_retirement" in core
    assert "IS DISTINCT FROM '3'" in core
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text(
        encoding="utf-8"
    )
    assert "create table if not exists rag_user_model_preferences" in bootstrap
    assert "rag_user_model_preferences_owner_all" in bootstrap
    assert (
        "grant select, insert, update, delete on rag_user_model_preferences "
        "to vestry_memory"
    ) in bootstrap
    for relation in (
        "UPDATE chat_run_events",
        "UPDATE chat_thread_metadata",
        "UPDATE rag_user_model_preferences",
        "UPDATE rag_intent_tool_executions",
        "UPDATE rag_intent_checkpoints",
        "UPDATE rag_tool_continuations",
        "UPDATE automation_run_attempts",
        "UPDATE automation_runs",
    ):
        assert relation in core
    assert "SET search_path = memory, public" in migration
    assert "20260816-deepseek-reasoning-effort-v2" in migration
    assert "migrate_deepseek_reasoning_effort" in memory


class _Transaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Connection:
    def __init__(self, *, applied_markers: set[str] | None = None) -> None:
        self.applied_markers = applied_markers or set()
        self.commands: list[tuple[str, tuple[object, ...]]] = []
        self.timeouts: list[float | None] = []

    def transaction(self) -> _Transaction:
        return _Transaction()

    async def execute(
        self,
        query: str,
        *args: object,
        timeout: float | None = None,
    ) -> str:
        self.commands.append((query, args))
        self.timeouts.append(timeout)
        return "OK"

    async def fetchval(self, _query: str, *args: object) -> bool:
        return bool(args and args[0] in self.applied_markers)


class _ConnectionContext:
    def __init__(self, conn: _Connection) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Connection:
        return self.conn

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Memory:
    def __init__(self, conn: _Connection) -> None:
        self.conn = conn

    def _connection(self) -> _ConnectionContext:
        return _ConnectionContext(self.conn)


@pytest.mark.asyncio
async def test_local_cutover_is_marker_guarded_and_idempotent() -> None:
    first = _Connection(applied_markers={"20260816-deepseek-reasoning-effort-v1"})
    assert await migrate_deepseek_reasoning_effort(_Memory(first)) is True  # type: ignore[arg-type]
    assert any("canonical_deepseek_mode" in query for query, _args in first.commands)
    assert any("lock_timeout = '10s'" in query for query, _args in first.commands)
    assert any(
        "set_config('statement_timeout'" in query and args == ("600s",)
        for query, args in first.commands
    )
    assert any(
        "INSERT INTO chat_schema_migrations" in query for query, _args in first.commands
    )
    assert MIGRATION_EXECUTION_TIMEOUT_SECONDS in first.timeouts

    repeated = _Connection(
        applied_markers={"20260816-deepseek-reasoning-effort-v2"}
    )
    assert await migrate_deepseek_reasoning_effort(_Memory(repeated)) is False  # type: ignore[arg-type]
    assert not any(
        "canonical_deepseek_mode" in query for query, _args in repeated.commands
    )


async def _postgres_connection_or_skip() -> asyncpg.Connection:
    dsn = os.environ.get("VESTRY_TEST_RAG_POSTGRES_DSN", get_settings().rag_dsn)
    try:
        return await asyncpg.connect(dsn, timeout=3.0)
    except Exception:
        pytest.skip("RAG PostgreSQL not available")


async def _insert_loop_state_chat_run(
    conn: asyncpg.Connection,
    *,
    run_id: str,
    session_id: str,
    permission_call_id: str | None = None,
    ordinal: int = 0,
    install_session_state: bool = True,
    project_initial_events: bool = True,
) -> None:
    await conn.execute(
        """
        INSERT INTO chat_turns (
            user_id, session_id, turn_id, ordinal, kind, status,
            client_user_message_id, started_at
        ) VALUES ('user', $1, $2, $3, 'regular', 'inProgress', $4, NOW())
        """,
        session_id,
        run_id,
        ordinal,
        f"message-{run_id}",
    )
    await conn.execute(
        """
        INSERT INTO chat_turn_inputs (
            user_id, session_id, turn_id, ordinal,
            client_user_message_id, input, state
        ) VALUES (
            'user', $1, $2, $3, $4,
            '[{"type":"text","text":"resume"}]'::jsonb,
            'pending'
        )
        """,
        session_id,
        run_id,
        ordinal,
        f"message-{run_id}",
    )
    if install_session_state:
        await conn.execute(
            """
            INSERT INTO chat_session_turn_state (
                user_id, session_id, active_turn_id
            ) VALUES ('user', $1, $2)
            """,
            session_id,
            run_id,
        )
    await conn.execute(
        """
        INSERT INTO chat_run_events (
            run_id, session_id, user_id, seq, item_kind, event
        ) VALUES (
            $1, $2, 'user', 0, 'emitted_event',
            jsonb_build_object(
                'event', 'run_started', 'run_id', $1::text,
                'sequence', 0, 'input', 'resume'
            )
        )
        """,
        run_id,
        session_id,
    )
    if project_initial_events:
        await conn.execute(
            """
            INSERT INTO chat_protocol_records (
                user_id, thread_id, turn_id, sequence,
                source_key, source_sequence, record_kind, payload, context_only
            )
            SELECT 'user', $1, $2, 1,
                   'rollout:' || $2::text || ':emitted_event:0', global_seq,
                   'turn_started',
                   jsonb_build_object(
                       'turn', jsonb_build_object(
                           'id', $2::text, 'items', '[]'::jsonb,
                           'itemsView', 'notLoaded', 'error', NULL,
                           'status', 'inProgress', 'startedAt', NULL,
                           'completedAt', NULL, 'durationMs', NULL
                       )
                   ),
                   FALSE
            FROM chat_run_events
            WHERE run_id = $2 AND seq = 0
            """,
            session_id,
            run_id,
        )
    next_sequence = 2
    if permission_call_id is not None:
        await conn.execute(
            """
            INSERT INTO chat_run_events (
                run_id, session_id, user_id, seq, item_kind, event
            ) VALUES (
                $1, $2, 'user', 1, 'emitted_event',
                jsonb_build_object(
                    'event', 'tool_permission_request',
                    'run_id', $1::text, 'sequence', 1,
                    'call_id', $3::text, 'tool_name', 'read_data',
                    'item_id', $3::text, 'output_index', 0,
                    'provider_turn', 0
                )
            )
            """,
            run_id,
            session_id,
            permission_call_id,
        )
        if project_initial_events:
            await conn.execute(
                """
                INSERT INTO chat_protocol_records (
                    user_id, thread_id, turn_id, sequence,
                    source_key, source_sequence, record_kind,
                    payload, context_only
                )
                SELECT 'user', $1, $2, 2,
                       'rollout:' || $2::text || ':emitted_event:0', global_seq,
                       'sidecar',
                       jsonb_build_object(
                           'method', 'vestry/toolPermission/requested',
                           'params', event - 'event'
                       ),
                       FALSE
                FROM chat_run_events
                WHERE run_id = $2 AND seq = 1
                """,
                session_id,
                run_id,
            )
        next_sequence = 3
    if project_initial_events:
        await conn.execute(
            """
            INSERT INTO chat_protocol_thread_state (
                user_id, thread_id, next_sequence
            ) VALUES ('user', $1, $2)
            """,
            session_id,
            next_sequence,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "split_automation_schema",
    [True, False],
    ids=("local-layout", "cloud-layout"),
)
async def test_cutover_executes_on_disposable_local_and_cloud_layouts(
    split_automation_schema: bool,
) -> None:
    conn = await _postgres_connection_or_skip()
    suffix = uuid.uuid4().hex
    data_schema = f"deepseek_cutover_data_{suffix}"
    automation_schema = (
        f"deepseek_cutover_automation_{suffix}"
        if split_automation_schema
        else data_schema
    )
    search_path = f'"{data_schema}", "{automation_schema}", public'
    try:
        await conn.execute(f'CREATE SCHEMA "{data_schema}"')
        if split_automation_schema:
            await conn.execute(f'CREATE SCHEMA "{automation_schema}"')
        await conn.execute(
            f"""
            CREATE TABLE "{data_schema}".chat_run_events (
                global_seq BIGSERIAL PRIMARY KEY,
                run_id TEXT NOT NULL DEFAULT 'model-history',
                session_id TEXT NOT NULL DEFAULT 'model-history',
                user_id TEXT,
                seq INTEGER NOT NULL DEFAULT 0,
                item_kind TEXT NOT NULL DEFAULT 'emitted_event',
                event JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE (run_id, item_kind, seq)
            );
            CREATE UNIQUE INDEX chat_run_events_one_terminal
                ON "{data_schema}".chat_run_events (run_id)
                WHERE item_kind = 'emitted_event'
                  AND event->>'event' IN (
                      'run_completed', 'run_interrupted', 'run_failed'
                  );
            CREATE TABLE "{data_schema}".chat_turns (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                ordinal BIGINT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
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
            CREATE TABLE "{data_schema}".chat_turn_inputs (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                ordinal BIGINT NOT NULL,
                client_user_message_id TEXT,
                input JSONB NOT NULL,
                state TEXT NOT NULL,
                accepted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                committed_at TIMESTAMPTZ,
                PRIMARY KEY (user_id, session_id, turn_id, ordinal),
                FOREIGN KEY (user_id, session_id, turn_id)
                    REFERENCES "{data_schema}".chat_turns
                        (user_id, session_id, turn_id)
                    ON DELETE CASCADE,
                CHECK ((state = 'committed') = (committed_at IS NOT NULL))
            );
            CREATE TABLE "{data_schema}".chat_session_turn_state (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                active_turn_id TEXT,
                interrupt_requested_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id),
                FOREIGN KEY (user_id, session_id, active_turn_id)
                    REFERENCES "{data_schema}".chat_turns
                        (user_id, session_id, turn_id)
            );
            CREATE TABLE "{data_schema}".chat_protocol_records (
                user_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                turn_id TEXT NOT NULL,
                sequence BIGINT NOT NULL CHECK (sequence >= 1),
                source_key TEXT NOT NULL,
                source_sequence BIGINT NOT NULL,
                record_kind TEXT NOT NULL,
                payload JSONB NOT NULL,
                context_only BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, thread_id, sequence),
                UNIQUE (user_id, thread_id, source_key, source_sequence),
                FOREIGN KEY (user_id, thread_id, turn_id)
                    REFERENCES "{data_schema}".chat_turns
                        (user_id, session_id, turn_id)
                    ON DELETE CASCADE,
                CHECK ((record_kind = 'context_marker') = context_only)
            );
            CREATE TABLE "{data_schema}".chat_protocol_thread_state (
                user_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                next_sequence BIGINT NOT NULL CHECK (next_sequence >= 1),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, thread_id)
            );
            CREATE TABLE "{data_schema}".chat_thread_metadata (
                label TEXT PRIMARY KEY,
                metadata JSONB NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE "{data_schema}".rag_intent_checkpoints (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                status TEXT NOT NULL,
                frontier_index BIGINT NOT NULL DEFAULT 0,
                checkpoint JSONB NOT NULL,
                checkpoint_hash TEXT NOT NULL,
                lease_id UUID,
                lease_expires_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id, run_id)
            );
            CREATE TABLE "{data_schema}".rag_intent_tool_executions (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id, run_id)
            );
            CREATE TABLE "{data_schema}".rag_tool_continuations (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                call_id TEXT NOT NULL,
                run_id TEXT,
                status TEXT NOT NULL,
                snapshot JSONB NOT NULL,
                version BIGINT NOT NULL,
                resolved_at TIMESTAMPTZ,
                lease_id UUID,
                lease_expires_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                PRIMARY KEY (user_id, session_id, call_id)
            );
            CREATE TABLE "{data_schema}".rag_user_model_preferences (
                actor TEXT PRIMARY KEY,
                payload JSONB NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE "{automation_schema}".automations (
                status TEXT NOT NULL,
                execution_config JSONB NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE "{automation_schema}".automation_runs (
                id UUID PRIMARY KEY,
                user_id TEXT NOT NULL,
                status TEXT NOT NULL,
                config_snapshot JSONB NOT NULL,
                error TEXT,
                lease_owner TEXT,
                lease_expires_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE TABLE "{automation_schema}".automation_run_attempts (
                id UUID PRIMARY KEY,
                run_id UUID NOT NULL,
                user_id TEXT NOT NULL,
                chat_run_id TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT,
                lease_expires_at TIMESTAMPTZ NOT NULL,
                completed_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        await conn.execute("SELECT set_config('search_path', $1, false)", search_path)
        await conn.execute(
            "INSERT INTO chat_run_events (event) VALUES ($1::jsonb)",
            json.dumps(
                {"metadata": {"model_profile_id": "deepseek-v4-flash-effort-none"}}
            ),
        )
        await conn.execute(
            "INSERT INTO chat_thread_metadata (label, metadata) "
            "VALUES ('profile-authority', $1::jsonb)",
            json.dumps(
                {
                    "modelProvider": "glm",
                    "modelProfileId": "deepseek-v4-pro-effort-xhigh",
                    "model": "deepseek-v4-flash",
                    "reasoningEffort": "low",
                }
            ),
        )
        await conn.execute(
            "INSERT INTO chat_thread_metadata (label, metadata) "
            "VALUES ('legacy-fields', $1::jsonb)",
            json.dumps(
                {
                    "modelProvider": "deepseek",
                    "model": "deepseek-v4-flash",
                    "reasoningEffort": "xhigh",
                }
            ),
        )
        await conn.execute(
            "INSERT INTO rag_user_model_preferences (actor, payload) "
            "VALUES ('actor', $1::jsonb)",
            json.dumps(
                {
                    "slots": {
                        "scout": {
                            "provider": "glm",
                            "model": "glm-5.2",
                            "mode": "deepseek-v4-flash-effort-medium",
                            "enabled": True,
                        },
                        "formula": {
                            "provider": "deepseek",
                            "model": "deepseek-v4-pro",
                            "mode": "deepseek-v4-pro-effort-minimal",
                        }
                    }
                }
            ),
        )
        await conn.execute(
            """
            INSERT INTO chat_turns (
                user_id, session_id, turn_id, ordinal, kind, status,
                client_user_message_id, started_at
            ) VALUES
                (
                    'user', 'thread-v2', 'schema-v2', 0, 'regular',
                    'inProgress', 'message-v2', NOW() - interval '1 minute'
                ),
                (
                    'user', 'ambiguous', 'ambiguous-a', 0, 'regular',
                    'inProgress', NULL, NOW() - interval '2 minutes'
                ),
                (
                    'user', 'ambiguous', 'ambiguous-b', 1, 'regular',
                    'inProgress', NULL, NOW() - interval '1 minute'
                );
            INSERT INTO chat_turn_inputs (
                user_id, session_id, turn_id, ordinal,
                client_user_message_id, input, state
            ) VALUES (
                'user', 'thread-v2', 'schema-v2', 0, 'message-v2',
                '[{"type":"text","text":"continue"}]'::jsonb,
                'pending'
            );
            INSERT INTO chat_session_turn_state (
                user_id, session_id, active_turn_id, interrupt_requested_at
            ) VALUES
                ('user', 'thread-v2', 'schema-v2', NOW()),
                ('user', 'ambiguous', 'ambiguous-a', NOW());
            INSERT INTO chat_run_events (
                run_id, session_id, user_id, seq, item_kind, event
            ) VALUES
                (
                    'schema-v2', 'thread-v2', 'user', 0,
                    'emitted_event',
                    '{"event":"run_started","run_id":"schema-v2",'
                    '"sequence":0,"input":"continue"}'::jsonb
                ),
                (
                    'schema-v2', 'thread-v2', 'user', 1,
                    'emitted_event',
                    '{"event":"tool_permission_request",'
                    '"run_id":"schema-v2","sequence":1,'
                    '"call_id":"call-v2","tool_name":"quant_eval_formula",'
                    '"item_id":"call-v2","output_index":0,'
                    '"provider_turn":1}'::jsonb
                ),
                (
                    'ambiguous-a', 'ambiguous', 'user', 0,
                    'emitted_event',
                    '{"event":"tool_permission_request",'
                    '"run_id":"ambiguous-a","sequence":0,'
                    '"call_id":"call-ambiguous","tool_name":"search"}'::jsonb
                ),
                (
                    'ambiguous-b', 'ambiguous', 'user', 0,
                    'emitted_event',
                    '{"event":"tool_permission_request",'
                    '"run_id":"ambiguous-b","sequence":0,'
                    '"call_id":"call-ambiguous","tool_name":"search"}'::jsonb
                );
            INSERT INTO chat_protocol_records (
                user_id, thread_id, turn_id, sequence,
                source_key, source_sequence, record_kind,
                payload, context_only
            )
            SELECT 'user', 'thread-v2', 'schema-v2', 1,
                   'rollout:schema-v2:emitted_event:0', global_seq,
                   'turn_started',
                   jsonb_build_object(
                       'turn', jsonb_build_object(
                           'id', 'schema-v2', 'items', '[]'::jsonb,
                           'itemsView', 'notLoaded', 'error', NULL,
                           'status', 'inProgress', 'startedAt', NULL,
                           'completedAt', NULL, 'durationMs', NULL
                       )
                   ),
                   FALSE
            FROM chat_run_events
            WHERE run_id = 'schema-v2' AND seq = 0;
            INSERT INTO chat_protocol_records (
                user_id, thread_id, turn_id, sequence,
                source_key, source_sequence, record_kind,
                payload, context_only
            )
            SELECT 'user', 'thread-v2', 'schema-v2', 2,
                   'rollout:schema-v2:emitted_event:0', global_seq,
                   'sidecar',
                   jsonb_build_object(
                       'method', 'vestry/toolPermission/requested',
                       'params', event - 'event'
                   ),
                   FALSE
            FROM chat_run_events
            WHERE run_id = 'schema-v2' AND seq = 1;
            INSERT INTO chat_protocol_thread_state (
                user_id, thread_id, next_sequence
            ) VALUES ('user', 'thread-v2', 3);
            """
        )
        await conn.execute(
            """
            INSERT INTO automation_runs (
                id, user_id, status, config_snapshot, lease_owner,
                lease_expires_at
            ) VALUES
                ('00000000-0000-0000-0000-000000000001', 'user', 'running',
                    '{}'::jsonb, 'worker', NOW() + interval '1 hour'),
                ('00000000-0000-0000-0000-000000000002', 'user', 'running',
                    '{}'::jsonb, 'worker', NOW() + interval '1 hour')
            """
        )
        await conn.execute(
            """
            INSERT INTO automation_run_attempts (
                id, run_id, user_id, chat_run_id, status, lease_expires_at
            ) VALUES
                ('10000000-0000-0000-0000-000000000001',
                    '00000000-0000-0000-0000-000000000001',
                    'user', 'schema-v2', 'running', NOW() + interval '1 hour'),
                ('10000000-0000-0000-0000-000000000002',
                    '00000000-0000-0000-0000-000000000002',
                    'user', 'schema-v3', 'running', NOW() + interval '1 hour')
            """
        )
        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, checkpoint, checkpoint_hash
            ) VALUES ('user', 'thread', 'legacy', 'active', $1::jsonb, 'old-hash')
            """,
            json.dumps(
                {
                    "provider": "deepseek",
                    "provider_options": {"reasoning_effort": "medium"},
                }
            ),
        )
        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, checkpoint, checkpoint_hash
            ) VALUES
                ('user', 'thread-v2', 'schema-v2', 'claimed', $1::jsonb, 'v2'),
                ('user', 'thread-v3', 'schema-v3', 'active', $2::jsonb, 'v3'),
                ('user', 'history', 'completed', 'completed', $3::jsonb, 'done'),
                ('user', 'mixed-reverse', 'intent-v2-permission-v3',
                    'active', $4::jsonb, 'mixed')
            """,
            json.dumps(
                {
                    "provider": "deepseek",
                    "provider_options": {"reasoning_effort": "high"},
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "provider_options": {"reasoning_effort": "high"},
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "provider_options": {"reasoning_effort": "medium"},
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "provider_options": {"reasoning_effort": "high"},
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 2,
                    },
                }
            ),
        )
        await conn.execute(
            """
            INSERT INTO rag_intent_tool_executions (
                user_id, session_id, run_id, status
            ) VALUES
                ('user', 'thread', 'legacy', 'executing'),
                ('user', 'thread-v2', 'schema-v2', 'executing'),
                ('user', 'thread-v3', 'schema-v3', 'executing'),
                ('user', 'history', 'completed', 'executing'),
                ('user', 'mixed-reverse', 'intent-v2-permission-v3',
                    'executing')
            """
        )
        await conn.execute(
            """
            INSERT INTO rag_tool_continuations (
                user_id, session_id, call_id, run_id, status, snapshot, version
            ) VALUES
                ('user', 'thread-v2', 'call-v2', NULL,
                    'pending', $1::jsonb, 1),
                ('user', 'runtime-options', 'call-options', 'runtime-options',
                    'resolved', $2::jsonb, 1),
                ('user', 'thread-v3', 'call-v3', 'schema-v3',
                    'claimed', $3::jsonb, 1),
                ('user', 'history', 'call-done', 'completed',
                    'completed', $4::jsonb, 7),
                ('user', 'mixed-reverse', 'call-mixed',
                    'intent-v2-permission-v3', 'pending', $5::jsonb, 1),
                ('user', 'orphan', 'call-orphan', NULL,
                    'pending', $6::jsonb, 1),
                ('user', 'ambiguous', 'call-ambiguous', NULL,
                    'pending', $7::jsonb, 1)
            """,
            json.dumps(
                {
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 2,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "runtime_metadata": {
                        "provider_options": {"thinking": False}
                    },
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "runtime_metadata": {
                        "provider_options": {"reasoning_effort": "high"}
                    },
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "runtime_metadata": {
                        "provider_options": {"thinking": False}
                    },
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 2,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "runtime_metadata": {
                        "provider_options": {"reasoning_effort": "high"}
                    },
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 2,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 2,
                    },
                }
            ),
        )

        async with conn.transaction():
            await conn.execute("SET LOCAL lock_timeout = '10s'")
            await conn.execute("SET LOCAL statement_timeout = '10min'")
            assert await conn.fetchval("SHOW lock_timeout") == "10s"
            assert await conn.fetchval("SHOW statement_timeout") == "10min"
            await conn.execute(deepseek_reasoning_cutover_sql())

        assert (
            await conn.fetchval(
                "SELECT event #>> '{metadata,model_profile_id}' "
                "FROM chat_run_events WHERE event ? 'metadata'"
            )
            == "deepseek-v4-flash-effort-low"
        )
        assert (
            await conn.fetchval(
                "SELECT metadata->>'modelProfileId' FROM chat_thread_metadata "
                "WHERE label = 'profile-authority'"
            )
            == "deepseek-v4-pro-effort-high"
        )
        assert (
            await conn.fetchval(
                "SELECT metadata->>'modelProvider' FROM chat_thread_metadata "
                "WHERE label = 'profile-authority'"
            )
            == "deepseek"
        )
        assert (
            await conn.fetchval(
                "SELECT metadata->>'model' FROM chat_thread_metadata "
                "WHERE label = 'profile-authority'"
            )
            == "deepseek-v4-pro"
        )
        assert (
            await conn.fetchval(
                "SELECT metadata->>'reasoningEffort' FROM chat_thread_metadata "
                "WHERE label = 'profile-authority'"
            )
            == "high"
        )
        assert (
            await conn.fetchval(
                "SELECT metadata->>'modelProfileId' FROM chat_thread_metadata "
                "WHERE label = 'legacy-fields'"
            )
            == "deepseek-v4-flash-effort-high"
        )
        assert (
            await conn.fetchval(
                "SELECT payload #>> '{slots,scout,mode}' "
                "FROM rag_user_model_preferences"
            )
            == "deepseek-v4-flash-effort-high"
        )
        assert (
            await conn.fetchval(
                "SELECT payload #>> '{slots,scout,provider}' "
                "FROM rag_user_model_preferences"
            )
            == "deepseek"
        )
        assert (
            await conn.fetchval(
                "SELECT payload #>> '{slots,scout,model}' "
                "FROM rag_user_model_preferences"
            )
            == "deepseek-v4-flash"
        )
        assert (
            await conn.fetchval(
                "SELECT payload #>> '{slots,formula,mode}' "
                "FROM rag_user_model_preferences"
            )
            == "deepseek-v4-pro-effort-low"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_tool_executions "
                "WHERE run_id = 'legacy'"
            )
            == "uncertain"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'legacy'"
            )
            == "abandoned"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'schema-v2'"
            )
            == "abandoned"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_tool_executions "
                "WHERE run_id = 'schema-v2'"
            )
            == "uncertain"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'intent-v2-permission-v3'"
            )
            == "abandoned"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_tool_executions "
                "WHERE run_id = 'intent-v2-permission-v3'"
            )
            == "uncertain"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'schema-v3'"
            )
            == "active"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_tool_executions "
                "WHERE run_id = 'schema-v3'"
            )
            == "executing"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'completed'"
            )
            == "completed"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_tool_executions "
                "WHERE run_id = 'completed'"
            )
            == "executing"
        )
        continuation_states = {
            str(row["call_id"]): (str(row["status"]), int(row["version"]))
            for row in await conn.fetch(
                "SELECT call_id, status, version FROM rag_tool_continuations"
            )
        }
        assert continuation_states["call-v2"] == ("completed", 2)
        assert continuation_states["call-options"] == ("completed", 2)
        assert continuation_states["call-v3"] == ("claimed", 1)
        assert continuation_states["call-done"] == ("completed", 7)
        assert continuation_states["call-mixed"] == ("completed", 2)
        assert continuation_states["call-orphan"] == ("completed", 2)
        assert continuation_states["call-ambiguous"] == ("completed", 2)
        assert (
            await conn.fetchval(
                "SELECT run_id FROM rag_tool_continuations "
                "WHERE call_id = 'call-v2'"
            )
            == "schema-v2"
        )
        assert (
            await conn.fetchval(
                "SELECT snapshot #>> "
                "'{migration_retirement,matched_run_count}' "
                "FROM rag_tool_continuations WHERE call_id = 'call-orphan'"
            )
            == "0"
        )
        assert (
            await conn.fetchval(
                "SELECT snapshot #>> "
                "'{migration_retirement,matched_run_count}' "
                "FROM rag_tool_continuations "
                "WHERE call_id = 'call-ambiguous'"
            )
            == "2"
        )
        assert (
            await conn.fetchval(
                "SELECT run_id FROM rag_tool_continuations "
                "WHERE call_id = 'call-ambiguous'"
            )
            is None
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_run_events "
                "WHERE run_id IN ('ambiguous-a', 'ambiguous-b') "
                "AND event->>'event' = 'tool_permission_resolved' "
                "AND event->>'decision' = 'deny'"
            )
            == 2
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_run_events "
                "WHERE run_id IN ('ambiguous-a', 'ambiguous-b') "
                "AND event->>'event' = 'run_failed'"
            )
            == 2
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_turns "
                "WHERE turn_id IN ('ambiguous-a', 'ambiguous-b') "
                "AND status = 'failed'"
            )
            == 2
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_protocol_records "
                "WHERE turn_id IN ('ambiguous-a', 'ambiguous-b') "
                "AND record_kind = 'turn_completed' "
                "AND payload #>> '{turn,status}' = 'failed'"
            )
            == 2
        )
        assert (
            await conn.fetchval(
                "SELECT event->>'decision' FROM chat_run_events "
                "WHERE run_id = 'schema-v2' "
                "AND event->>'event' = 'tool_permission_resolved'"
            )
            == "deny"
        )
        assert (
            await conn.fetchval(
                "SELECT event->>'event' FROM chat_run_events "
                "WHERE run_id = 'schema-v2' "
                "AND event->>'event' = 'run_failed'"
            )
            == "run_failed"
        )
        failed_turn = await conn.fetchrow(
            "SELECT status, error, completed_at FROM chat_turns "
            "WHERE user_id = 'user' AND session_id = 'thread-v2' "
            "AND turn_id = 'schema-v2'"
        )
        assert failed_turn is not None
        assert str(failed_turn["status"]) == "failed"
        assert failed_turn["completed_at"] is not None
        failed_error = (
            json.loads(failed_turn["error"])
            if isinstance(failed_turn["error"], str)
            else dict(failed_turn["error"])
        )
        assert failed_error["codexErrorInfo"] == "other"
        assert (
            await conn.fetchval(
                "SELECT active_turn_id FROM chat_session_turn_state "
                "WHERE user_id = 'user' AND session_id = 'thread-v2'"
            )
            is None
        )
        assert (
            await conn.fetchval(
                "SELECT state FROM chat_turn_inputs "
                "WHERE user_id = 'user' AND session_id = 'thread-v2' "
                "AND turn_id = 'schema-v2'"
            )
            == "cancelled"
        )
        projected_terminal = [
            (
                str(row["record_kind"]),
                json.loads(row["payload"])
                if isinstance(row["payload"], str)
                else dict(row["payload"]),
            )
            for row in await conn.fetch(
                "SELECT record_kind, payload FROM chat_protocol_records "
                "WHERE user_id = 'user' AND thread_id = 'thread-v2' "
                "AND turn_id = 'schema-v2' ORDER BY sequence"
            )
        ]
        assert any(
            kind == "sidecar"
            and payload.get("method") == "vestry/toolPermission/resolved"
            for kind, payload in projected_terminal
        )
        assert projected_terminal[-2][0] == "error"
        assert projected_terminal[-1][0] == "turn_completed"
        assert projected_terminal[-1][1]["turn"]["status"] == "failed"
        assert (
            await conn.fetchval(
                "SELECT next_sequence FROM chat_protocol_thread_state "
                "WHERE user_id = 'user' AND thread_id = 'thread-v2'"
            )
            == 6
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM automation_runs "
                "WHERE id = '00000000-0000-0000-0000-000000000001'"
            )
            == "failed"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM automation_run_attempts "
                "WHERE chat_run_id = 'schema-v2'"
            )
            == "failed"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM automation_runs "
                "WHERE id = '00000000-0000-0000-0000-000000000002'"
            )
            == "running"
        )

        # The loop-state hard-cut runs after the provider/model cutovers. A
        # canonical DeepSeek continuation still cannot resume when its shared
        # runtime loop state is v9; the same rule applies to every provider and
        # to the private permission frontier.
        await _insert_loop_state_chat_run(
            conn,
            run_id="loop-v9-deepseek",
            session_id="loop-v9-deepseek-session",
        )
        await _insert_loop_state_chat_run(
            conn,
            run_id="loop-v9-qwen",
            session_id="loop-v9-qwen-session",
        )
        await _insert_loop_state_chat_run(
            conn,
            run_id="loop-v9-permission",
            session_id="loop-v9-permission-session",
            permission_call_id="call-loop-v9",
        )
        await _insert_loop_state_chat_run(
            conn,
            run_id="loop-v10",
            session_id="loop-v10-session",
            permission_call_id="call-loop-v10",
        )
        invalid_checkpoint_payloads: dict[str, object] = {
            "loop-missing-state": {
                "phase": "frontier",
                "frontier_index": 1,
            },
            "loop-null-state": {
                "phase": "frontier",
                "frontier_index": 1,
                "loop_state": None,
            },
            "loop-scalar-checkpoint": 42,
            "loop-string-v10": {
                "phase": "frontier",
                "frontier_index": 1,
                "loop_state": {
                    "schema_version": "10",
                    "force_final_synthesis": False,
                },
            },
            "loop-missing-force": {
                "phase": "frontier",
                "frontier_index": 1,
                "loop_state": {"schema_version": 10},
            },
            "loop-v10-legacy-key": {
                "phase": "frontier",
                "frontier_index": 1,
                "loop_state": {
                    "schema_version": 10,
                    "force_final_synthesis": False,
                    "emitted_source_urls": [],
                },
            },
            "loop-admission-column-conflict": {
                "phase": "admitted",
                "frontier_index": 0,
            },
        }
        for retired_run, checkpoint_payload in invalid_checkpoint_payloads.items():
            session_id = f"{retired_run}-session"
            await _insert_loop_state_chat_run(
                conn,
                run_id=retired_run,
                session_id=session_id,
            )
            await conn.execute(
                """
                INSERT INTO rag_intent_checkpoints (
                    user_id, session_id, run_id, status, frontier_index,
                    checkpoint, checkpoint_hash
                ) VALUES ('user', $1, $2, 'active', 1, $3::jsonb, $4)
                """,
                session_id,
                retired_run,
                json.dumps(checkpoint_payload),
                f"{retired_run}-hash",
            )

        # Admission is the only live checkpoint without a loop state. Both a
        # missing key and explicit JSON null are canonical at table frontier 0.
        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, frontier_index,
                checkpoint, checkpoint_hash
            ) VALUES
                ('user', 'loop-admitted-missing-session',
                    'loop-admitted-missing', 'active', 0,
                    '{"phase":"admitted","frontier_index":0}'::jsonb,
                    'loop-admitted-missing-hash'),
                ('user', 'loop-admitted-null-session',
                    'loop-admitted-null', 'claimed', 0,
                    jsonb_build_object(
                        'phase', 'admitted', 'frontier_index', 0,
                        'loop_state', NULL
                    ),
                    'loop-admitted-null-hash')
            """
        )
        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, frontier_index,
                checkpoint, checkpoint_hash
            ) VALUES
                ('user', 'loop-v9-deepseek-session', 'loop-v9-deepseek',
                    'active', 1, $1::jsonb, 'loop-v9-deepseek-hash'),
                ('user', 'loop-v9-qwen-session', 'loop-v9-qwen',
                    'claimed', 1, $2::jsonb, 'loop-v9-qwen-hash'),
                ('user', 'loop-v10-session', 'loop-v10',
                    'active', 1, $3::jsonb, 'loop-v10-hash'),
                ('user', 'loop-history-session', 'loop-history',
                    'completed', 1, $4::jsonb, 'loop-history-hash')
            """,
            json.dumps(
                {
                    "schema_version": 6,
                    "phase": "frontier",
                    "frontier_index": 1,
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                    "loop_state": {"schema_version": 9},
                }
            ),
            json.dumps(
                {
                    "schema_version": 6,
                    "phase": "frontier",
                    "frontier_index": 1,
                    "provider": "qwen",
                    "loop_state": {"schema_version": 9},
                }
            ),
            json.dumps(
                {
                    "schema_version": 6,
                    "phase": "frontier",
                    "frontier_index": 1,
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                    "loop_state": {
                        "schema_version": 10,
                        "force_final_synthesis": False,
                        "onboarding_text_only_closeout": False,
                    },
                }
            ),
            json.dumps(
                {
                    "schema_version": 6,
                    "phase": "frontier",
                    "frontier_index": 1,
                    "provider": "glm",
                    "loop_state": {"schema_version": 9},
                    "audit": "immutable",
                }
            ),
        )
        await _insert_loop_state_chat_run(
            conn,
            run_id="loop-v9-ambiguous-a",
            session_id="loop-v9-ambiguous-session",
            permission_call_id="call-loop-v9-ambiguous",
        )
        await _insert_loop_state_chat_run(
            conn,
            run_id="loop-v9-ambiguous-b",
            session_id="loop-v9-ambiguous-session",
            permission_call_id="call-loop-v9-ambiguous",
            ordinal=1,
            install_session_state=False,
            project_initial_events=False,
        )
        await conn.execute(
            """
            INSERT INTO rag_tool_continuations (
                user_id, session_id, call_id, run_id,
                status, snapshot, version
            ) VALUES
                ('user', 'loop-v9-permission-session', 'call-loop-v9', NULL,
                    'pending', $1::jsonb, 4),
                ('user', 'loop-v10-session', 'call-loop-v10', 'loop-v10',
                    'resolved', $2::jsonb, 5),
                ('user', 'loop-history-session', 'call-loop-history',
                    'loop-history', 'completed', $3::jsonb, 7),
                ('user', 'loop-v9-ambiguous-session',
                    'call-loop-v9-ambiguous', NULL,
                    'claimed', $4::jsonb, 6),
                ('user', 'loop-orphan-scalar-session',
                    'call-loop-orphan-scalar', NULL,
                    'pending', $5::jsonb, 2),
                ('user', 'loop-orphan-null-session',
                    'call-loop-orphan-null', NULL,
                    'resolved', $6::jsonb, 3),
                ('user', 'loop-orphan-missing-session',
                    'call-loop-orphan-missing', NULL,
                    'claimed', $7::jsonb, 4)
            """,
            json.dumps(
                {
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                    "loop_state": {"schema_version": 9},
                }
            ),
            json.dumps(
                {
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                    "loop_state": {
                        "schema_version": 10,
                        "force_final_synthesis": False,
                        "onboarding_text_only_closeout": False,
                    },
                }
            ),
            json.dumps(
                {
                    "provider": "glm",
                    "loop_state": {"schema_version": 9},
                    "audit": "immutable",
                }
            ),
            json.dumps({"loop_state": {"schema_version": 9}}),
            json.dumps(42),
            json.dumps(None),
            json.dumps({}),
        )
        historical_checkpoint = await conn.fetchval(
            "SELECT checkpoint FROM rag_intent_checkpoints "
            "WHERE run_id = 'loop-history'"
        )
        historical_continuation = await conn.fetchval(
            "SELECT snapshot FROM rag_tool_continuations "
            "WHERE call_id = 'call-loop-history'"
        )

        async with conn.transaction():
            await conn.execute("SET LOCAL lock_timeout = '10s'")
            await conn.execute("SET LOCAL statement_timeout = '10min'")
            # Simulate a database where the already-applied 050000 migration
            # dropped the shared migration-only procedure. 060000 must install
            # its exact own copy rather than depending on rewritten history.
            await conn.execute(
                "DROP PROCEDURE IF EXISTS "
                "vestry_close_failed_chat_runs_v2(TEXT, TEXT, TEXT, TEXT)"
            )
            await conn.execute(responses_loop_state_hardcut_sql())

        async with conn.transaction():
            await conn.execute("SET LOCAL lock_timeout = '10s'")
            await conn.execute("SET LOCAL statement_timeout = '10min'")
            await conn.execute(responses_loop_state_v11_hardcut_sql())

        await _insert_loop_state_chat_run(
            conn,
            run_id="loop-v11",
            session_id="loop-v11-session",
            permission_call_id="call-loop-v11",
        )
        current_loop_state = ResponsesLoopState.create().to_payload()
        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, frontier_index,
                checkpoint, checkpoint_hash
            ) VALUES (
                'user', 'loop-v11-session', 'loop-v11', 'active', 1,
                $1::jsonb, 'loop-v11-hash'
            )
            """,
            json.dumps(
                {
                    "schema_version": 6,
                    "phase": "frontier",
                    "frontier_index": 1,
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                    "loop_state": current_loop_state,
                }
            ),
        )
        await conn.execute(
            """
            INSERT INTO rag_tool_continuations (
                user_id, session_id, call_id, run_id,
                status, snapshot, version
            ) VALUES (
                'user', 'loop-v11-session', 'call-loop-v11', 'loop-v11',
                'resolved', $1::jsonb, 5
            )
            """,
            json.dumps(
                {
                    "provider": "deepseek",
                    "continuation_state": {
                        "provider": "deepseek",
                        "schema_version": 3,
                    },
                    "loop_state": current_loop_state,
                }
            ),
        )

        for retired_run in (
            "loop-v9-deepseek",
            "loop-v9-qwen",
            *invalid_checkpoint_payloads,
        ):
            assert (
                await conn.fetchval(
                    "SELECT status FROM rag_intent_checkpoints "
                    "WHERE run_id = $1",
                    retired_run,
                )
                == "abandoned"
            )
            assert (
                await conn.fetchval(
                    "SELECT status FROM chat_turns WHERE turn_id = $1",
                    retired_run,
                )
                == "failed"
            )
            assert (
                await conn.fetchval(
                    "SELECT COUNT(*) FROM chat_run_events "
                    "WHERE run_id = $1 AND event->>'event' = 'run_failed'",
                    retired_run,
                )
                == 1
            )

        assert (
            await conn.fetchval(
                "SELECT status FROM rag_tool_continuations "
                "WHERE call_id = 'call-loop-v9'"
            )
            == "completed"
        )
        assert (
            await conn.fetchval(
                "SELECT run_id FROM rag_tool_continuations "
                "WHERE call_id = 'call-loop-v9'"
            )
            == "loop-v9-permission"
        )
        assert (
            await conn.fetchval(
                "SELECT event->>'decision' FROM chat_run_events "
                "WHERE run_id = 'loop-v9-permission' "
                "AND event->>'event' = 'tool_permission_resolved'"
            )
            == "deny"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM chat_turns "
                "WHERE turn_id = 'loop-v9-permission'"
            )
            == "failed"
        )

        ambiguous_continuation = await conn.fetchrow(
            "SELECT status, run_id, version, "
            "snapshot #>> '{migration_retirement,matched_run_count}' AS owners "
            "FROM rag_tool_continuations "
            "WHERE call_id = 'call-loop-v9-ambiguous'"
        )
        assert ambiguous_continuation is not None
        assert str(ambiguous_continuation["status"]) == "completed"
        assert ambiguous_continuation["run_id"] is None
        assert int(ambiguous_continuation["version"]) == 7
        assert str(ambiguous_continuation["owners"]) == "2"
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_turns "
                "WHERE turn_id IN ("
                "'loop-v9-ambiguous-a', 'loop-v9-ambiguous-b'"
                ") AND status = 'failed'"
            )
            == 2
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_run_events "
                "WHERE run_id IN ("
                "'loop-v9-ambiguous-a', 'loop-v9-ambiguous-b'"
                ") AND event->>'event' = 'tool_permission_resolved' "
                "AND event->>'decision' = 'deny'"
            )
            == 2
        )

        for orphan_call, expected_version in (
            ("call-loop-orphan-scalar", 3),
            ("call-loop-orphan-null", 4),
            ("call-loop-orphan-missing", 5),
        ):
            orphan = await conn.fetchrow(
                "SELECT status, run_id, version, "
                "snapshot ? 'original_snapshot' AS preserved, "
                "snapshot #>> "
                "'{migration_retirement,matched_run_count}' AS owners "
                "FROM rag_tool_continuations WHERE call_id = $1",
                orphan_call,
            )
            assert orphan is not None
            assert str(orphan["status"]) == "completed"
            assert orphan["run_id"] is None
            assert int(orphan["version"]) == expected_version
            assert orphan["preserved"] is True
            assert str(orphan["owners"]) == "0"

        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'loop-v10'"
            )
            == "abandoned"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_tool_continuations "
                "WHERE call_id = 'call-loop-v10'"
            )
            == "completed"
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_run_events "
                "WHERE run_id = 'loop-v10' AND event->>'event' = 'run_failed'"
            )
            == 1
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'loop-v11'"
            )
            == "active"
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_tool_continuations "
                "WHERE call_id = 'call-loop-v11'"
            )
            == "resolved"
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM chat_run_events "
                "WHERE run_id = 'loop-v11' AND event->>'event' = 'run_failed'"
            )
            == 0
        )
        assert (
            await conn.fetchval(
                "SELECT checkpoint FROM rag_intent_checkpoints "
                "WHERE run_id = 'loop-history'"
            )
            == historical_checkpoint
        )
        assert (
            await conn.fetchval(
                "SELECT snapshot FROM rag_tool_continuations "
                "WHERE call_id = 'call-loop-history'"
            )
            == historical_continuation
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_intent_checkpoints "
                "WHERE run_id = 'loop-history'"
            )
            == "completed"
        )
        assert (
            await conn.fetchval(
                "SELECT COUNT(*) FROM rag_intent_checkpoints "
                "WHERE run_id IN ("
                "'loop-admitted-missing', 'loop-admitted-null'"
                ") AND status IN ('active', 'claimed')"
            )
            == 2
        )

        # The hard-cut is also a durable rolling-deploy fence. Old workers may
        # not insert malformed live state or reactivate immutable v9 history.
        malformed_live_loop_states: tuple[object, ...] = (
            {"schema_version": 9},
            {"schema_version": "10", "force_final_synthesis": False},
            {"schema_version": 10},
            {
                "schema_version": 10,
                "force_final_synthesis": False,
                "onboarding_text_only_closeout": False,
            },
            {
                "schema_version": 10,
                "force_final_synthesis": False,
                "emitted_source_urls": [],
            },
        )
        for index, loop_state in enumerate(malformed_live_loop_states):
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(
                    """
                    INSERT INTO rag_intent_checkpoints (
                        user_id, session_id, run_id, status, frontier_index,
                        checkpoint, checkpoint_hash
                    ) VALUES (
                        'user', $1, $2, 'active', 1,
                        jsonb_build_object(
                            'phase', 'frontier', 'frontier_index', 1,
                            'loop_state', $3::jsonb
                        ),
                        $4
                    )
                    """,
                    f"post-cutover-invalid-{index}-session",
                    f"post-cutover-invalid-{index}",
                    json.dumps(loop_state),
                    f"post-cutover-invalid-{index}-hash",
                )
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(
                    """
                    INSERT INTO rag_tool_continuations (
                        user_id, session_id, call_id, run_id,
                        status, snapshot, version
                    ) VALUES (
                        'user', $1, $2, NULL, 'pending',
                        jsonb_build_object('loop_state', $3::jsonb), 1
                    )
                    """,
                    f"post-cutover-invalid-permission-{index}-session",
                    f"post-cutover-invalid-permission-{index}",
                    json.dumps(loop_state),
                )

        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE rag_intent_checkpoints SET status = 'active' "
                "WHERE run_id = 'loop-history'"
            )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE rag_tool_continuations SET status = 'pending' "
                "WHERE call_id = 'call-loop-history'"
            )

        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, frontier_index,
                checkpoint, checkpoint_hash
            ) VALUES (
                'user', 'post-cutover-admitted-session',
                'post-cutover-admitted', 'active', 0,
                '{"phase":"admitted","frontier_index":0}'::jsonb,
                'post-cutover-admitted-hash'
            )
            """
        )
        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, frontier_index,
                checkpoint, checkpoint_hash
            ) VALUES (
                'user', 'post-cutover-terminal-session',
                'post-cutover-terminal', 'completed', 1,
                '{"loop_state":{"schema_version":9}}'::jsonb,
                'post-cutover-terminal-hash'
            )
            """
        )
        assert (
            await conn.fetchval(
                "SELECT to_regprocedure("
                "'vestry_close_failed_chat_runs_v2(text,text,text,text)')"
            )
            is None
        )
        assert (
            await conn.fetchval(
                "SELECT status FROM rag_tool_continuations "
                "WHERE call_id = 'call-loop-history'"
            )
            == "completed"
        )
    finally:
        await conn.execute("SELECT set_config('search_path', 'public', false)")
        if split_automation_schema:
            await conn.execute(f'DROP SCHEMA IF EXISTS "{automation_schema}" CASCADE')
        await conn.execute(f'DROP SCHEMA IF EXISTS "{data_schema}" CASCADE')
        await conn.close()
