"""Versioned migrations for canonical provider-loop state."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
    MIGRATION_STATEMENT_TIMEOUT_SECONDS,
)

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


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
    memory: RuntimeStore,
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


async def migrate_responses_loop_state_v10(memory: RuntimeStore) -> bool:
    """Retire pre-v10 live frontiers and return whether the cutover ran."""

    return await _migrate_responses_loop_state(
        memory,
        migration_name=_V10_MIGRATION_NAME,
        migration_sql=responses_loop_state_hardcut_sql,
        advisory_lock="vestry:responses-loop-state-v10-hardcut:v2",
    )


async def migrate_responses_loop_state_v11(memory: RuntimeStore) -> bool:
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


# The first shipped v13 still required force_final_synthesis. A new migration
# identity also reaches installations that already recorded that older contract.
_V13_MIGRATION_NAME = "20260917-responses-loop-state-v13-retired-latches-v2"


def _upgrade_proposal_completion(payload: dict) -> dict:
    """Remove retired tool-disable latches without replaying committed work."""
    state = dict(payload["loop_state"])
    version = state.get("schema_version")
    if version not in (12, 13):
        raise ValueError("Proposal completion migration requires v12 or v13 state")
    for field in ("proposal_text_only_closeout", "force_final_synthesis"):
        if version == 13 and field not in state:
            continue
        if not isinstance(state.pop(field, None), bool):
            raise ValueError(f"Legacy {field} state must be boolean")
    state["schema_version"] = 13
    upgraded = {**payload, "loop_state": state}
    _upgrade_progress_history(upgraded)
    return upgraded


_V14_MIGRATION_NAME = "20261003-responses-loop-state-v14-progress-history"


def _upgrade_progress_history(payload: dict) -> dict:
    """Retain the known frontier and all committed work under the current schema."""
    state = dict(payload["loop_state"])
    if state.get("schema_version") != 13:
        raise ValueError("Progress history migration requires v13 state")
    last_fingerprint = state.pop("last_frontier_fingerprint")
    state["seen_frontier_fingerprints"] = (
        [last_fingerprint] if last_fingerprint is not None else []
    )
    state["schema_version"] = 14
    upgraded = {**payload, "loop_state": state}
    _upgrade_answer_state(upgraded)
    return upgraded


def _upgrade_answer_state(payload: dict) -> dict:
    """Move a retained draft into ordinary history; remove the selector state."""
    from vestry.runtime.transcript_items import ModelResponseItem

    state = dict(payload["loop_state"])
    if state.get("schema_version") != 14:
        raise ValueError("Answer state migration requires v14 state")
    draft = state.pop("answer_draft", None)
    if draft is not None:
        draft = ModelResponseItem.model_validate(draft).model_dump(
            mode="json", exclude_none=True
        )
        items = list(state["response_items"])
        if not any(item.get("item_id") == draft["item_id"] for item in items):
            items.append(draft)
        state["response_items"] = items
    state["schema_version"] = 15
    upgraded = {**payload, "loop_state": state}
    _upgrade_progress_state(upgraded)
    return upgraded


def _upgrade_progress_state(payload: dict) -> dict:
    """Discard retired progress hashes; retain all committed work and evidence."""
    from vestry.runtime.loop_state import ResponsesLoopState

    state = dict(payload["loop_state"])
    if state.get("schema_version") != 15:
        raise ValueError("Progress-state migration requires v15 state")
    del state["seen_frontier_fingerprints"]
    del state["repeated_frontier_count"]
    state.update(schema_version=16, empty_response_count=0)
    validated = ResponsesLoopState.model_validate(state).to_payload()
    # This historical migration still emits its original v16 contract. The
    # current reader can upgrade it without rewriting an existing row/hash.
    validated["schema_version"] = 16
    validated.pop("consumed_input_ordinal", None)
    validated.pop("frontier_revision", None)
    return {
        **payload,
        "loop_state": validated,
    }


async def migrate_responses_loop_state_v16(memory: RuntimeStore) -> bool:
    return await _migrate_live_loop_state(
        memory,
        version=16,
        migration_name="20261016-responses-loop-state-v16-remove-progress-hashes",
        upgrade=_upgrade_progress_state,
    )


async def migrate_responses_loop_state_v15(memory: RuntimeStore) -> bool:
    return await _migrate_live_loop_state(
        memory,
        version=15,
        migration_name="20261015-responses-loop-state-v15-answer-history",
        upgrade=_upgrade_answer_state,
    )


async def migrate_responses_loop_state_v12(memory: RuntimeStore) -> bool:
    return await _migrate_live_loop_state(
        memory,
        version=12,
        migration_name=_V12_MIGRATION_NAME,
        upgrade=_upgrade_evidence_working_set,
    )


async def migrate_responses_loop_state_v13(memory: RuntimeStore) -> bool:
    return await _migrate_live_loop_state(
        memory,
        version=13,
        migration_name=_V13_MIGRATION_NAME,
        upgrade=_upgrade_proposal_completion,
    )


async def migrate_responses_loop_state_v14(memory: RuntimeStore) -> bool:
    return await _migrate_live_loop_state(
        memory,
        version=14,
        migration_name=_V14_MIGRATION_NAME,
        upgrade=_upgrade_progress_history,
    )


def responses_loop_state_live_check(*, column: str, version: int = 17) -> str:
    """One SQL contract for fresh tables and upgraded recovery rows."""
    closeout_check = (
        f"AND jsonb_typeof({column} #> "
        "'{loop_state,force_final_synthesis}') = 'boolean'"
        if version == 12
        else f"AND NOT ({column}->'loop_state' ?| ARRAY["
        "'proposal_text_only_closeout', 'force_final_synthesis'])"
    )
    progress_check = (
        f"AND jsonb_typeof({column} #> "
        "'{loop_state,seen_frontier_fingerprints}') = 'array' "
        f"AND NOT ({column}->'loop_state' ? 'last_frontier_fingerprint')"
        if 14 <= version < 16
        else ""
    )
    if version >= 16:
        progress_check = (
            f"AND jsonb_typeof({column} #> "
            "'{loop_state,empty_response_count}') = 'number' "
            f"AND NOT ({column}->'loop_state' ?| ARRAY["
            "'last_frontier_fingerprint', 'seen_frontier_fingerprints', "
            "'repeated_frontier_count'])"
        )
    answer_check = (
        f"AND NOT ({column}->'loop_state' ? 'answer_draft')" if version >= 15 else ""
    )
    version_check = f"{column} #> '{{loop_state,schema_version}}' = '{version}'::jsonb"
    if version == 17:
        version_check = f"""{column} #> '{{loop_state,schema_version}}'
             IN ('16'::jsonb, '17'::jsonb)
        AND ({column} #> '{{loop_state,schema_version}}' = '16'::jsonb
             OR (jsonb_typeof({column} #> '{{loop_state,consumed_input_ordinal}}')
                    IN ('null', 'number')
                 AND jsonb_typeof({column} #> '{{loop_state,frontier_revision}}')
                    IN ('null', 'number')))"""
    state_check = f"""(
        jsonb_typeof({column}->'loop_state') = 'object'
        AND {version_check}
        AND jsonb_typeof(
            {column} #> '{{loop_state,visible_evidence_ids}}'
        ) = 'array'
        AND NOT ({column}->'loop_state' ?| ARRAY[
            'catalog_seen_evidence_ids', 'catalog_delivered_risk_evidence_ids',
            'emitted_source_urls', 'onboarding_text_only_closeout'
        ])
        {closeout_check}
        {progress_check}
        {answer_check}
    ) IS TRUE"""
    if column == "checkpoint":
        return f"""CHECK (status NOT IN ('active', 'claimed') OR (
            {state_check} OR (
                frontier_index = 0 AND checkpoint->>'phase' = 'admitted'
                AND checkpoint->'frontier_index' = '0'::jsonb
                AND (NOT (checkpoint ? 'loop_state')
                     OR checkpoint->'loop_state' = 'null'::jsonb)
            ) IS TRUE
        ))"""
    return (
        f"CHECK (status NOT IN ('pending', 'resolved', 'claimed') OR ({state_check}))"
    )


async def migrate_responses_loop_state_v17(memory: RuntimeStore) -> bool:
    """Admit v17 writers while preserving v16 live payloads, leases and hashes."""
    name = "20261115-responses-loop-state-v17-input-consumption"
    async with memory._connection() as conn, conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '10s'")
        await conn.execute(
            "SELECT set_config('statement_timeout', $1, true)",
            f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
        )
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", name
        )
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)", name
        ):
            return False
        await conn.execute(
            "LOCK TABLE rag_intent_checkpoints, rag_tool_continuations "
            "IN ACCESS EXCLUSIVE MODE"
        )
        for table, column in (
            ("rag_intent_checkpoints", "checkpoint"),
            ("rag_tool_continuations", "snapshot"),
        ):
            for version in (16, 17):
                await conn.execute(
                    f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS "
                    f"{table}_loop_state_v{version}_live"
                )
            await conn.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT {table}_loop_state_v17_live "
                + responses_loop_state_live_check(column=column)
            )
        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1)", name
        )
        return True


async def migrate_responses_loop_writer_capability(memory: RuntimeStore) -> bool:
    path = (
        Path(__file__).resolve().parents[3]
        / "supabase"
        / "migrations"
        / "20261116020605_responses_loop_writer_capability.sql"
    )
    return await _migrate_responses_loop_state(
        memory,
        migration_name="20261116-responses-loop-writer-capability",
        migration_sql=lambda: _migration_section(path, marker="writer-capability"),
        advisory_lock="vestry:responses-loop-writer-capability",
    )


async def _migrate_live_loop_state(
    memory: RuntimeStore,
    *,
    version: int,
    migration_name: str,
    upgrade: Callable[[dict], dict],
) -> bool:
    """Upgrade live states atomically; preserve leases, decisions and tool outputs.

    Both local and hosted stores run this through RuntimeStore initialization.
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
            {
                12: "vestry:responses-loop-state-v12:evidence-working-set",
                13: "vestry:responses-loop-state-v13:proposal-completion",
                14: "vestry:responses-loop-state-v14:progress-history",
                15: "vestry:responses-loop-state-v15:answer-history",
                16: "vestry:responses-loop-state-v16:remove-progress-hashes",
            }[version],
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
            for constraint_version in (11, 12, 13, 14, 15, 16):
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
            source_versions = {
                12: "'11'::jsonb",
                13: "'12'::jsonb, '13'::jsonb",
                14: "'13'::jsonb",
                15: "'14'::jsonb",
                16: "'15'::jsonb",
            }[version]
            rows = await conn.fetch(
                f"SELECT * FROM {table} WHERE status IN ({statuses}) "
                f"AND {column} #> '{{loop_state,schema_version}}' "
                f"IN ({source_versions})"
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
            await conn.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT "
                f"{table}_loop_state_v{version}_live "
                + responses_loop_state_live_check(column=column, version=version)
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
    "migrate_responses_loop_state_v14",
    "migrate_responses_loop_state_v15",
    "migrate_responses_loop_state_v16",
    "migrate_responses_loop_state_v17",
    "responses_loop_state_hardcut_sql",
    "responses_loop_state_live_check",
    "responses_loop_state_v11_hardcut_sql",
]
