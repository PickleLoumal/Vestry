from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg
import pytest

from vestry.config import get_settings
from vestry.infrastructure.runtime_store.automation_model_mode_migration import (
    automation_model_mode_hardcut_sql,
    migrate_automation_model_modes,
)
from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
)
from vestry.orchestrator.chat_model_modes import (
    CHAT_MODEL_MODES,
    normalize_automation_model_config,
)
from vestry.presentation.schemas.automations import AutomationExecutionConfig

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT
    / "supabase"
    / "migrations"
    / "20260816050000_automation_model_mode_hardcut_v2.sql"
)
CHAT_FAILURE_CLOSURE_MIGRATION = (
    ROOT
    / "supabase"
    / "migrations"
    / "20260816040000_deepseek_reasoning_effort_cutover_v2.sql"
)
MARKER = "20260816-automation-model-mode-hardcut-v2"
HISTORICAL_TIMESTAMP = datetime(2020, 1, 1, tzinfo=UTC)


def _chat_failure_closure_procedure_sql() -> str:
    source = CHAT_FAILURE_CLOSURE_MIGRATION.read_text(encoding="utf-8")
    start_marker = "-- vestry-chat-failure-closure:procedure:start"
    end_marker = "-- vestry-chat-failure-closure:procedure:end"
    return source.split(start_marker, 1)[1].split(end_marker, 1)[0].strip()


def test_hardcut_manifest_tracks_the_runtime_catalog_and_status_contract() -> None:
    migration = MIGRATION.read_text(encoding="utf-8")
    core = automation_model_mode_hardcut_sql()
    memory = (ROOT / "vestry/infrastructure/runtime_store/store.py").read_text(encoding="utf-8")

    assert core in migration
    assert "SET search_path = memory, public" in migration
    assert "SET LOCAL statement_timeout = '10min'" in migration
    assert MARKER in migration
    assert "migrate_automation_model_modes" in memory
    assert memory.index("migrate_deepseek_reasoning_effort") < memory.index(
        "migrate_automation_model_modes"
    )
    manifest_insert = core.split("INSERT INTO vestry_automation_model_modes", 1)[
        1
    ].split(";", 1)[0]
    sql_manifest = {
        (mode, provider, model, effort, is_default == "TRUE")
        for mode, provider, model, effort, is_default in re.findall(
            r"\(\s*'([^']+)',\s*'([^']+)',\s*'([^']+)',\s*"
            r"'([^']+)',\s*(TRUE|FALSE)\s*\)",
            manifest_insert,
        )
    }
    runtime_manifest = {
        (
            mode.id.replace(
                "deepseek-v4-flash-vision-exp",
                "deepseek-v4-flash",
            ),
            mode.provider.value,
            mode.provider_model.replace(
                "deepseek-v4-flash-vision-exp",
                "deepseek-v4-flash",
            ),
            mode.reasoning_effort or ("high" if mode.thinking else "none"),
            normalize_automation_model_config(
                {
                    "provider": mode.provider.value,
                    "model": mode.provider_model,
                }
            )["options"]["mode"]
            == mode.id,
        )
        for mode in CHAT_MODEL_MODES
    }
    assert sql_manifest == runtime_manifest

    assert "WHERE status IN ('active', 'paused')" in core
    assert "WHERE status = 'queued'" in core
    assert "vestry_retired_automation_model_mode_runs" in core
    assert "AUTOMATION_MODEL_MODE_CONTRACT_RETIRED_V2" in core
    assert "WHERE status IN ('running', 'needs_approval')" in core
    assert "WHERE status IN ('succeeded', 'failed', 'cancelled')" not in core
    assert core.count("CALL vestry_close_failed_chat_runs_v2(") == 2
    assert "DROP PROCEDURE vestry_close_failed_chat_runs_v2" in core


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
async def test_local_hardcut_is_marker_guarded_and_uses_shared_core() -> None:
    first = _Connection()
    assert await migrate_automation_model_modes(_Memory(first)) is True  # type: ignore[arg-type]
    assert any(
        "canonical_automation_model_config" in query for query, _args in first.commands
    )
    assert any(
        "set_config('statement_timeout'" in query and args == ("600s",)
        for query, args in first.commands
    )
    assert any(
        "INSERT INTO chat_schema_migrations" in query for query, _args in first.commands
    )
    assert MIGRATION_EXECUTION_TIMEOUT_SECONDS in first.timeouts

    repeated = _Connection(applied_markers={MARKER})
    assert await migrate_automation_model_modes(_Memory(repeated)) is False  # type: ignore[arg-type]
    assert not any(
        "canonical_automation_model_config" in query
        for query, _args in repeated.commands
    )


