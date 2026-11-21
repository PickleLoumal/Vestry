"""Real PostgreSQL regressions for beta replay and proof persistence failures."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime

import pytest
import pytest_asyncio

from vestry.attribution.source_snapshot import (
    ToolResultProofRef,
    ToolResultSnapshot,
    persist_tool_result_snapshot_with_retry,
)
from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.infrastructure.runtime_store.runtime_persistence_hardcut import (
    apply_runtime_persistence_hardcut,
    verify_runtime_persistence_hardcut,
)
from vestry.infrastructure.runtime_store.store import (
    RuntimeStore,
    _tool_result_storage_migration_sql,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventRecord, ChatRunEventStore
from vestry.runtime.chat_turn_control import PostgresChatTurnControl
from vestry.runtime.contracts import ToolResultEvent


@pytest_asyncio.fixture
async def persistence_store(tmp_path):
    postgres = EmbeddedPostgres(tmp_path / "home", preferred_port=38704)
    memory = None
    try:
        runtime = postgres.ensure_running()
        postgres.ensure_database(runtime, "vestry_rag")
        memory = RuntimeStore(dsn=runtime.dsn("vestry_rag"))
        await memory._ensure_pool()
        memory._table_ensured = True
        memory._runtime_persistence_hardcut_ensured = True
        async with memory._pool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE chat_run_events (
                    global_seq bigint PRIMARY KEY, run_id text, session_id text,
                    user_id text, seq bigint, item_kind text, event jsonb,
                    created_at timestamptz);
                CREATE TABLE chat_turns (
                    user_id text, session_id text, turn_id text,
                    PRIMARY KEY (user_id, session_id, turn_id));
                CREATE TABLE chat_protocol_records (
                    user_id text, thread_id text, turn_id text, sequence bigint,
                    source_key text, source_sequence bigint, record_kind text,
                    payload jsonb, context_only boolean DEFAULT false,
                    created_at timestamptz,
                    PRIMARY KEY (user_id, thread_id, sequence),
                    UNIQUE (user_id, thread_id, source_key, source_sequence));
                CREATE TABLE chat_protocol_thread_state (
                    user_id text, thread_id text, next_sequence bigint,
                    updated_at timestamptz DEFAULT now(),
                    PRIMARY KEY (user_id, thread_id));
                CREATE TABLE rag_tool_result_snapshots (
                    snapshot_id text PRIMARY KEY, interaction_id text,
                    user_id text, session_id text, run_id text, call_id text,
                    tool_name text, ledger_id text, arguments_hash text,
                    payload_hash text, canonicalization_version text,
                    extractor_version text, payload jsonb,
                    captured_at timestamptz,
                    UNIQUE (user_id, run_id, call_id));
            """)
        yield memory
    finally:
        if memory is not None:
            await memory.close()
        postgres.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("publication_suppressed", [False, True])
