"""Append frontiers preserve exact recovery bytes without rewriting prefixes."""

import json
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from tests.test_model_tool_loop import _tool_snapshot
from tests.test_response_history_recovery_postgres import (
    history_database as _history_database,
)
from vestry.infrastructure.runtime_store import response_history_records as history
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.orchestrator.tool_pool import tool_pool_request_payload
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableIntentCorruption,
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
    stable_payload_sha256,
)
from vestry.runtime.loop_state import ResponsesLoopState

history_database = _history_database


def checkpoint(*, frontier=1, count=1, window=None):
    tools = _tool_snapshot({})
    return IntentFrontierCheckpoint(
        run_id="run",
        session_id="session",
        user_id="owner",
        actor="owner",
        query="Continue",
        provider="openai",
        provider_model="gpt-test",
        runtime_metadata={},
        frontier_index=frontier,
        next_input=[],
        tool_pool_request=tool_pool_request_payload(tools.request),
        contract_snapshot=IntentContractSnapshot(
            system_prompt="system",
            active_user_request="Continue",
            tool_snapshot_id=tools.snapshot_id,
            provider="openai",
            provider_model="gpt-test",
        ),
        loop_state=ResponsesLoopState.create(
            current_compaction_window_id=window,
            compaction_initial_input=({"role": "user", "content": "Continue"},),
            response_items=tuple(
                {
                    "type": "message",
                    "role": "user",
                    "content": str(index),
                }
                for index in range(count)
            ),
        ),
        continuation_state={
            "provider": "openai",
            "input": [
                {
                    "type": "reasoning",
                    "id": str(index),
                    "encrypted_content": f"opaque-{index}",
                }
                for index in range(count)
            ],
        },
    )


async def admit(memory, candidate):
    lease = str(uuid4())
    store = DurableIntentCheckpointStore(memory=memory)
    assert await store.admit(
        candidate.model_copy(
            update={
                "phase": "admitted",
                "frontier_index": 0,
                "loop_state": None,
                "continuation_state": None,
            }
        ),
        lease_id=lease,
    )
    return store, lease


@pytest.mark.asyncio
async def test_same_frontier_preserves_large_toast_value_and_renews_lease(
    history_database,
):
    import random
    import string

    conn, memory = history_database
    value = "".join(
        random.Random(42).choices(string.ascii_letters + string.digits, k=65536)
    )
    first = IntentFrontierCheckpoint.model_validate(
        {
            **checkpoint().storage_payload(),
            "next_input": [
                {
                    "type": "function_call_output",
                    "call_id": "synthetic",
                    "output": value,
                }
            ]
        }
    )
    store, lease = await admit(memory, first)
    assert await store.save(first, lease_id=lease)
    toast_table = await conn.fetchval(
        "SELECT reltoastrelid::regclass::text FROM pg_class "
        "WHERE oid='rag_intent_checkpoints'::regclass"
    )

    async def chunks():
        return set(await conn.fetch(f"SELECT chunk_id,chunk_seq FROM {toast_table}"))

    before = await chunks()
    assert before
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET lease_expires_at=now()-interval '1 second'"
    )
    assert await store.save(first, lease_id=lease)
    assert await chunks() == before
    assert await conn.fetchval(
        "SELECT lease_expires_at > now() FROM rag_intent_checkpoints"
    )
    assert not await store.save(first, lease_id=str(uuid4()))
    second = IntentFrontierCheckpoint.model_validate(
        {**first.storage_payload(), "frontier_index": 2, "next_input": []}
    )
    assert await store.save(second, lease_id=lease)
    assert (
        await store.read_checkpoint(user_id="owner", session_id="session", run_id="run")
        == second
    )