async def _postgres_connection_or_skip() -> asyncpg.Connection:
    dsn = os.environ.get("VESTRY_TEST_RAG_POSTGRES_DSN", get_settings().runtime_dsn)
    try:
        return await asyncpg.connect(dsn, timeout=3.0)
    except Exception:
        pytest.skip("RAG PostgreSQL not available")


class _LiveMemory:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self.conn = conn

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[asyncpg.Connection]:
        yield self.conn


async def _create_schema_fixture(conn: asyncpg.Connection, schema: str) -> None:
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}", public')
    await conn.execute(
        """
        CREATE TABLE automations (
            id UUID PRIMARY KEY,
            status TEXT NOT NULL,
            execution_config JSONB NOT NULL,
            version INTEGER NOT NULL,
            pause_reason TEXT,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE automation_runs (
            id UUID PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'user',
            status TEXT NOT NULL,
            config_snapshot JSONB NOT NULL,
            definition_version INTEGER NOT NULL,
            error TEXT,
            lease_owner TEXT,
            lease_expires_at TIMESTAMPTZ,
            completed_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE automation_run_attempts (
            id UUID PRIMARY KEY,
            run_id UUID NOT NULL REFERENCES automation_runs(id),
            user_id TEXT NOT NULL,
            chat_run_id TEXT NOT NULL UNIQUE,
            session_id TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL,
            error TEXT,
            lease_expires_at TIMESTAMPTZ NOT NULL,
            completed_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE chat_run_events (
            global_seq BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            item_kind TEXT NOT NULL,
            event JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (run_id, item_kind, seq)
        );
        CREATE UNIQUE INDEX chat_run_events_one_terminal
            ON chat_run_events (run_id)
            WHERE item_kind = 'emitted_event'
              AND event->>'event' IN (
                  'run_completed', 'run_interrupted', 'run_failed'
              );
        CREATE TABLE chat_turns (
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
        CREATE TABLE chat_turn_inputs (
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
            source_key TEXT NOT NULL,
            source_sequence BIGINT NOT NULL,
            record_kind TEXT NOT NULL,
            payload JSONB NOT NULL,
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
        CREATE TABLE rag_intent_checkpoints (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            status TEXT NOT NULL,
            checkpoint JSONB NOT NULL,
            checkpoint_hash TEXT NOT NULL,
            lease_id UUID,
            lease_expires_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id, run_id)
        );
        CREATE TABLE rag_intent_tool_executions (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            status TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (user_id, session_id, run_id)
        );
        CREATE TABLE rag_tool_continuations (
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
        """
    )
    await conn.execute(_chat_failure_closure_procedure_sql())


def _row_id(label: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"vestry-automation-mode:{label}")


def _json_object(value: object) -> dict[str, Any]:
    parsed = json.loads(value) if isinstance(value, str) else value
    assert isinstance(parsed, dict)
    return parsed


def _canonical_config(
    source: dict[str, Any],
    *,
    provider: str,
    model: str,
    mode: str,
) -> dict[str, Any]:
    expected = dict(source)
    options = dict(expected.get("options") or {})
    options.pop("thinking", None)
    options.pop("reasoning_effort", None)
    options["mode"] = mode
    expected["provider"] = provider
    expected["model"] = model
    expected["options"] = options
    return expected


async def _insert_definition(
    conn: asyncpg.Connection,
    *,
    label: str,
    status: str,
    config: dict[str, Any],
    version: int = 7,
) -> uuid.UUID:
    row_id = _row_id(f"definition:{label}")
    await conn.execute(
        "INSERT INTO automations "
        "(id, status, execution_config, version, updated_at) "
        "VALUES ($1, $2, $3::jsonb, $4, '2020-01-01T00:00:00Z')",
        row_id,
        status,
        json.dumps(config),
        version,
    )
    return row_id


async def _insert_run(
    conn: asyncpg.Connection,
    *,
    label: str,
    status: str,
    config: dict[str, Any],
    definition_version: int = 11,
) -> uuid.UUID:
    row_id = _row_id(f"run:{label}")
    await conn.execute(
        "INSERT INTO automation_runs "
        "(id, status, config_snapshot, definition_version, lease_owner, "
        "lease_expires_at, updated_at) "
        "VALUES ($1, $2, $3::jsonb, $4, 'worker', "
        "'2030-01-01T00:00:00Z', '2020-01-01T00:00:00Z')",
        row_id,
        status,
        json.dumps(config),
        definition_version,
    )
    return row_id


