"""One-time hard-cut for the canonical ResponsesLoopState v10 contract."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from vestry.infrastructure.rag.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
    MIGRATION_STATEMENT_TIMEOUT_SECONDS,
)

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService


_V10_MIGRATION_NAME = "20260816-responses-loop-state-v10-hardcut-v2"
_V10_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20260816060000_responses_loop_state_v10_hardcut_v2.sql"
)
_V11_MIGRATION_NAME = "20260904010000-responses-loop-state-v11-hardcut-v1"
_V11_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20260904010000_responses_loop_state_v11_hardcut_v1.sql"
)


def _migration_section(path: Path, *, marker: str) -> str:
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            f"required Responses loop-state migration is unavailable: {path}"
        ) from exc
    start_marker = f"-- vestry-responses-loop-state-{marker}:core:start"
    end_marker = f"-- vestry-responses-loop-state-{marker}:core:end"
    start = source.find(start_marker)
    end = source.find(end_marker)
    if start < 0 or end < 0 or end <= start:
        raise RuntimeError("Responses loop-state migration section is missing")
    return source[start + len(start_marker) : end].strip()


def responses_loop_state_hardcut_sql() -> str:
    """Return the canonical v10 retirement shared by cloud and local stores."""

    return _migration_section(_V10_MIGRATION_PATH, marker="v10-hardcut")


def responses_loop_state_v11_hardcut_sql() -> str:
    """Return the canonical v11 retirement shared by cloud and local stores."""

    return _migration_section(_V11_MIGRATION_PATH, marker="v11-hardcut")


async def _migrate_responses_loop_state(
    memory: MemoryService,
    *,
    migration_name: str,
    migration_sql: Callable[[], str],
    advisory_lock: str,
) -> bool:
    async with memory._connection() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '10s'")
        await conn.execute(
            "SELECT set_config('statement_timeout', $1, true)",
            f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            advisory_lock,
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
            migration_name,
        ):
            return False
        await conn.execute(
            migration_sql(),
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1)",
            migration_name,
        )
        return True


async def migrate_responses_loop_state_v10(memory: MemoryService) -> bool:
    """Retire pre-v10 live frontiers and return whether the cutover ran."""

    return await _migrate_responses_loop_state(
        memory,
        migration_name=_V10_MIGRATION_NAME,
        migration_sql=responses_loop_state_hardcut_sql,
        advisory_lock="vestry:responses-loop-state-v10-hardcut:v2",
    )


async def migrate_responses_loop_state_v11(memory: MemoryService) -> bool:
    """Retire pre-v11 live frontiers and return whether the cutover ran."""

    return await _migrate_responses_loop_state(
        memory,
        migration_name=_V11_MIGRATION_NAME,
        migration_sql=responses_loop_state_v11_hardcut_sql,
        advisory_lock="vestry:responses-loop-state-v11-hardcut:v1",
    )


__all__ = [
    "migrate_responses_loop_state_v10",
    "migrate_responses_loop_state_v11",
    "responses_loop_state_hardcut_sql",
    "responses_loop_state_v11_hardcut_sql",
]
