"""Old writers cannot destroy a new frontier; use real pooled transactions."""

import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from tests.test_response_history_storage_postgres import admit, checkpoint
from vestry.infrastructure.runtime_store.responses_loop_state_migration import (
    migrate_responses_loop_writer_capability,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    stable_payload_sha256,
)
from vestry.runtime.loop_state import ResponsesLoopState


@pytest.fixture
async def writers():
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    conn = await asyncpg.connect(dsn)
    schema = "writer_capability_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    modern = RuntimeStore(dsn=dsn)
    try:
        await conn.execute(f'SET search_path TO "{schema}", public')
        await modern._create_table_if_needed(conn)
        modern._pool = await asyncpg.create_pool(
            dsn,
            min_size=1,
            max_size=1,
            server_settings={"search_path": f"{schema}, public"},
        )
        modern._table_ensured = modern._runtime_persistence_hardcut_ensured = True

        @asynccontextmanager
        async def old_connection():
            # Same pool: transaction-local capability must not leak to the
            # following client, even when it reuses the same physical backend.
            async with modern._pool.acquire() as acquired:
                yield acquired

        legacy = SimpleNamespace(
            _connection=old_connection, _parse_jsonb=RuntimeStore._parse_jsonb
        )
        yield conn, modern, legacy
    finally:
        if modern._pool:
            await modern._pool.close()
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
async def test_old_claim_is_rejected_before_mutating_new_frontier(writers):
    conn, modern, legacy = writers
    candidate = checkpoint(count=0)
    store, lease = await admit(modern, candidate)
    await store.save(candidate, lease_id=lease)
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET lease_expires_at=now()-interval '1s'"
    )
    before = await conn.fetchrow("SELECT * FROM rag_intent_checkpoints")
    assert await migrate_responses_loop_writer_capability(modern)
    assert not await migrate_responses_loop_writer_capability(modern)
    old_store = DurableIntentCheckpointStore(memory=legacy)
    # claim() still has the legacy UPDATE-then-decode order. The database
    # prevents the UPDATE itself, not just its later decoder or abandon path.
    with pytest.raises(
        asyncpg.FeatureNotSupportedError, match="supports loop state 16"
    ):
        await old_store.claim(user_id="owner", session_id="session", run_id="run")
    assert await conn.fetchrow("SELECT * FROM rag_intent_checkpoints") == before
    with pytest.raises(asyncpg.FeatureNotSupportedError):
        await old_store.abandon(user_id="owner", session_id="session", run_id="run")
    assert await conn.fetchrow("SELECT * FROM rag_intent_checkpoints") == before
    assert (
        await store.claim(user_id="other-owner", session_id="session", run_id="run")
        is None
    )
    claimed = await store.claim(user_id="owner", session_id="session", run_id="run")
    assert claimed is not None
    assert claimed.checkpoint.loop_state.schema_version == 17
    assert (
        await conn.fetchval("SELECT checkpoint_hash FROM rag_intent_checkpoints")
        == before["checkpoint_hash"]
    )
    with pytest.raises(asyncpg.FeatureNotSupportedError):
        await conn.execute("DELETE FROM rag_intent_checkpoints")


@pytest.mark.asyncio
async def test_existing_v16_hash_and_permission_survive_cutover(writers):
    conn, modern, legacy = writers
    candidate = checkpoint(count=0)
    store, lease = await admit(modern, candidate)
    await store.save(candidate, lease_id=lease)
    payload = json.loads(
        await conn.fetchval("SELECT checkpoint FROM rag_intent_checkpoints")
    )
    state = payload["loop_state"]
    state["schema_version"] = 16
    state.pop("consumed_input_ordinal")
    state.pop("frontier_revision")
    digest = stable_payload_sha256(payload)
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET checkpoint=$1::jsonb, checkpoint_hash=$2, "
        "lease_expires_at=now()-interval '1s'",
        json.dumps(payload),
        digest,
    )
    await conn.execute(
        "INSERT INTO rag_tool_continuations(user_id,session_id,call_id,snapshot) "
        "VALUES ('owner','session','permission',$1::jsonb)",
        json.dumps({"loop_state": state}),
    )
    before = await conn.fetchrow("SELECT * FROM rag_intent_checkpoints")
    permission = await conn.fetchrow("SELECT * FROM rag_tool_continuations")
    await migrate_responses_loop_writer_capability(modern)
    assert await conn.fetchrow("SELECT * FROM rag_intent_checkpoints") == before
    assert await conn.fetchrow("SELECT * FROM rag_tool_continuations") == permission
    claimed = await DurableIntentCheckpointStore(memory=legacy).claim(
        user_id="owner", session_id="session", run_id="run"
    )
    assert claimed is not None
    assert claimed.checkpoint.loop_state.consumed_input_ordinal is None
    assert (
        await conn.fetchval("SELECT checkpoint_hash FROM rag_intent_checkpoints")
        == digest
    )
    await conn.execute("UPDATE rag_tool_continuations SET status='resolved'")


@pytest.mark.asyncio
async def test_permission_claim_and_foreign_mutation_roll_back_together(writers):
    conn, modern, _ = writers
    state = ResponsesLoopState.create().to_payload()
    await conn.execute(
        "INSERT INTO rag_tool_continuations(user_id,session_id,call_id,snapshot) "
        "VALUES ('owner','session','permission',$1::jsonb)",
        json.dumps({"loop_state": state}),
    )
    await conn.execute("CREATE TABLE other_mutation (value integer)")
    await migrate_responses_loop_writer_capability(modern)
    before = await conn.fetchrow("SELECT * FROM rag_tool_continuations")
    with pytest.raises(asyncpg.FeatureNotSupportedError):
        async with conn.transaction():
            await conn.execute("INSERT INTO other_mutation VALUES (1)")
            await conn.execute(
                "UPDATE rag_tool_continuations SET status='claimed', "
                "lease_id=gen_random_uuid()"
            )
    assert await conn.fetchval("SELECT count(*) FROM other_mutation") == 0
    assert await conn.fetchrow("SELECT * FROM rag_tool_continuations") == before
    async with modern._connection() as current:
        await current.execute("UPDATE rag_tool_continuations SET status='resolved'")
    assert (
        await conn.fetchval("SELECT status FROM rag_tool_continuations") == "resolved"
    )


@pytest.mark.asyncio
async def test_scope_and_capability_share_one_transaction_and_reset(writers):
    _, modern, legacy = writers
    with ledger_owner_scope("first-owner"):
        async with modern._transaction_connection(isolation="repeatable_read") as conn:
            assert (
                await conn.fetchval("SELECT current_setting('app.current_user_id')")
                == "first-owner"
            )
            assert (
                await conn.fetchval(
                    "SELECT current_setting('app.responses_loop_version')"
                )
                == "17"
            )
            assert (
                await conn.fetchval("SHOW transaction_isolation") == "repeatable read"
            )
    async with legacy._connection() as conn:
        assert not await conn.fetchval(
            "SELECT current_setting('app.responses_loop_version', true)"
        )
        assert not await conn.fetchval(
            "SELECT current_setting('app.current_user_id', true)"
        )
