"""Single owner for the forward-only runtime persistence hard cut."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
    MIGRATION_STATEMENT_TIMEOUT_SECONDS,
)

MIGRATION_NAME = "20261013-runtime-persistence-hardcut-v3"
# Keep the same lock as older binaries while upgrading the receipt version.
_MIGRATION_LOCK = "20260901-runtime-persistence-hardcut-v2"
_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20261013030000_runtime_persistence_hardcut_v3.sql"
)


class RuntimePersistenceHardcutError(RuntimeError):
    """The active RAG schema is not on the required runtime contract."""


class _Connection(Protocol):
    async def execute(
        self, query: str, *args: object, timeout: float | None = None
    ) -> str: ...

    async def fetchval(self, query: str, *args: object) -> object: ...

    def transaction(self): ...


def runtime_persistence_hardcut_sql() -> str:
    source = _MIGRATION_PATH.read_text(encoding="utf-8")
    start_marker = "-- vestry-runtime-persistence-hardcut:core:start"
    end_marker = "-- vestry-runtime-persistence-hardcut:core:end"
    start = source.find(start_marker)
    end = source.find(end_marker)
    if start < 0 or end < 0 or end <= start:
        raise RuntimeError("runtime persistence hardcut SQL section is missing")
    return source[start + len(start_marker) : end].strip()


async def apply_runtime_persistence_hardcut(conn: _Connection) -> None:
    """Migrate before any current-schema table/index bootstrap runs."""

    async with conn.transaction():
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            _MIGRATION_LOCK,
        )
        # V2's marker predates the replay repair; only V3 attests that the
        # complete current migration and its data checks committed together.
        complete = await _migration_complete(conn)
        if not complete:
            previous_timeout = await conn.fetchval("SHOW statement_timeout")
            await conn.execute(
                "SELECT set_config('statement_timeout', $1, true)",
                f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
            )
            await conn.execute(
                runtime_persistence_hardcut_sql(),
                timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
            )
            await conn.execute(
                "SELECT set_config('statement_timeout', $1, true)",
                previous_timeout,
            )
        await _verify_runtime_schema(conn)


async def verify_runtime_persistence_hardcut(conn: _Connection) -> None:
    """Check the committed migration receipt and schema, not historical rows.

    Data checks belong to the atomic migration that issues the V3 receipt.
    Re-running them at every connection bootstrap scans the entire transcript.
    """

    if not await _migration_complete(conn):
        raise RuntimePersistenceHardcutError(
            "RAG runtime persistence hardcut has not been applied"
        )
    await _verify_runtime_schema(conn)


async def _migration_complete(conn: _Connection) -> bool:
    if await conn.fetchval(
        "SELECT to_regclass('vestry_runtime_persistence_migrations')"
    ) is None:
        return False
    return await conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM vestry_runtime_persistence_migrations "
        "WHERE name = $1)",
        MIGRATION_NAME,
    ) is True


async def _verify_runtime_schema(conn: _Connection) -> None:
    legacy_columns = await conn.fetchval(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name IN (
                  'rag_intent_tool_executions',
                  'rag_intent_tool_execution_attempts'
              )
              AND column_name = 'read_only'
        )
        """
    )
    if legacy_columns is True:
        raise RuntimePersistenceHardcutError(
            "RAG runtime persistence retains the retired read_only column"
        )


__all__ = [
    "MIGRATION_NAME",
    "RuntimePersistenceHardcutError",
    "apply_runtime_persistence_hardcut",
    "runtime_persistence_hardcut_sql",
    "verify_runtime_persistence_hardcut",
]