async def _insert_attempt(
    conn: asyncpg.Connection,
    *,
    label: str,
    run_id: uuid.UUID,
    status: str,
    chat_run_id: str | None = None,
    session_id: str | None = None,
) -> uuid.UUID:
    attempt_id = _row_id(f"attempt:{label}")
    await conn.execute(
        "INSERT INTO automation_run_attempts "
        "(id, run_id, user_id, chat_run_id, session_id, status, "
        "lease_expires_at, updated_at) "
        "VALUES ($1, $2, 'user', $3, $4, $5, "
        "'2030-01-01T00:00:00Z', '2020-01-01T00:00:00Z')",
        attempt_id,
        run_id,
        chat_run_id or f"chat-{label}",
        session_id or f"session-{label}",
        status,
    )
    return attempt_id


async def _insert_live_chat_frontier(
    conn: asyncpg.Connection,
    *,
    label: str,
    run_id: uuid.UUID,
    status: str,
    unscoped_continuation: bool,
) -> tuple[uuid.UUID, str, str, str]:
    chat_run_id = f"chat-{label}"
    session_id = f"session-{label}"
    call_id = f"call-{label}"
    attempt_id = await _insert_attempt(
        conn,
        label=label,
        run_id=run_id,
        status=status,
        chat_run_id=chat_run_id,
        session_id=session_id,
    )
    message_id = f"message-{label}"
    await conn.execute(
        "INSERT INTO chat_turns ("
        "user_id, session_id, turn_id, ordinal, kind, status, "
        "client_user_message_id, interrupt_requested_at, started_at"
        ") VALUES ("
        "'user', $1, $2, 0, 'regular', 'inProgress', $3, NOW(), "
        "NOW() - interval '1 minute'"
        ")",
        session_id,
        chat_run_id,
        message_id,
    )
    await conn.execute(
        "INSERT INTO chat_turn_inputs ("
        "user_id, session_id, turn_id, ordinal, client_user_message_id, "
        "input, state"
        ") VALUES ("
        "'user', $1, $2, 0, $3, "
        '\'[{"type":"text","text":"continue"}]\'::jsonb, '
        "'pending'"
        ")",
        session_id,
        chat_run_id,
        message_id,
    )
    await conn.execute(
        "INSERT INTO chat_session_turn_state ("
        "user_id, session_id, active_turn_id, interrupt_requested_at"
        ") VALUES ('user', $1, $2, NOW())",
        session_id,
        chat_run_id,
    )
    await conn.execute(
        "INSERT INTO chat_run_events ("
        "run_id, session_id, user_id, seq, item_kind, event"
        ") VALUES "
        "($2::text, $1::text, 'user', 0, 'emitted_event', jsonb_build_object("
        "'event', 'run_started', 'run_id', $2::text, "
        "'sequence', 0, 'input', 'continue'"
        ")), "
        "($2::text, $1::text, 'user', 1, 'emitted_event', jsonb_build_object("
        "'event', 'tool_permission_request', 'run_id', $2::text, "
        "'sequence', 1, 'call_id', $3::text, "
        "'tool_name', 'analysis_exec', 'item_id', $3::text, "
        "'output_index', 0, 'provider_turn', 1, "
        "'display', jsonb_build_object('title', 'Analyze')"
        "))",
        session_id,
        chat_run_id,
        call_id,
    )
    await conn.execute(
        "INSERT INTO chat_protocol_records ("
        "user_id, thread_id, turn_id, sequence, source_key, "
        "source_sequence, record_kind, payload, context_only"
        ") SELECT 'user', $1::text, $2::text, 1, "
        "'rollout:' || $2::text || ':emitted_event:0', global_seq, "
        "'turn_started', jsonb_build_object("
        "'turn', jsonb_build_object("
        "'id', $2::text, 'items', '[]'::jsonb, 'itemsView', 'notLoaded', "
        "'error', NULL, 'status', 'inProgress', 'startedAt', NULL, "
        "'completedAt', NULL, 'durationMs', NULL"
        ")), FALSE "
        "FROM chat_run_events WHERE run_id = $2 AND seq = 0",
        session_id,
        chat_run_id,
    )
    await conn.execute(
        "INSERT INTO chat_protocol_records ("
        "user_id, thread_id, turn_id, sequence, source_key, "
        "source_sequence, record_kind, payload, context_only"
        ") SELECT 'user', $1::text, $2::text, 2, "
        "'rollout:' || $2::text || ':emitted_event:0', global_seq, "
        "'sidecar', jsonb_build_object("
        "'method', 'vestry/toolPermission/requested', "
        "'params', event - 'event'"
        "), FALSE "
        "FROM chat_run_events WHERE run_id = $2 AND seq = 1",
        session_id,
        chat_run_id,
    )
    await conn.execute(
        "INSERT INTO chat_protocol_thread_state ("
        "user_id, thread_id, next_sequence"
        ") VALUES ('user', $1, 3)",
        session_id,
    )
    await conn.execute(
        "INSERT INTO rag_intent_checkpoints ("
        "user_id, session_id, run_id, status, checkpoint, "
        "checkpoint_hash, lease_id, lease_expires_at"
        ") VALUES ("
        "'user', $1, $2, 'claimed', "
        '\'{"provider":"deepseek","schema_version":3}\'::jsonb, '
        "'old-hash', '00000000-0000-0000-0000-000000000001', "
        "NOW() + interval '1 hour'"
        ")",
        session_id,
        chat_run_id,
    )
    await conn.execute(
        "INSERT INTO rag_intent_tool_executions ("
        "user_id, session_id, run_id, status"
        ") VALUES ('user', $1, $2, 'executing')",
        session_id,
        chat_run_id,
    )
    await conn.execute(
        "INSERT INTO rag_tool_continuations ("
        "user_id, session_id, call_id, run_id, status, snapshot, version"
        ") VALUES ("
        "'user', $1, $2, $3, 'pending', "
        '\'{"provider":"deepseek","schema_version":3}\'::jsonb, 1'
        ")",
        session_id,
        call_id,
        None if unscoped_continuation else chat_run_id,
    )
    return attempt_id, chat_run_id, session_id, call_id


