from __future__ import annotations

from pathlib import Path

import pytest

from vestry.infrastructure.runtime_store.goal_automation_capability_migration import (
    goal_automation_capability_hardcut_sql,
    migrate_goal_automation_capabilities,
)
from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
)

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT
    / "supabase"
    / "migrations"
    / "20260822010000_goal_automation_capability_hardcut_v1.sql"
)
MARKER = "20260822-goal-automation-capability-hardcut-v1"


def test_hardcut_has_no_runtime_compatibility_surface() -> None:
    migration = MIGRATION.read_text(encoding="utf-8")
    core = goal_automation_capability_hardcut_sql()
    memory = (ROOT / "vestry/infrastructure/runtime_store/store.py").read_text(
        encoding="utf-8"
    )

    assert core in migration
    assert MARKER in migration
    assert "WHERE status = 'queued'" in core
    assert "WHERE status IN ('running', 'needs_approval')" not in core
    assert "version = version + 1" in core
    assert "goal_portfolio_read" in core
    assert "quant_get_goals" in core
    assert "migrate_goal_automation_capabilities" in memory
    assert memory.index("migrate_responses_loop_state_v11") < memory.index(
        "migrate_goal_automation_capabilities"
    )


class _Transaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Connection:
    def __init__(self, *, applied: bool = False) -> None:
        self.applied = applied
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
        return self.applied and bool(args and args[0] == MARKER)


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
async def test_local_hardcut_is_durable_and_idempotent() -> None:
    first = _Connection()
    assert await migrate_goal_automation_capabilities(_Memory(first)) is True  # type: ignore[arg-type]
    assert any(
        "hardcut_goal_automation_config" in query for query, _args in first.commands
    )
    assert any(
        "INSERT INTO chat_schema_migrations" in query
        for query, _args in first.commands
    )
    assert MIGRATION_EXECUTION_TIMEOUT_SECONDS in first.timeouts

    repeated = _Connection(applied=True)
    assert await migrate_goal_automation_capabilities(_Memory(repeated)) is False  # type: ignore[arg-type]
    assert not any(
        "hardcut_goal_automation_config" in query
        for query, _args in repeated.commands
    )
