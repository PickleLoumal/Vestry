"""Allow explicit provisional assistant phases in the durable chat contract."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
    MIGRATION_STATEMENT_TIMEOUT_SECONDS,
)

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


_MIGRATION_NAME = "20261013-assistant-stream-phase-v1"
_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20261013020000_assistant_stream_phase.sql"
)


def assistant_stream_phase_sql() -> str:
    """Return the constraint upgrade shared by cloud and local stores."""

    try:
        source = _MIGRATION_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            "required assistant streaming phase migration is unavailable: "
            f"{_MIGRATION_PATH}"
        ) from exc
    start_marker = "-- vestry-assistant-stream-phase:core:start"
    end_marker = "-- vestry-assistant-stream-phase:core:end"
    start = source.find(start_marker)
    end = source.find(end_marker)
    if start < 0 or end < 0 or end <= start:
        raise RuntimeError("assistant streaming phase migration section is missing")
    return source[start + len(start_marker) : end].strip()


async def migrate_assistant_stream_phase(memory: RuntimeStore) -> bool:
    """Upgrade one local store and return whether the migration ran."""

    async with memory._connection() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '10s'")
        await conn.execute(
            "SELECT set_config('statement_timeout', $1, true)",
            f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            "vestry:assistant-stream-phase:v1",
        )
        await conn.execute(
            """
            SELECT set_config(
                'search_path',
                quote_ident(current_schema()) || ', memory, public',
                true
            )
            """
        )
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)",
            _MIGRATION_NAME,
        ):
            return False
        await conn.execute(
            assistant_stream_phase_sql(),
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1)",
            _MIGRATION_NAME,
        )
        return True


__all__ = [
    "assistant_stream_phase_sql",
    "migrate_assistant_stream_phase",
]