@pytest.mark.asyncio
async def test_append_only_suffix_idempotence_cas_and_compaction(
    history_database, monkeypatch
):
    conn, memory = history_database
    first = checkpoint(count=100)
    store, lease = await admit(memory, first)
    serialized = []
    original = history._item_payload

    def encode(item):
        serialized.append(item)
        return original(item)

    monkeypatch.setattr(history, "_item_payload", encode)
    assert await store.save(first, lease_id=lease)
    assert len(serialized) == 201
    serialized.clear()
    assert await store.save(first, lease_id=lease)
    assert serialized == []
    second = checkpoint(frontier=2, count=101)
    assert await store.save(second, lease_id=lease)
    assert len(serialized) == 2
    assert (
        await conn.fetchval("SELECT count(*) FROM rag_response_history_records") == 203
    )
    raw = json.loads(
        await conn.fetchval("SELECT checkpoint FROM rag_intent_checkpoints")
    )
    assert "response_items" not in raw["loop_state"]
    assert "compaction_initial_input" not in raw["loop_state"]
    assert "input" not in raw["continuation_state"]
    restored = await store.read_checkpoint(
        user_id="owner", session_id="session", run_id="run"
    )
    assert restored == second

    assert not await store.save(
        checkpoint(frontier=3, count=102), lease_id=str(uuid4())
    )
    assert (
        await conn.fetchval("SELECT count(*) FROM rag_response_history_records") == 203
    )
    compacted = checkpoint(frontier=3, window="compacted")
    assert await store.save(compacted, lease_id=lease)
    assert (
        await conn.fetchval("SELECT count(*) FROM rag_response_history_records") == 206
    )
    assert (
        await store.read_checkpoint(user_id="owner", session_id="session", run_id="run")
        == compacted
    )