@pytest.mark.parametrize(
    "prior_receipt",
    [
        None,
        "20260901-runtime-persistence-hardcut-v2",
        "20261013-runtime-persistence-hardcut-v3",
    ],
)
@pytest.mark.parametrize("legacy_sidecar", [False, True])
@pytest.mark.parametrize("source_owner", ["owner", None])
async def test_hardcut_upgrades_both_durable_tool_projections_without_replay_conflict(
    persistence_store,
    publication_suppressed,
    prior_receipt,
    legacy_sidecar,
    source_owner,
):
    memory = persistence_store
    control = PostgresChatTurnControl(
        memory=memory, event_store=ChatRunEventStore(memory=memory)
    )
    projector = ChatProtocolProjector(control)
    now = datetime(2026, 10, 7, tzinfo=UTC)
    event = {
        "event": "tool_result",
        "run_id": "run",
        "sequence": 1,
        "node": "agent",
        "call_id": "call",
        "tool_name": "automation_query",
        "status": "error" if publication_suppressed else "success",
        "summary": "Loaded skills",
        "output": {"items": []},
        "outcome": {
            "schema_version": 1,
            "kind": "publication_suppressed" if publication_suppressed else "succeeded",
            "execution_state": "completed",
            "side_effect_state": "none",
            "publication_state": "suppressed"
            if publication_suppressed
            else "published",
            "response_action": "stop" if publication_suppressed else "continue",
            "error_code": "suppressed" if publication_suppressed else None,
        },
    }
    record = ChatRunEventRecord(
        1, "run", "thread", "owner", 1, "emitted_event", event, now
    )
    async with memory._connection() as conn:
        await conn.execute("INSERT INTO chat_turns VALUES ('owner','thread','run')")
        await conn.execute(
            "INSERT INTO chat_run_events VALUES "
            "(1,'run','thread','owner',1,'emitted_event',$1::jsonb,$2)",
            json.dumps(event),
            now,
        )
    # These are the already persisted v1 protocol records on an upgraded install.
    await projector.project(record, user_id="owner", thread_id="thread")
    if legacy_sidecar:
        async with memory._connection() as conn:
            await conn.execute(
                "INSERT INTO chat_protocol_records "
                "(user_id,thread_id,turn_id,sequence,source_key,source_sequence,"
                "record_kind,payload,context_only,created_at) VALUES "
                "('owner','thread','run',2,'rollout:run:emitted_event:1',1,"
                "'sidecar',$1::jsonb,false,$2)",
                json.dumps(
                    {
                        "method": "vestry/tool/result",
                        "params": {k: v for k, v in event.items() if k != "event"},
                    }
                ),
                now,
            )
            await conn.execute("UPDATE chat_protocol_thread_state SET next_sequence=3")
    before = await control.protocol_records(user_id="owner", thread_id="thread")
    async with memory._connection() as conn:
        await conn.execute("UPDATE chat_run_events SET user_id=$1", source_owner)
        await conn.execute(
            "INSERT INTO chat_protocol_records "
            "SELECT 'other','unrelated',turn_id,sequence,source_key,source_sequence,"
            "record_kind,payload,context_only,created_at FROM chat_protocol_records "
            "WHERE record_kind='item_completed' AND user_id='owner'"
        )
        unrelated = await conn.fetchval(
            "SELECT payload FROM chat_protocol_records WHERE user_id='other'"
        )
        if prior_receipt:
            # The historical V2 receipt did not yet cover replay repair.
            from pathlib import Path

            from vestry.infrastructure.runtime_store import runtime_persistence_hardcut

            if prior_receipt.endswith("v3"):
                source = (
                    Path(runtime_persistence_hardcut.__file__).resolve().parents[3]
                    / "supabase"
                    / "migrations"
                    / "20261013030000_runtime_persistence_hardcut_v3.sql"
                ).read_text()
                await conn.execute(
                    source.split("-- vestry-runtime-persistence-hardcut:core:start")[
                        1
                    ].split("-- vestry-runtime-persistence-hardcut:core:end")[0]
                )
            else:
                await conn.execute(
                    "CREATE TABLE vestry_runtime_persistence_migrations "
                    "(name text PRIMARY KEY, applied_at timestamptz DEFAULT now())"
                )
                await conn.execute(
                    "INSERT INTO vestry_runtime_persistence_migrations "
                    "(name) VALUES ($1)",
                    prior_receipt,
                )
        await apply_runtime_persistence_hardcut(conn)
        upgraded = json.loads(await conn.fetchval("SELECT event FROM chat_run_events"))
        await verify_runtime_persistence_hardcut(conn)
        assert (
            await conn.fetchval(
                "SELECT payload FROM chat_protocol_records WHERE user_id='other'"
            )
            == unrelated
        )
    upgraded_record = ChatRunEventRecord(
        1, "run", "thread", "owner", 1, "emitted_event", upgraded, now
    )
    # Actor recovery reprojects the same source. This must be an idempotent read.
    await projector.project(upgraded_record, user_id="owner", thread_id="thread")
    after = await control.protocol_records(user_id="owner", thread_id="thread")
    assert [(r.sequence, r.source_key, r.created_at) for r in after] == [
        (r.sequence, r.source_key, r.created_at) for r in before
    ]
    if legacy_sidecar:
        sidecar = next(r for r in after if r.record_kind == "sidecar")
        assert sidecar.payload["params"] == {
            k: v for k, v in upgraded.items() if k != "event"
        }
    item = next(r for r in after if r.record_kind == "item_completed").payload["item"]
    assert item["success"]
    assert item["outcome"] == upgraded["outcome"]
    ToolResultEvent.model_validate(upgraded)
    async with memory._connection() as conn:
        await apply_runtime_persistence_hardcut(conn)
    assert await control.protocol_records(user_id="owner", thread_id="thread") == after


def _proof():
    return ToolResultSnapshot.capture(
        interaction_id="proof-run",
        user_id="owner",
        session_id="proof-thread",
        run_id="proof-run",
        call_id="proof-call",
        tool_name="ledger_transactions_query",
        arguments={"start_date": "2026-09-01"},
        payload={
            "transactions": [{"description": "row" * 60, "amount": "12.00"}] * 800
        },
    )


@pytest.mark.asyncio
async def test_proof_persistence_allows_brief_shared_pool_contention(persistence_store):
    memory = persistence_store
    pool = memory._pool
    # Saturate the same pool used by transcript writes and background tasks.
    held = [await pool.acquire() for _ in range(5)]

    async def release():
        await asyncio.sleep(0.65)
        await asyncio.gather(*(pool.release(conn) for conn in held))

    task = asyncio.create_task(release())
    started = time.perf_counter()
    try:
        with ledger_owner_scope("owner"):
            result = await persist_tool_result_snapshot_with_retry(
                _proof(),
                save_snapshot=memory.save_tool_result_snapshot,
            )
        assert result.status == "available"
        assert result.attempts == 1
        assert time.perf_counter() - started < 3
    finally:
        await task


