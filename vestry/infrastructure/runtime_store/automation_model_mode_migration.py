"""One-time hard-cut for canonical Automation model configuration."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
    MIGRATION_STATEMENT_TIMEOUT_SECONDS,
)

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


_MIGRATION_NAME = "20260816-automation-model-mode-hardcut-v2"
_MIGRATION_PATH = (
    Path(__file__).resolve().parents[3]
    / "supabase"
    / "migrations"
    / "20260816050000_automation_model_mode_hardcut_v2.sql"
)


def automation_model_mode_hardcut_sql() -> str:
    """Return the canonical data rewrite shared by cloud and local stores."""

    try:
        source = _MIGRATION_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            "required Automation model-mode migration is unavailable: "
            f"{_MIGRATION_PATH}"
        ) from exc
    start_marker = "-- vestry-automation-model-mode-hardcut:core:start"
    end_marker = "-- vestry-automation-model-mode-hardcut:core:end"
    start = source.find(start_marker)
    end = source.find(end_marker)
    if start < 0 or end < 0 or end <= start:
        raise RuntimeError("Automation model-mode migration section is missing")
    return source[start + len(start_marker) : end].strip()


async def migrate_automation_model_modes(memory: RuntimeStore) -> bool:
    """Canonicalize one local store and return whether the cutover ran."""

    async with memory._connection() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '10s'")
        await conn.execute(
            "SELECT set_config('statement_timeout', $1, true)",
            f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            "vestry:automation-model-mode-hardcut:v2",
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
            automation_model_mode_hardcut_sql(),
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1)",
            _MIGRATION_NAME,
        )
        return True


__all__ = [
    "automation_model_mode_hardcut_sql",
    "migrate_automation_model_modes",
]
