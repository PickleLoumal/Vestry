from __future__ import annotations

from pathlib import Path

import pytest

from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
)
from vestry.infrastructure.runtime_store.responses_loop_state_migration import (
    migrate_responses_loop_state_v10,
    migrate_responses_loop_state_v11,
    responses_loop_state_hardcut_sql,
    responses_loop_state_live_check,
    responses_loop_state_v11_hardcut_sql,
)
from vestry.runtime.loop_state import LOOP_STATE_SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT
    / "supabase"
    / "migrations"
    / "20260816060000_responses_loop_state_v10_hardcut_v2.sql"
)
CHAT_FAILURE_CLOSURE_MIGRATION = (
    ROOT
    / "supabase"
    / "migrations"
    / "20260816040000_deepseek_reasoning_effort_cutover_v2.sql"
)
MARKER = "20260816-responses-loop-state-v10-hardcut-v2"
V11_MIGRATION = (
    ROOT
    / "supabase"
    / "migrations"
    / "20260904010000_responses_loop_state_v11_hardcut_v1.sql"
)
V11_MARKER = "20260904010000-responses-loop-state-v11-hardcut-v1"


def _chat_failure_closure_procedure_sql() -> str:
    source = CHAT_FAILURE_CLOSURE_MIGRATION.read_text(encoding="utf-8")
    start_marker = "-- vestry-chat-failure-closure:procedure:start"
    end_marker = "-- vestry-chat-failure-closure:procedure:end"
    return source.split(start_marker, 1)[1].split(end_marker, 1)[0].strip()


def test_hardcut_uses_shared_closure_and_covers_every_live_frontier() -> None:
    migration = MIGRATION.read_text(encoding="utf-8")
    core = responses_loop_state_hardcut_sql()
    memory = (ROOT / "vestry/infrastructure/runtime_store/store.py").read_text(
        encoding="utf-8"
    )
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text(
        encoding="utf-8"
    )
    wrapper = (
        ROOT / "vestry/infrastructure/runtime_store/responses_loop_state_migration.py"
    ).read_text(encoding="utf-8")

    assert core in migration
    assert "SET search_path = memory, public" in migration
    assert "SET LOCAL statement_timeout = '10min'" in migration
    assert MARKER in migration
    assert "migrate_responses_loop_state_v10" in memory
    assert memory.index("migrate_automation_model_modes") < memory.index(
        "migrate_responses_loop_state_v10"
    )
    assert "checkpoint.status IN ('active', 'claimed')" in core
    assert "continuation.status IN ('pending', 'resolved', 'claimed')" in core
    assert "continuation.run_id IS NULL" in core
    assert "tool_permission_request" in core
    closure = _chat_failure_closure_procedure_sql()
    assert closure in core
    assert core.count(closure) == 1
    assert core.count("CALL vestry_close_failed_chat_runs_v2(") == 1
    assert "DROP PROCEDURE vestry_close_failed_chat_runs_v2" in core
    assert "chat_failure_closure_procedure_sql" not in wrapper
    assert "SELECT COALESCE(" in core
    assert "payload->'schema_version' = '10'::jsonb" in core
    assert "persisted_frontier_index = 0" in core
    assert "unscoped.matched_run_count <> 1" in core
    for source in (
        core,
        responses_loop_state_live_check(column="checkpoint"),
        bootstrap,
    ):
        lowered = source.lower()
        assert "force_final_synthesis" in lowered
        assert "emitted_source_urls" in lowered
        assert "schema_version}" in lowered
        assert ") is true" in lowered
    assert "rag_intent_checkpoints_loop_state_v10_live" in core
    assert "rag_tool_continuations_loop_state_v10_live" in core


def test_v11_hardcut_retires_v10_and_fences_current_runtime_schema() -> None:
    migration = V11_MIGRATION.read_text(encoding="utf-8")
    core = responses_loop_state_v11_hardcut_sql()
    memory = (ROOT / "vestry/infrastructure/runtime_store/store.py").read_text(
        encoding="utf-8"
    )
    bootstrap = (ROOT / "supabase/bootstrap/002_memory_schema.sql").read_text(
        encoding="utf-8"
    )
    expected_closure = _chat_failure_closure_procedure_sql().replace(
        "vestry_close_failed_chat_runs_v2",
        "vestry_close_failed_chat_runs_v3",
    )

    assert core in migration
    assert V11_MARKER in migration
    assert expected_closure in core
    assert core.count(expected_closure) == 1
    assert "payload->'schema_version' = '11'::jsonb" in core
    assert "payload ? 'onboarding_text_only_closeout'" in core
    checkpoint_v10_constraint = (
        "DROP CONSTRAINT IF EXISTS rag_intent_checkpoints_loop_state_v10_live"
    )
    continuation_v10_constraint = (
        "DROP CONSTRAINT IF EXISTS rag_tool_continuations_loop_state_v10_live"
    )
    assert checkpoint_v10_constraint in core
    assert continuation_v10_constraint in core
    assert "migrate_responses_loop_state_v11" in memory
    assert memory.index("migrate_responses_loop_state_v10") < memory.index(
        "migrate_responses_loop_state_v11"
    )
    local_schema = memory + responses_loop_state_live_check(column="checkpoint")
    for source, version in (
        (core, 11),
        (local_schema, LOOP_STATE_SCHEMA_VERSION),
        (bootstrap, LOOP_STATE_SCHEMA_VERSION),
    ):
        lowered = source.lower()
        assert f"rag_intent_checkpoints_loop_state_v{version}_live" in lowered
        assert f"rag_tool_continuations_loop_state_v{version}_live" in lowered
        assert f"'{version}'::jsonb" in lowered
        assert "onboarding_text_only_closeout" in lowered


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
async def test_local_hardcut_ignores_v1_marker_and_v2_is_idempotent() -> None:
    first = _Connection(
        applied_markers={"20260816-responses-loop-state-v10-hardcut-v1"}
    )
    assert await migrate_responses_loop_state_v10(_Memory(first)) is True  # type: ignore[arg-type]
    assert any(
        "CREATE OR REPLACE PROCEDURE vestry_close_failed_chat_runs_v2" in query
        for query, _args in first.commands
    )
    assert any(
        "intent_loop_state_requires_retirement" in query
        for query, _args in first.commands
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
    assert await migrate_responses_loop_state_v10(_Memory(repeated)) is False  # type: ignore[arg-type]
    assert not any(
        "intent_loop_state_requires_retirement" in query
        for query, _args in repeated.commands
    )


@pytest.mark.asyncio
async def test_local_v11_hardcut_is_marker_guarded_and_idempotent() -> None:
    first = _Connection(applied_markers={MARKER})
    migrated = await migrate_responses_loop_state_v11(_Memory(first))  # type: ignore[arg-type]
    assert migrated is True
    assert any(
        "CREATE OR REPLACE PROCEDURE vestry_close_failed_chat_runs_v3" in query
        for query, _args in first.commands
    )
    assert any(
        "rag_intent_checkpoints_loop_state_v11_live" in query
        for query, _args in first.commands
    )

    repeated = _Connection(applied_markers={V11_MARKER})
    migrated = await migrate_responses_loop_state_v11(_Memory(repeated))  # type: ignore[arg-type]
    assert migrated is False
    assert not any(
        "intent_loop_state_requires_retirement" in query
        for query, _args in repeated.commands
    )
