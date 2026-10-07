"""Single owner for the forward-only runtime persistence hard cut."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

MIGRATION_NAME = "20260901-runtime-persistence-hardcut-v2"
_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20260901010000_runtime_persistence_hardcut.sql"
)


class RuntimePersistenceHardcutError(RuntimeError):
    """The active RAG schema is not on the required runtime contract."""


class _Connection(Protocol):
    async def execute(self, query: str, *args: object) -> str: ...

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
            MIGRATION_NAME,
        )
        await conn.execute(runtime_persistence_hardcut_sql())
        await verify_runtime_persistence_hardcut(conn)


async def verify_runtime_persistence_hardcut(conn: _Connection) -> None:
    """Fail startup when the runtime role observes a pre-hardcut cloud schema."""

    marker_table = await conn.fetchval(
        "SELECT to_regclass('vestry_runtime_persistence_migrations')"
    )
    if marker_table is None:
        raise RuntimePersistenceHardcutError(
            "RAG runtime persistence hardcut has not been applied"
        )
    marker = await conn.fetchval(
        """
        SELECT EXISTS (
            SELECT 1
            FROM vestry_runtime_persistence_migrations
            WHERE name = $1
        )
        """,
        MIGRATION_NAME,
    )
    if marker is not True:
        raise RuntimePersistenceHardcutError(
            "RAG runtime persistence hardcut has not been applied"
        )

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

    event_table = await conn.fetchval("SELECT to_regclass('chat_run_events')")
    if event_table is not None:
        legacy_outcomes = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM chat_run_events
                WHERE event->>'event' = 'tool_result'
                  AND (
                      jsonb_typeof(event->'outcome') IS DISTINCT FROM 'object'
                      OR event #>> '{outcome,schema_version}' IS DISTINCT FROM '2'
                      OR event->'outcome' ? 'publication_state'
                  )
            )
            """
        )
        if legacy_outcomes is True:
            raise RuntimePersistenceHardcutError(
                "RAG runtime persistence retains a pre-v2 tool outcome"
            )

    protocol_table = await conn.fetchval("SELECT to_regclass('chat_protocol_records')")
    if protocol_table is not None:
        legacy_replay_outcomes = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM chat_protocol_records
                WHERE record_kind = 'sidecar'
                  AND payload->>'method' = 'vestry/tool/result'
                  AND (
                      jsonb_typeof(payload #> '{params,outcome}')
                          IS DISTINCT FROM 'object'
                      OR payload #>> '{params,outcome,schema_version}'
                          IS DISTINCT FROM '2'
                      OR payload #> '{params,outcome}' ? 'publication_state'
                  )
            )
            """
        )
        if legacy_replay_outcomes is True:
            raise RuntimePersistenceHardcutError(
                "RAG runtime persistence retains a pre-v2 tool replay outcome"
            )


__all__ = [
    "MIGRATION_NAME",
    "RuntimePersistenceHardcutError",
    "apply_runtime_persistence_hardcut",
    "runtime_persistence_hardcut_sql",
    "verify_runtime_persistence_hardcut",
]
