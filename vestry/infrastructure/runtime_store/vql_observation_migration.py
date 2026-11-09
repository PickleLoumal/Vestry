"""One-time conversion of VQL proofs, preserving every historical reference."""

import json

from vestry.infrastructure.runtime_store.migration_contract import (
    MIGRATION_EXECUTION_TIMEOUT_SECONDS,
    MIGRATION_STATEMENT_TIMEOUT_SECONDS,
)
from vestry.vql.observation_storage import observation_records, pack_observations

MIGRATION = "20261108-vql-columnar-observations-v1"


def convert_observations(payload):
    """Migration-only conversion; normal query readers accept only Arrow IPC."""
    if payload.get("protocol") != "vql/1":
        return False
    records = payload["observations"]
    if not isinstance(records, list):
        # Already converted records must still be a valid current proof.
        observation_records(payload)
        return False
    stored = pack_observations(records)
    if observation_records({"observations": stored}) != records:
        raise ValueError("VQL observation migration changed logical proof content")
    payload["observations"] = stored
    return True


async def migrate_vql_observations(conn):
    """Atomically convert proofs before the new backend accepts requests.

    Only canonical_payload's physical observations change. Source references,
    payload hashes, snapshot IDs and answer graphs retain their identities.
    The digest remains the canonical JSON of the decoded logical records.
    """
    async with conn.transaction():
        await conn.execute("SET LOCAL lock_timeout = '10s'")
        await conn.execute(
            "SELECT set_config('statement_timeout', $1, true)",
            f"{MIGRATION_STATEMENT_TIMEOUT_SECONDS}s",
            timeout=MIGRATION_EXECUTION_TIMEOUT_SECONDS,
        )
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", MIGRATION
        )
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM chat_schema_migrations WHERE name = $1)",
            MIGRATION,
        ):
            return 0
        changed = 0
        async for row in conn.cursor(
            "SELECT snapshot_id, payload FROM rag_tool_result_snapshots "
            "ORDER BY snapshot_id",
            prefetch=1,
        ):
            envelope = row["payload"]
            envelope = json.loads(envelope) if isinstance(envelope, str) else envelope
            payload = json.loads(envelope["canonical_payload"])
            if not convert_observations(payload):
                continue
            envelope["canonical_payload"] = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":")
            )
            await conn.execute(
                "UPDATE rag_tool_result_snapshots SET payload = $2::jsonb "
                "WHERE snapshot_id = $1",
                row["snapshot_id"],
                json.dumps(envelope, ensure_ascii=False, separators=(",", ":")),
            )
            changed += 1
        await conn.execute(
            "INSERT INTO chat_schema_migrations (name) VALUES ($1)", MIGRATION
        )
        return changed
