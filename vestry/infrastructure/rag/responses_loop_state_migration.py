"""Versioned migrations for canonical provider-loop state."""

from __future__ import annotations

import json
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


_V12_MIGRATION_NAME = "20260910-responses-loop-state-v12-evidence-working-set"


def _upgrade_evidence_working_set(payload: dict) -> dict:
    """Rename delivery bookkeeping without losing a resumable frontier."""
    state = dict(payload["loop_state"])
    if state.get("schema_version") != 11:
        raise ValueError("Evidence working-set migration requires v11 state")
    state["schema_version"] = 12
    state["visible_evidence_ids"] = sorted(
        set(state.pop("catalog_seen_evidence_ids"))
        | set(state.pop("catalog_delivered_risk_evidence_ids"))
    )
    upgraded = {**payload, "loop_state": state}
    # Validate the complete retained state using the current contract, while
    # this historical migration still commits its own v12 wire version.
    _upgrade_proposal_completion(upgraded)
    return upgraded


_V13_MIGRATION_NAME = "20260913-responses-loop-state-v13-proposal-completion"


def _upgrade_proposal_completion(payload: dict) -> dict:
    """Remove retired tool-disable latches without replaying committed work."""
    from vestry.runtime.loop_state import ResponsesLoopState

    state = dict(payload["loop_state"])
    if state.get("schema_version") != 12:
        raise ValueError("Proposal completion migration requires v12 state")
    for field in ("proposal_text_only_closeout", "force_final_synthesis"):
        if not isinstance(state.pop(field), bool):
            raise ValueError(f"Legacy {field} state must be boolean")
    state["schema_version"] = 13
    validated = ResponsesLoopState.model_validate(state)
    return {**payload, "loop_state": validated.to_payload()}


async def migrate_responses_loop_state_v12(memory: MemoryService) -> bool:
    return await _migrate_live_loop_state(
        memory,
        version=12,
        migration_name=_V12_MIGRATION_NAME,
        upgrade=_upgrade_evidence_working_set,
    )


async def migrate_responses_loop_state_v13(memory: MemoryService) -> bool:
    return await _migrate_live_loop_state(
        memory,
        version=13,
        migration_name=_V13_MIGRATION_NAME,
        upgrade=_upgrade_proposal_completion,
    )


async def _migrate_live_loop_state(
    memory: MemoryService,
    *,
    version: int,
    migration_name: str,
    upgrade: Callable[[dict], dict],
) -> bool:
    """Upgrade live states atomically; preserve leases, decisions and tool outputs.

    Both local and hosted stores run this through MemoryService initialization.
    Python computes the existing canonical JSON hash, avoiding a different SQL
    numeric/string serializer invalidating otherwise resumable checkpoints.
    """
    from vestry.runtime.durable_intent import stable_payload_sha256

    async with memory._connection() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '10s'")
        await conn.execute(
            "SELECT set_config('statement_timeout', $1, true)",
            f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
        )
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            "vestry:responses-loop-state-v12:evidence-working-set"
            if version == 12
            else "vestry:responses-loop-state-v13:proposal-completion",
        )
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)",
            migration_name,
        ):
            return False
        # A migration is a startup operation. Table locks fence old writers
        # until all rows and constraints agree; no run is retired or replayed.
        await conn.execute(
            "LOCK TABLE rag_intent_checkpoints, rag_tool_continuations "
            "IN ACCESS EXCLUSIVE MODE"
        )
        for table in ("rag_intent_checkpoints", "rag_tool_continuations"):
            for constraint_version in (11, 12, 13):
                await conn.execute(
                    f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS "
                    f"{table}_loop_state_v{constraint_version}_live"
                )
        for table, column, key, statuses in (
            ("rag_intent_checkpoints", "checkpoint", "run_id", "'active', 'claimed'"),
            (
                "rag_tool_continuations",
                "snapshot",
                "call_id",
                "'pending', 'resolved', 'claimed'",
            ),
        ):
            rows = await conn.fetch(
                f"SELECT * FROM {table} WHERE status IN ({statuses}) "
                f"AND {column} #> '{{loop_state,schema_version}}' "
                f"= '{version - 1}'::jsonb"
            )
            for row in rows:
                payload = row[column]
                if isinstance(payload, str):
                    payload = json.loads(payload)
                if column == "checkpoint" and row[
                    "checkpoint_hash"
                ] != stable_payload_sha256(payload):
                    raise ValueError("Cannot migrate a corrupt intent checkpoint")
                upgraded = upgrade(payload)
                serialized = json.dumps(
                    upgraded, ensure_ascii=False, separators=(",", ":")
                )
                if column == "checkpoint":
                    await conn.execute(
                        f"UPDATE {table} SET checkpoint = $4::jsonb, "
                        "checkpoint_hash = $5 "
                        f"WHERE user_id = $1 AND session_id = $2 AND {key} = $3",
                        row["user_id"],
                        row["session_id"],
                        row[key],
                        serialized,
                        stable_payload_sha256(upgraded),
                    )
                else:
                    await conn.execute(
                        f"UPDATE {table} SET snapshot = $4::jsonb "
                        f"WHERE user_id = $1 AND session_id = $2 AND {key} = $3",
                        row["user_id"],
                        row["session_id"],
                        row[key],
                        serialized,
                    )
            closeout_check = (
                f"AND jsonb_typeof({column} #> "
                "'{loop_state,force_final_synthesis}') = 'boolean'"
                if version == 12
                else f"AND NOT ({column}->'loop_state' ?| ARRAY["
                "'proposal_text_only_closeout', 'force_final_synthesis'])"
            )
            state_check = f"""(
                jsonb_typeof({column}->'loop_state') = 'object'
                AND {column} #> '{{loop_state,schema_version}}' = '{version}'::jsonb
                AND jsonb_typeof(
                    {column} #> '{{loop_state,visible_evidence_ids}}'
                ) = 'array'
                AND NOT ({column}->'loop_state' ?| ARRAY[
                    'catalog_seen_evidence_ids', 'catalog_delivered_risk_evidence_ids',
                    'emitted_source_urls', 'onboarding_text_only_closeout'
                ])
                {closeout_check}
            ) IS TRUE"""
            admitted = (
                f""" OR (
                frontier_index = 0 AND {column}->>'phase' = 'admitted'
                AND {column}->'frontier_index' = '0'::jsonb
                AND (NOT ({column} ? 'loop_state')
                     OR {column}->'loop_state' = 'null'::jsonb)
            ) IS TRUE"""
                if column == "checkpoint"
                else ""
            )
            await conn.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT "
                f"{table}_loop_state_v{version}_live "
                f"CHECK (status NOT IN ({statuses}) OR ({state_check}{admitted}))"
            )
        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1)", migration_name
        )
        return True


__all__ = [
    "migrate_responses_loop_state_v10",
    "migrate_responses_loop_state_v11",
    "migrate_responses_loop_state_v12",
    "migrate_responses_loop_state_v13",
    "responses_loop_state_hardcut_sql",
    "responses_loop_state_v11_hardcut_sql",
]