async def _assert_chat_lifecycle_failed(
    conn: asyncpg.Connection,
    *,
    attempt_id: uuid.UUID,
    chat_run_id: str,
    session_id: str,
    call_id: str,
    error_code: str,
) -> None:
    attempt = await conn.fetchrow(
        "SELECT status, error, completed_at FROM automation_run_attempts WHERE id = $1",
        attempt_id,
    )
    assert attempt["status"] == "failed"
    assert attempt["error"] == error_code
    assert attempt["completed_at"] is not None

    turn = await conn.fetchrow(
        "SELECT status, error, completed_at FROM chat_turns "
        "WHERE user_id = 'user' AND session_id = $1 AND turn_id = $2",
        session_id,
        chat_run_id,
    )
    assert turn["status"] == "failed"
    assert turn["completed_at"] is not None
    turn_error = _json_object(turn["error"])
    assert turn_error["codexErrorInfo"] == "other"

    assert (
        await conn.fetchval(
            "SELECT state FROM chat_turn_inputs "
            "WHERE user_id = 'user' AND session_id = $1 AND turn_id = $2",
            session_id,
            chat_run_id,
        )
        == "cancelled"
    )
    assert (
        await conn.fetchval(
            "SELECT active_turn_id FROM chat_session_turn_state "
            "WHERE user_id = 'user' AND session_id = $1",
            session_id,
        )
        is None
    )

    checkpoint = await conn.fetchrow(
        "SELECT status, checkpoint, lease_id, lease_expires_at "
        "FROM rag_intent_checkpoints "
        "WHERE user_id = 'user' AND session_id = $1 AND run_id = $2",
        session_id,
        chat_run_id,
    )
    assert checkpoint["status"] == "abandoned"
    assert _json_object(checkpoint["checkpoint"]) == {}
    assert checkpoint["lease_id"] is None
    assert checkpoint["lease_expires_at"] is None
    assert (
        await conn.fetchval(
            "SELECT status FROM rag_intent_tool_executions "
            "WHERE user_id = 'user' AND session_id = $1 AND run_id = $2",
            session_id,
            chat_run_id,
        )
        == "uncertain"
    )

    continuation = await conn.fetchrow(
        "SELECT status, snapshot, version, lease_id, lease_expires_at "
        "FROM rag_tool_continuations "
        "WHERE user_id = 'user' AND session_id = $1 AND call_id = $2",
        session_id,
        call_id,
    )
    assert continuation["status"] == "completed"
    assert _json_object(continuation["snapshot"]) == {}
    assert continuation["version"] == 2
    assert continuation["lease_id"] is None
    assert continuation["lease_expires_at"] is None

    events = [
        _json_object(row["event"])
        for row in await conn.fetch(
            "SELECT event FROM chat_run_events "
            "WHERE user_id = 'user' AND session_id = $1 AND run_id = $2 "
            "ORDER BY seq",
            session_id,
            chat_run_id,
        )
    ]
    assert [event["event"] for event in events] == [
        "run_started",
        "tool_permission_request",
        "tool_permission_resolved",
        "run_failed",
    ]
    assert events[2]["call_id"] == call_id
    assert events[2]["decision"] == "deny"
    assert events[3]["error"]["code"] == error_code
    assert events[3]["error"]["retryable"] is False

    protocol = [
        (
            row["sequence"],
            row["record_kind"],
            _json_object(row["payload"]),
        )
        for row in await conn.fetch(
            "SELECT sequence, record_kind, payload "
            "FROM chat_protocol_records "
            "WHERE user_id = 'user' AND thread_id = $1 AND turn_id = $2 "
            "ORDER BY sequence",
            session_id,
            chat_run_id,
        )
    ]
    assert [kind for _sequence, kind, _payload in protocol] == [
        "turn_started",
        "sidecar",
        "sidecar",
        "error",
        "turn_completed",
    ]
    assert protocol[1][2]["method"] == "vestry/toolPermission/requested"
    assert protocol[2][2]["method"] == "vestry/toolPermission/resolved"
    assert protocol[3][2]["willRetry"] is False
    assert protocol[4][2]["turn"]["status"] == "failed"
    assert (
        await conn.fetchval(
            "SELECT next_sequence FROM chat_protocol_thread_state "
            "WHERE user_id = 'user' AND thread_id = $1",
            session_id,
        )
        == 6
    )

    # This is the same durable frontier shape SessionActor scans on restart.
    assert (
        await conn.fetchval(
            "SELECT COUNT(*) FROM rag_intent_checkpoints "
            "WHERE user_id = 'user' AND session_id = $1 "
            "AND status IN ('active', 'claimed')",
            session_id,
        )
        == 0
    )
    assert (
        await conn.fetchval(
            "SELECT COUNT(*) FROM rag_tool_continuations "
            "WHERE user_id = 'user' AND session_id = $1 "
            "AND status IN ('pending', 'resolved', 'claimed')",
            session_id,
        )
        == 0
    )
    assert (
        await conn.fetchval(
            "SELECT COUNT(*) FROM chat_turns "
            "WHERE user_id = 'user' AND session_id = $1 "
            "AND status = 'inProgress'",
            session_id,
        )
        == 0
    )
    assert (
        await conn.fetchval(
            "SELECT COUNT(*) FROM chat_run_events AS request "
            "WHERE request.user_id = 'user' AND request.session_id = $1 "
            "AND request.run_id = $2 "
            "AND request.event->>'event' = 'tool_permission_request' "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM chat_run_events AS resolution "
            "  WHERE resolution.user_id = request.user_id "
            "    AND resolution.run_id = request.run_id "
            "    AND resolution.event->>'event' = 'tool_permission_resolved' "
            "    AND resolution.event->>'call_id' = request.event->>'call_id'"
            ")",
            session_id,
            chat_run_id,
        )
        == 0
    )