@pytest.mark.asyncio
async def test_permission_shares_exact_prefix_and_restores_old_frontier(
    history_database,
):
    conn, memory = history_database
    first = checkpoint()
    store, lease = await admit(memory, first)
    assert await store.save(first, lease_id=lease)
    runtime = RuntimeStore()
    runtime._connection = memory._connection
    payload = {
        "loop_state": first.loop_state.to_payload(),
        "continuation_state": dict(first.continuation_state),
    }
    # Frozen provider input is thawed by the normal permission serializer.
    from vestry.runtime.json_types import thaw_json_value

    payload = thaw_json_value(payload)
    await runtime.persist_tool_continuation(
        snapshot=payload,
        user_id="owner",
        session_id="session",
        run_id="run",
        call_id="ask",
    )
    assert await conn.fetchval("SELECT count(*) FROM rag_response_history_records") == 3
    assert await store.save(checkpoint(frontier=2, count=2), lease_id=lease)
    assert (
        await runtime.load_tool_continuation(
            user_id="owner",
            session_id="session",
            call_id="ask",
        )
        == payload
    )
    await conn.execute("UPDATE rag_tool_continuations SET status='resolved'")
    assert (
        await runtime.claim_tool_continuation(
            user_id="owner",
            session_id="session",
            call_id="ask",
            lease_id=lease,
        )
        == payload
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("corruption", ["payload", "missing", "head", "envelope"])
async def test_corrupt_durable_history_rejected_before_recovery(
    history_database, corruption
):
    conn, memory = history_database
    first = checkpoint()
    store, lease = await admit(memory, first)
    assert await store.save(first, lease_id=lease)
    if corruption == "payload":
        await conn.execute(
            "UPDATE rag_response_history_records SET payload='{}' WHERE kind='native'"
        )
    elif corruption == "missing":
        await conn.execute(
            "DELETE FROM rag_response_history_records WHERE kind='native'"
        )
    else:
        raw = json.loads(
            await conn.fetchval("SELECT checkpoint FROM rag_intent_checkpoints")
        )
        if corruption == "head":
            raw["response_history"]["streams"]["native"]["head_hash"] = (
                history.EMPTY_HASH
            )
        else:
            raw["query"] = "Changed"
        await conn.execute(
            "UPDATE rag_intent_checkpoints "
            "SET checkpoint=$1::jsonb, checkpoint_hash=$2",
            json.dumps(raw),
            stable_payload_sha256(raw) if corruption == "head" else "wrong",
        )
    with pytest.raises(DurableIntentCorruption):
        await store.read_checkpoint(user_id="owner", session_id="session", run_id="run")


@pytest.mark.asyncio
async def test_inline_migration_preserves_lease_version_and_exact_recovery(
    history_database,
):
    conn, memory = history_database
    first = checkpoint()
    store, lease = await admit(memory, first)
    inline = first.storage_payload()
    await conn.execute(
        "UPDATE rag_intent_checkpoints SET checkpoint=$1::jsonb, checkpoint_hash=$2, "
        "frontier_index=1, version=7",
        json.dumps(inline),
        stable_payload_sha256(inline),
    )
    permission = {
        "loop_state": inline["loop_state"],
        "continuation_state": inline["continuation_state"],
    }
    await conn.execute(
        "INSERT INTO rag_tool_continuations "
        "(user_id,session_id,run_id,call_id,snapshot,version,lease_id) "
        "VALUES ('owner','session','run','ask',$1::jsonb,4,$2::uuid)",
        json.dumps(permission),
        lease,
    )
    async with conn.transaction():
        await history.migrate_response_histories(conn)
    async with conn.transaction():
        await history.migrate_response_histories(conn)
    row = await conn.fetchrow("SELECT version,lease_id FROM rag_intent_checkpoints")
    assert row["version"] == 7 and str(row["lease_id"]) == lease
    assert await conn.fetchval("SELECT count(*) FROM rag_response_history_records") == 3
    assert (
        await store.read_checkpoint(user_id="owner", session_id="session", run_id="run")
        == first
    )
    permission_row = await conn.fetchrow(
        "SELECT version, lease_id, snapshot FROM rag_tool_continuations"
    )
    assert permission_row["version"] == 4
    assert str(permission_row["lease_id"]) == lease
    restored = await history.hydrate_response_history(
        conn,
        json.loads(permission_row["snapshot"]),
        user_id="owner",
        session_id="session",
        run_id="run",
    )
    assert restored == permission


@pytest.mark.asyncio
async def test_history_append_failure_rolls_back_frontier(
    history_database, monkeypatch
):
    conn, memory = history_database
    first = checkpoint()
    store, lease = await admit(memory, first)

    async def failed_append(conn, records):
        await history.append_response_history(conn, records)
        raise RuntimeError("interrupted transaction")

    monkeypatch.setattr(
        "vestry.runtime.durable_intent.append_response_history", failed_append
    )
    with pytest.raises(RuntimeError, match="interrupted transaction"):
        await store.save(first, lease_id=lease)
    assert await conn.fetchval("SELECT frontier_index FROM rag_intent_checkpoints") == 0
    assert await conn.fetchval("SELECT count(*) FROM rag_response_history_records") == 0


@pytest.mark.asyncio
async def test_cloud_schema_append_uses_existing_owner_rls(history_database):
    conn, _ = history_database
    schema = await conn.fetchval("SELECT current_schema()")
    role = "response_history_" + uuid4().hex
    await conn.execute(f'CREATE ROLE "{role}"')
    try:
        await conn.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO "{role}"')
        await conn.execute("""
            CREATE FUNCTION current_memory_user_id() RETURNS text
            LANGUAGE SQL STABLE AS $$
                SELECT nullif(current_setting('app.current_user_id', true), '')
            $$
        """)
        migration = Path(
            "supabase/migrations/20261106160000_response_history_records.sql"
        ).read_text()
        await conn.execute(
            migration.replace("set search_path = memory, public;", "").replace(
                "to vestry_memory", f'to "{role}"'
            )
        )
        async with conn.transaction():
            await conn.execute(f'SET LOCAL ROLE "{role}"')
            await conn.execute("SELECT set_config('app.current_user_id','owner',true)")
            reference, records = await history.stage_response_history(
                conn,
                user_id="owner",
                session_id="session",
                run_id="run",
                window_id="initial",
                histories={
                    "canonical": [{"role": "user", "content": "Hello"}],
                    "native": [],
                    "initial": [],
                },
            )
            await history.append_response_history(conn, records)
            assert reference["streams"]["canonical"]["count"] == 1
            await conn.execute(
                "SELECT set_config('app.current_user_id','foreign',true)"
            )
            assert (
                await conn.fetchval("SELECT count(*) FROM rag_response_history_records")
                == 0
            )
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with conn.transaction():
                    await history.append_response_history(conn, records)
    finally:
        await conn.execute(f'DROP OWNED BY "{role}"')
        await conn.execute(f'DROP ROLE "{role}"')