@pytest.mark.asyncio
async def test_proof_persistence_reuses_committed_identity_and_rejects_changed_result(
    persistence_store,
    monkeypatch,
):
    from vestry.attribution import tool_evidence

    memory = persistence_store
    proof = _proof()
    hashes = []
    original_hash = tool_evidence.canonical_tool_result_hash

    def measured_hash(**kwargs):
        hashes.append(kwargs["tool_name"])
        return original_hash(**kwargs)

    monkeypatch.setattr(tool_evidence, "canonical_tool_result_hash", measured_hash)
    with ledger_owner_scope("owner"):
        saved = await memory.save_tool_result_snapshot(proof)
        assert await memory.save_tool_result_snapshot(proof) == saved
        assert hashes == []
        changed = ToolResultSnapshot.capture(
            interaction_id=proof.interaction_id,
            user_id=proof.user_id,
            session_id=proof.session_id,
            run_id=proof.run_id,
            call_id=proof.call_id,
            tool_name=proof.tool_name,
            arguments=proof.canonical_arguments,
            payload={"transactions": []},
        )
        with pytest.raises(ValueError, match="different result snapshot"):
            await memory.save_tool_result_snapshot(changed)
        assert hashes == [proof.tool_name]
        loaded = await memory.get_tool_result_snapshots_for_proofs(
            session_id=proof.session_id,
            user_id=proof.user_id,
            proof_refs=(ToolResultProofRef.from_snapshot(proof),),
        )
        assert loaded == (proof,)
        assert hashes == [proof.tool_name]
    async with memory._connection() as conn:
        assert (
            await conn.fetchval("SELECT count(*) FROM rag_tool_result_snapshots") == 1
        )


@pytest.mark.asyncio
async def test_hardcut_invalid_data_rolls_back_repair_and_v3_receipt(persistence_store):
    async with persistence_store._connection() as conn:
        await conn.execute("""
            INSERT INTO chat_run_events (global_seq,event)
            VALUES (1, '{"event":"tool_result","status":"success",
                         "outcome":{"schema_version":3}}');
        """)
        import asyncpg

        with pytest.raises(asyncpg.RaiseError, match="pre-v2 tool outcome"):
            await apply_runtime_persistence_hardcut(conn)
        assert (
            await conn.fetchval(
                "SELECT to_regclass('vestry_runtime_persistence_migrations')"
            )
            is None
        )
        assert (
            await conn.fetchval(
                "SELECT event #>> '{outcome,schema_version}' FROM chat_run_events"
            )
            == "3"
        )


@pytest.mark.asyncio
async def test_proof_storage_round_trips_nul_and_literal_escape(persistence_store):
    memory = persistence_store
    proof = ToolResultSnapshot.capture(
        interaction_id="nul",
        user_id="owner",
        session_id="thread",
        run_id="nul",
        call_id="pdf",
        tool_name="analysis_exec",
        arguments={"cmd": "extract\x00pdf"},
        payload={"stdout": {"text": "PDF\x00text and literal \\u0000 中文"}},
    )
    with ledger_owner_scope("owner"):
        assert await memory.save_tool_result_snapshot(proof) == proof
        loaded = await memory.get_tool_result_snapshots_for_proofs(
            session_id="thread",
            user_id="owner",
            proof_refs=(ToolResultProofRef.from_snapshot(proof),),
        )
    assert loaded == (proof,)


@pytest.mark.asyncio
async def test_existing_proof_storage_migrates_without_rehash(persistence_store):
    memory = persistence_store
    proof = _proof()
    with ledger_owner_scope("owner"):
        await memory.save_tool_result_snapshot(proof)
        async with memory._connection() as conn:
            await conn.execute(
                "UPDATE rag_tool_result_snapshots SET payload=$1::jsonb",
                json.dumps(proof.model_dump(mode="json")),
            )
            sql = _tool_result_storage_migration_sql()
            await conn.execute(sql)
            assert (
                await conn.fetchval(
                    "SELECT COUNT(*) FROM chat_schema_migrations WHERE name=$1",
                    "20261015-tool-result-snapshot-json-text",
                )
                == 1
            )
            # The one-time receipt prevents future startup scans and rewrites.
            await conn.execute(sql)
            row = await conn.fetchrow("SELECT payload FROM rag_tool_result_snapshots")
    assert RuntimeStore._tool_result_snapshot_from_row(row) == proof