@pytest.mark.asyncio
async def test_hardcut_canonicalizes_every_legacy_shape_and_preserves_history() -> None:
    conn = await _postgres_connection_or_skip()
    schema = f"automation_mode_hardcut_{uuid.uuid4().hex}"
    expected_definitions: dict[uuid.UUID, dict[str, Any]] = {}
    expected_runs: dict[uuid.UUID, dict[str, Any]] = {}
    retired_frontiers: list[tuple[uuid.UUID, str, str, str]] = []
    history: dict[
        tuple[str, uuid.UUID],
        tuple[dict[str, Any], int, datetime],
    ] = {}
    try:
        await _create_schema_fixture(conn, schema)

        defaults = {
            ("xai", "grok-4.3-latest"): "reasoning",
            ("gemini", "gemini-3.5-flash"): "gemini-thinking",
            ("glm", "glm-5.2"): "glm-5.2-effort-high",
            ("glm", "glm-5.1"): "glm-5.1-thinking",
            ("glm", "glm-4.7-flash"): "glm-4.7-flash",
            ("glm", "glm-4.7-flashx"): "glm-4.7-flashx",
            ("deepseek", "deepseek-v4-flash"): ("deepseek-v4-flash-effort-high"),
            ("deepseek", "deepseek-v4-pro"): "deepseek-v4-pro-effort-high",
            ("qwen", "Qwen3.6-27B"): "qwen3.6-27b-thinking",
        }
        for index, ((provider, model), mode) in enumerate(defaults.items()):
            source = {
                "provider": provider,
                "model": model,
                "enabled_tool_names": ["tool-a"],
            }
            row_id = await _insert_definition(
                conn,
                label=f"binding-{provider}-{model}",
                status="active" if index % 2 == 0 else "paused",
                config=source,
            )
            expected_definitions[row_id] = _canonical_config(
                source,
                provider=provider,
                model=model,
                mode=mode,
            )

        migration_only_partial_bindings = (
            (
                {"model": "gemini-3.5-flash"},
                "gemini",
                "gemini-3.5-flash",
                "gemini-thinking",
            ),
            (
                {"provider": "xai"},
                "xai",
                "grok-4.3-latest",
                "reasoning",
            ),
            (
                {"provider": "qwen"},
                "qwen",
                "Qwen3.6-27B",
                "qwen3.6-27b-thinking",
            ),
        )
        for index, (source, provider, model, mode) in enumerate(
            migration_only_partial_bindings
        ):
            row_id = await _insert_definition(
                conn,
                label=f"partial-{index}",
                status="active",
                config=source,
            )
            expected_definitions[row_id] = _canonical_config(
                source,
                provider=provider,
                model=model,
                mode=mode,
            )

        for label, source in (
            ("empty", {}),
            ("tools-only", {"enabled_tool_names": ["tool-a"]}),
            (
                "router-defaults",
                AutomationExecutionConfig().model_dump(mode="json"),
            ),
            (
                "legacy-null-options",
                {
                    "provider": None,
                    "model": None,
                    "options": {
                        "reasoning_effort": None,
                        "thinking": None,
                    },
                },
            ),
        ):
            row_id = await _insert_definition(
                conn,
                label=label,
                status="active",
                config=source,
            )
            expected_definitions[row_id] = _canonical_config(
                source,
                provider="glm",
                model="glm-5.2",
                mode="glm-5.2-effort-high",
            )

        deepseek_efforts = {
            "none": "low",
            "minimal": "low",
            "low": "low",
            "medium": "high",
            "high": "high",
            "xhigh": "high",
            "max": "max",
        }
        for model in ("deepseek-v4-flash", "deepseek-v4-pro"):
            for effort, canonical_effort in deepseek_efforts.items():
                source = {
                    "provider": "deepseek",
                    "model": model,
                    "options": {
                        "reasoning_effort": effort,
                        "temperature": 0.4,
                    },
                }
                row_id = await _insert_definition(
                    conn,
                    label=f"deepseek-effort-{model}-{effort}",
                    status="paused",
                    config=source,
                )
                expected_definitions[row_id] = _canonical_config(
                    source,
                    provider="deepseek",
                    model=model,
                    mode=f"{model}-effort-{canonical_effort}",
                )
                alias_source = {"options": {"mode": f"{model}-effort-{effort}"}}
                alias_id = await _insert_definition(
                    conn,
                    label=f"deepseek-mode-{model}-{effort}",
                    status="active",
                    config=alias_source,
                )
                expected_definitions[alias_id] = _canonical_config(
                    alias_source,
                    provider="deepseek",
                    model=model,
                    mode=f"{model}-effort-{canonical_effort}",
                )

        false_source = {
            "provider": "deepseek",
            "model": "deepseek-v4-pro",
            "options": {"thinking": False},
        }
        false_id = await _insert_definition(
            conn,
            label="deepseek-thinking-false",
            status="active",
            config=false_source,
        )
        expected_definitions[false_id] = _canonical_config(
            false_source,
            provider="deepseek",
            model="deepseek-v4-pro",
            mode="deepseek-v4-pro-effort-low",
        )

        glm_aliases = {
            "glm": "glm-5.2-effort-none",
            "glm-thinking": "glm-5.2-effort-high",
            "glm-thinking-max": "glm-5.2-effort-max",
            "glm-effort-minimal": "glm-5.2-effort-none",
            "glm-effort-low": "glm-5.2-effort-high",
            "glm-effort-medium": "glm-5.2-effort-high",
            "glm-effort-xhigh": "glm-5.2-effort-max",
        }
        for legacy, canonical in glm_aliases.items():
            source = {
                "options": {
                    "mode": legacy,
                    "thinking": "stale-value",
                    "reasoning_effort": None,
                }
            }
            row_id = await _insert_definition(
                conn,
                label=f"glm-alias-{legacy}",
                status="paused",
                config=source,
            )
            expected_definitions[row_id] = _canonical_config(
                source,
                provider="glm",
                model="glm-5.2",
                mode=canonical,
            )

        glm_efforts = {
            "none": "none",
            "minimal": "none",
            "low": "high",
            "medium": "high",
            "high": "high",
            "xhigh": "max",
            "max": "max",
        }
        for effort, canonical_effort in glm_efforts.items():
            source = {
                "provider": "glm",
                "model": "glm-5.2",
                "options": {"reasoning_effort": effort},
            }
            row_id = await _insert_definition(
                conn,
                label=f"glm-effort-{effort}",
                status="active",
                config=source,
            )
            expected_definitions[row_id] = _canonical_config(
                source,
                provider="glm",
                model="glm-5.2",
                mode=f"glm-5.2-effort-{canonical_effort}",
            )

        canonical_with_stale_duplicates = {
            "provider": 123,
            "model": ["stale-model"],
            "options": {
                "mode": "deepseek-v4-pro-effort-max",
                "thinking": "stale-value",
                "reasoning_effort": None,
                "temperature": 0.3,
            },
        }
        canonical_stale_id = await _insert_definition(
            conn,
            label="canonical-mode-stale-duplicates",
            status="active",
            config=canonical_with_stale_duplicates,
        )
        expected_definitions[canonical_stale_id] = _canonical_config(
            canonical_with_stale_duplicates,
            provider="deepseek",
            model="deepseek-v4-pro",
            mode="deepseek-v4-pro-effort-max",
        )

        queued_source = {"model": "gemini-3.5-flash"}
        queued_id = await _insert_run(
            conn,
            label="queued",
            status="queued",
            config=queued_source,
        )
        expected_runs[queued_id] = _canonical_config(
            queued_source,
            provider="gemini",
            model="gemini-3.5-flash",
            mode="gemini-thinking",
        )

        for status, config in (
            (
                "running",
                {
                    "provider": "deepseek",
                    "model": "deepseek-v4-flash",
                    "options": {"reasoning_effort": "none"},
                },
            ),
            (
                "needs_approval",
                {"options": {"mode": "deepseek-v4-pro-effort-xhigh"}},
            ),
        ):
            run_id = await _insert_run(
                conn,
                label=f"inflight-{status}",
                status=status,
                config=config,
            )
            retired_frontiers.append(
                await _insert_live_chat_frontier(
                    conn,
                    label=f"retired-{status}",
                    run_id=run_id,
                    status=status,
                    unscoped_continuation=status == "needs_approval",
                )
            )
            expected_runs[run_id] = config

        canonical_inflight_config = {
            "provider": "deepseek",
            "model": "deepseek-v4-flash",
            "options": {"mode": "deepseek-v4-flash-effort-high"},
        }
        canonical_inflight_id = await _insert_run(
            conn,
            label="canonical-inflight",
            status="running",
            config=canonical_inflight_config,
        )
        canonical_attempt_id = await _insert_attempt(
            conn,
            label="canonical-inflight",
            run_id=canonical_inflight_id,
            status="running",
        )

        invalid_history = {
            "provider": "retired-provider",
            "options": {"mode": "unknown-mode"},
        }
        completed_id = await _insert_definition(
            conn,
            label="completed-history",
            status="completed",
            config=invalid_history,
            version=19,
        )
        history[("automations", completed_id)] = (
            invalid_history,
            19,
            HISTORICAL_TIMESTAMP,
        )
        for status in ("succeeded", "failed", "cancelled"):
            run_id = await _insert_run(
                conn,
                label=f"terminal-{status}",
                status=status,
                config=invalid_history,
                definition_version=23,
            )
            history[("automation_runs", run_id)] = (
                invalid_history,
                23,
                HISTORICAL_TIMESTAMP,
            )

        assert await migrate_automation_model_modes(_LiveMemory(conn)) is True  # type: ignore[arg-type]
        assert await migrate_automation_model_modes(_LiveMemory(conn)) is False  # type: ignore[arg-type]

        for row_id, expected in expected_definitions.items():
            row = await conn.fetchrow(
                "SELECT execution_config, version FROM automations WHERE id = $1",
                row_id,
            )
            assert _json_object(row["execution_config"]) == expected
            assert row["version"] == 7

        for row_id, expected in expected_runs.items():
            row = await conn.fetchrow(
                "SELECT status, config_snapshot, definition_version, error "
                "FROM automation_runs WHERE id = $1",
                row_id,
            )
            assert _json_object(row["config_snapshot"]) == expected
            assert row["definition_version"] == 11
            if row_id == queued_id:
                assert row["status"] == "queued"
                assert row["error"] is None
            else:
                assert row["status"] == "failed"
                assert row["error"] == "AUTOMATION_MODEL_MODE_CONTRACT_RETIRED_V2"

        retired_attempts = await conn.fetch(
            "SELECT id, status, error, updated_at "
            "FROM automation_run_attempts ORDER BY id"
        )
        assert len(retired_attempts) == 3
        for row in retired_attempts:
            if row["id"] == canonical_attempt_id:
                assert row["status"] == "running"
                assert row["error"] is None
                assert row["updated_at"] == HISTORICAL_TIMESTAMP
            else:
                assert row["status"] == "failed"
                assert row["error"] == "AUTOMATION_MODEL_MODE_CONTRACT_RETIRED_V2"

        for attempt_id, chat_run_id, session_id, call_id in retired_frontiers:
            await _assert_chat_lifecycle_failed(
                conn,
                attempt_id=attempt_id,
                chat_run_id=chat_run_id,
                session_id=session_id,
                call_id=call_id,
                error_code="AUTOMATION_MODEL_MODE_CONTRACT_RETIRED_V2",
            )

        canonical_inflight = await conn.fetchrow(
            "SELECT status, config_snapshot, error, definition_version, "
            "updated_at FROM automation_runs WHERE id = $1",
            canonical_inflight_id,
        )
        assert canonical_inflight["status"] == "running"
        assert _json_object(canonical_inflight["config_snapshot"]) == (
            canonical_inflight_config
        )
        assert canonical_inflight["error"] is None
        assert canonical_inflight["definition_version"] == 11
        assert canonical_inflight["updated_at"] == HISTORICAL_TIMESTAMP

        for (relation, row_id), (config, version, timestamp) in history.items():
            if relation == "automations":
                row = await conn.fetchrow(
                    "SELECT execution_config AS config, version, "
                    "updated_at "
                    "FROM automations WHERE id = $1",
                    row_id,
                )
            else:
                row = await conn.fetchrow(
                    "SELECT config_snapshot AS config, "
                    "definition_version AS version, updated_at "
                    "FROM automation_runs WHERE id = $1",
                    row_id,
                )
            assert _json_object(row["config"]) == config
            assert row["version"] == version
            assert row["updated_at"] == timestamp

        assert await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)",
            MARKER,
        )
        assert (
            await conn.fetchval(
                "SELECT to_regprocedure("
                "'vestry_close_failed_chat_runs_v2(text,text,text,text)')"
            )
            is None
        )
    finally:
        await conn.execute("SET search_path TO public")
        await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
async def test_invalid_live_configs_are_isolated_without_blocking_startup() -> None:
    conn = await _postgres_connection_or_skip()
    schema = f"automation_mode_rollback_{uuid.uuid4().hex}"
    try:
        await _create_schema_fixture(conn, schema)
        valid_id = await _insert_definition(
            conn,
            label="rollback-valid",
            status="active",
            config={},
        )
        invalid_id = await _insert_definition(
            conn,
            label="rollback-conflict",
            status="paused",
            config={
                "provider": "glm",
                "model": "glm-5.2",
                "options": {"mode": "gemini-thinking"},
            },
        )
        ambiguous_run_id = await _insert_run(
            conn,
            label="rollback-ambiguous-provider",
            status="queued",
            config={"provider": "deepseek"},
        )
        invalid_inflight_config = {"options": {"mode": None}}
        invalid_inflight_id = await _insert_run(
            conn,
            label="invalid-inflight",
            status="running",
            config=invalid_inflight_config,
        )
        (
            invalid_attempt_id,
            invalid_chat_run_id,
            invalid_session_id,
            invalid_call_id,
        ) = await _insert_live_chat_frontier(
            conn,
            label="invalid-inflight",
            run_id=invalid_inflight_id,
            status="running",
            unscoped_continuation=True,
        )

        assert await migrate_automation_model_modes(_LiveMemory(conn)) is True  # type: ignore[arg-type]

        valid = await conn.fetchrow(
            "SELECT status, execution_config, version FROM automations WHERE id = $1",
            valid_id,
        )
        assert valid["status"] == "active"
        assert _json_object(valid["execution_config"]) == {
            "provider": "glm",
            "model": "glm-5.2",
            "options": {"mode": "glm-5.2-effort-high"},
        }
        assert valid["version"] == 7

        invalid = await conn.fetchrow(
            "SELECT status, execution_config, pause_reason, version "
            "FROM automations WHERE id = $1",
            invalid_id,
        )
        assert invalid["status"] == "paused"
        assert _json_object(invalid["execution_config"]) == {
            "provider": "glm",
            "model": "glm-5.2",
            "options": {"mode": "gemini-thinking"},
        }
        assert invalid["pause_reason"] == "AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2"
        assert invalid["version"] == 7

        queued = await conn.fetchrow(
            "SELECT status, config_snapshot, error, definition_version "
            "FROM automation_runs WHERE id = $1",
            ambiguous_run_id,
        )
        assert queued["status"] == "failed"
        assert _json_object(queued["config_snapshot"]) == {"provider": "deepseek"}
        assert queued["error"] == "AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2"
        assert queued["definition_version"] == 11

        inflight = await conn.fetchrow(
            "SELECT status, config_snapshot, error FROM automation_runs WHERE id = $1",
            invalid_inflight_id,
        )
        assert inflight["status"] == "failed"
        assert _json_object(inflight["config_snapshot"]) == invalid_inflight_config
        assert inflight["error"] == "AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2"
        attempt = await conn.fetchrow(
            "SELECT status, error FROM automation_run_attempts WHERE id = $1",
            invalid_attempt_id,
        )
        assert attempt["status"] == "failed"
        assert attempt["error"] == "AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2"
        await _assert_chat_lifecycle_failed(
            conn,
            attempt_id=invalid_attempt_id,
            chat_run_id=invalid_chat_run_id,
            session_id=invalid_session_id,
            call_id=invalid_call_id,
            error_code="AUTOMATION_MODEL_MODE_CONFIG_INVALID_V2",
        )
        assert await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)",
            MARKER,
        )
    finally:
        await conn.execute("SET search_path TO public")
        await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        await conn.close()
