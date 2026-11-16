"""The whole legacy cutover must resolve ownership and commit atomically."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.runtime_store import chat_hardcut_migration as migration
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.chat_turn_control import (
    ChatTurnControlError,
    PostgresChatTurnControl,
)


@pytest_asyncio.fixture
async def legacy():
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    conn = await asyncpg.connect(dsn)
    schema = "legacy_owner_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}", public')
    await RuntimeStore()._create_table_if_needed(conn)
    await conn.execute("ALTER TABLE rag_session_meta ADD COLUMN active_branch_id TEXT")
    await conn.execute(
        "INSERT INTO rag_session_meta(session_id,user_id,title) "
        "VALUES('thread','owner','fixture')"
    )
    await conn.execute(
        "INSERT INTO chat_turns(user_id,session_id,turn_id,ordinal,kind,status,"
        "completed_at) "
        "VALUES('owner','thread','turn',0,'regular','completed',now())"
    )
    answer = AnswerAttributor.compile(
        raw_markdown="Synthetic old answer",
        evidence=AttributionRun.open(run_id="turn", session_id="thread").freeze(),
    )
    identity = {
        "response_id": None,
        "item_id": "answer",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }
    events = [
        {"event": "run_started", "input": "synthetic request"},
        {
            "event": "answer_document",
            "document": answer.document.model_dump(mode="json"),
            "attribution": answer.attribution.model_dump(mode="json"),
            "final_response_identity": identity,
        },
        {"event": "run_completed", "output": {}, "final_response_identity": identity},
    ]
    for sequence, event in enumerate(events):
        await conn.execute(
            "INSERT INTO chat_run_events(run_id,session_id,user_id,seq,item_kind,"
            "event) "
            "VALUES('turn','thread',NULL,$1,'emitted_event',$2::jsonb)",
            sequence,
            json.dumps(dict(event, run_id="turn", sequence=sequence)),
        )
    acquisitions = []

    @asynccontextmanager
    async def connection():
        # Unlike a singleton fake, a second acquisition cannot see uncommitted
        # writes. This detects helpers accidentally escaping the cutover txn.
        acquired = await asyncpg.connect(dsn)
        acquisitions.append(acquired)
        try:
            await acquired.execute(f'SET search_path TO "{schema}", public')
            yield acquired
        finally:
            await acquired.close()

    try:
        yield conn, SimpleNamespace(_connection=connection), acquisitions
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("owner", [None, "owner"])
@pytest.mark.parametrize("materialized", [False, True])
async def test_full_cutover_resolves_legacy_owner_without_rewriting_source(
    legacy, owner, materialized
):
    conn, memory, acquisitions = legacy
    await conn.execute("UPDATE chat_run_events SET user_id=$1", owner)
    if not materialized:
        await conn.execute("DELETE FROM chat_turns")
    before = await conn.fetch("SELECT * FROM chat_run_events ORDER BY global_seq")
    assert await migration.migrate_legacy_chat_hardcut(memory)
    assert len(acquisitions) == 1
    assert (
        await conn.fetch("SELECT * FROM chat_run_events ORDER BY global_seq") == before
    )
    assert await conn.fetchval("SELECT count(*) FROM chat_protocol_records") == 6
    assert not await migration._legacy_schema_present(conn)
    assert not await migration.migrate_legacy_chat_hardcut(memory)
    assert await conn.fetchval("SELECT count(*) FROM chat_protocol_records") == 6


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", ["event", "session", "turn"])
async def test_conflicting_persisted_owners_roll_back_entire_cutover(legacy, conflict):
    conn, memory, _ = legacy
    if conflict == "event":
        await conn.execute("UPDATE chat_run_events SET user_id='foreign' WHERE seq=1")
    elif conflict == "session":
        await conn.execute("UPDATE rag_session_meta SET user_id='foreign'")
    else:
        await conn.execute(
            "INSERT INTO chat_turns SELECT 'foreign', session_id, turn_id, ordinal, "
            "kind, status, client_user_message_id, error, interrupt_requested_at, "
            "started_at, completed_at, created_at, updated_at FROM chat_turns"
        )
    before = await conn.fetch("SELECT * FROM chat_run_events ORDER BY global_seq")
    with pytest.raises(ChatTurnControlError, match="one conversation owner"):
        await migration.migrate_legacy_chat_hardcut(memory)
    assert await conn.fetchval("SELECT count(*) FROM chat_protocol_records") == 0
    assert (
        await conn.fetch("SELECT * FROM chat_run_events ORDER BY global_seq") == before
    )
    assert await migration._legacy_schema_present(conn)


@pytest.mark.asyncio
async def test_failure_after_projection_and_schema_drop_is_atomic_and_retryable(
    legacy, monkeypatch
):
    conn, memory, _ = legacy
    original = migration._validate_and_drop_legacy_schema
    first = await conn.fetchrow(
        "SELECT * FROM chat_run_events ORDER BY global_seq LIMIT 1"
    )
    event_store = ChatRunEventStore(memory=memory)
    await ChatProtocolProjector(
        PostgresChatTurnControl(memory=memory, event_store=event_store)
    ).project(event_store.record_from_row(first), user_id="owner", thread_id="thread")
    previous = await conn.fetch("SELECT * FROM chat_protocol_records")
    assert len(previous) == 1

    async def fail(memory):
        await original(memory)
        raise RuntimeError("synthetic failure after schema drop")

    monkeypatch.setattr(migration, "_validate_and_drop_legacy_schema", fail)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        await migration.migrate_legacy_chat_hardcut(memory)
    assert await conn.fetch("SELECT * FROM chat_protocol_records") == previous
    assert await migration._legacy_schema_present(conn)
    monkeypatch.setattr(migration, "_validate_and_drop_legacy_schema", original)
    assert await migration.migrate_legacy_chat_hardcut(memory)
    assert await conn.fetchval("SELECT count(*) FROM chat_protocol_records") == 6


@pytest.mark.asyncio
async def test_concurrent_cutovers_share_one_committed_result(legacy):
    conn, memory, _ = legacy
    results = await asyncio.wait_for(
        asyncio.gather(
            migration.migrate_legacy_chat_hardcut(memory),
            migration.migrate_legacy_chat_hardcut(memory),
        ),
        timeout=30,
    )
    assert sorted(results) == [False, True]
    assert await conn.fetchval("SELECT count(*) FROM chat_protocol_records") == 6


@pytest.mark.asyncio
async def test_partial_turn_materialization_preserves_committed_state_and_admits_active(
    legacy,
):
    conn, memory, _ = legacy
    existing = await conn.fetchrow("SELECT * FROM chat_turns WHERE turn_id='turn'")
    await conn.execute(
        """INSERT INTO chat_session_turn_state (user_id,session_id)
               VALUES ('owner','thread');
           INSERT INTO chat_run_events
               (run_id,session_id,user_id,seq,item_kind,event) VALUES
           ('active','thread','owner',0,'emitted_event',
            '{"event":"run_started","run_id":"active", "sequence":0,
              "input":"unfinished request"}'::jsonb)"""
    )
    await migration._materialize_legacy_turns(memory)
    assert (
        await conn.fetchrow("SELECT * FROM chat_turns WHERE turn_id='turn'") == existing
    )
    assert (
        await conn.fetchval("SELECT active_turn_id FROM chat_session_turn_state")
        == "active"
    )
    assert (
        await conn.fetchval("SELECT ordinal FROM chat_turns WHERE turn_id='active'")
        == 1
    )


async def _runtime_for_schema(conn):
    schema = await conn.fetchval("SELECT current_schema()")
    memory = RuntimeStore(dsn=os.environ["VESTRY_TEST_RAG_POSTGRES_DSN"])
    memory._schema_bootstrap_enabled = True
    memory._pool = await asyncpg.create_pool(
        memory._dsn,
        min_size=1,
        max_size=1,
        server_settings={"search_path": schema + ",public"},
    )
    return memory


@pytest.mark.asyncio
async def test_committed_schema_receipt_survives_process_restart(legacy, monkeypatch):
    from vestry.infrastructure.runtime_store import store as store_module

    conn, _, _ = legacy
    first = await _runtime_for_schema(conn)
    try:
        await first.initialize()
    finally:
        await first.close()

    async def unexpected_bootstrap(_conn):
        raise AssertionError("Completed schema must not repeat DDL or data scans")

    restarted = await _runtime_for_schema(conn)
    monkeypatch.setattr(restarted, "_create_table_if_needed", unexpected_bootstrap)
    monkeypatch.setattr(restarted, "_migrate_runtime_data", unexpected_bootstrap)
    try:
        await restarted.initialize()
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM vestry_runtime_persistence_migrations "
                "WHERE name=$1",
                store_module.RUNTIME_SCHEMA_REVISION,
            )
            == 1
        )
    finally:
        await restarted.close()

    next_revision = store_module.RUNTIME_SCHEMA_REVISION + "-next"
    monkeypatch.setattr(store_module, "RUNTIME_SCHEMA_REVISION", next_revision)
    upgraded = await _runtime_for_schema(conn)
    migrate = upgraded._migrate_runtime_data
    monkeypatch.setattr(upgraded, "_migrate_runtime_data", unexpected_bootstrap)
    try:
        with pytest.raises(AssertionError, match="Completed schema"):
            await upgraded.initialize()
        assert not upgraded._table_ensured
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM vestry_runtime_persistence_migrations "
                "WHERE name=$1",
                next_revision,
            )
            == 0
        )
        monkeypatch.setattr(upgraded, "_migrate_runtime_data", migrate)
        await upgraded.initialize()
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM vestry_runtime_persistence_migrations "
                "WHERE name=$1",
                next_revision,
            )
            == 1
        )
    finally:
        await upgraded.close()


async def _legacy_fork(conn):
    await conn.execute("ALTER TABLE chat_thread_forks ADD COLUMN session_id TEXT")
    await conn.execute("ALTER TABLE chat_thread_forks ADD COLUMN metadata JSONB")
    await conn.execute(
        """CREATE TABLE chat_thread_turn_refs (
               user_id TEXT, thread_id TEXT, source_thread_id TEXT,
               turn_id TEXT, ordinal BIGINT);
           INSERT INTO chat_thread_forks
               (user_id,thread_id,forked_from_id,session_id,metadata,created_at)
               VALUES ('owner','child','thread','thread','{"fixture":"legacy"}',
                       now() + interval '1 second');
           INSERT INTO rag_session_meta (session_id,user_id,title)
               VALUES ('child','owner','child');
           INSERT INTO chat_thread_turn_refs VALUES ('owner','child','thread','turn',0)
        """
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_stage", ["chat", "runtime_data"])
async def test_runtime_initialize_keeps_existing_protocol_and_archive_on_failure(
    legacy, monkeypatch, failure_stage
):
    conn, memory, _ = legacy
    event_store = ChatRunEventStore(memory=memory)
    row = await conn.fetchrow(
        "SELECT * FROM chat_run_events ORDER BY global_seq LIMIT 1"
    )
    await ChatProtocolProjector(
        PostgresChatTurnControl(memory=memory, event_store=event_store)
    ).project(event_store.record_from_row(row), user_id="owner", thread_id="thread")
    previous = await conn.fetch("SELECT * FROM chat_protocol_records")
    await _legacy_fork(conn)
    runtime = await _runtime_for_schema(conn)
    original = migration._validate_and_drop_legacy_schema
    original_runtime_data = runtime._migrate_runtime_data

    async def fail_after_drop(memory):
        await original(memory)
        raise RuntimeError("synthetic failure after legacy schema drop")

    async def fail_after_runtime_data(connection):
        await original_runtime_data(connection)
        raise RuntimeError("synthetic failure after runtime data migrations")

    if failure_stage == "chat":
        monkeypatch.setattr(
            migration, "_validate_and_drop_legacy_schema", fail_after_drop
        )
    else:
        monkeypatch.setattr(runtime, "_migrate_runtime_data", fail_after_runtime_data)
    try:
        with pytest.raises(RuntimeError, match="synthetic failure"):
            await runtime.initialize()
        assert not runtime._table_ensured
        assert not runtime._runtime_persistence_hardcut_ensured
        assert await conn.fetch("SELECT * FROM chat_protocol_records") == previous
        assert await migration._legacy_schema_present(conn)
        assert not await conn.fetchval("SELECT to_regclass('chat_hardcut_archive')")
        assert not await conn.fetchval(
            "SELECT EXISTS(SELECT 1 FROM chat_thread_metadata WHERE thread_id='child')"
        )
        monkeypatch.setattr(migration, "_validate_and_drop_legacy_schema", original)
        monkeypatch.setattr(runtime, "_migrate_runtime_data", original_runtime_data)
        await runtime.initialize()
        assert runtime._table_ensured
        assert not await migration._legacy_schema_present(conn)
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM chat_protocol_records WHERE thread_id='child'"
            )
            == 6
        )
        assert (
            await conn.fetchval(
                "SELECT metadata->>'fixture' FROM chat_thread_metadata "
                "WHERE thread_id='child'"
            )
            == "legacy"
        )
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_two_runtime_initializers_commit_one_legacy_cutover(legacy):
    conn, _, _ = legacy
    await _legacy_fork(conn)
    first, second = await _runtime_for_schema(conn), await _runtime_for_schema(conn)
    try:
        await asyncio.wait_for(
            asyncio.gather(first.initialize(), second.initialize()), 60
        )
        assert first._table_ensured and second._table_ensured
        assert await conn.fetchval("SELECT count(*) FROM chat_protocol_records") == 12
        assert not await migration._legacy_schema_present(conn)
    finally:
        await first.close()
        await second.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("previous_replay_receipt", [False, True])
async def test_phase_tombstone_does_not_block_valid_unmaterialized_history(
    legacy, previous_replay_receipt
):
    conn, _, _ = legacy
    await conn.execute("DELETE FROM chat_turns")
    await conn.execute(
        """INSERT INTO chat_run_events
               (run_id,session_id,user_id,seq,item_kind,event) VALUES
           ('old-bad','thread','owner',0,'emitted_event',
            '{"event":"run_started","run_id":"old-bad", "sequence":0,
              "input":"old request"}'::jsonb),
           ('old-bad','thread','owner',1,'emitted_event',
            '{"event":"run_completed","run_id":"old-bad", "sequence":1,
              "output":{"legacy":true}}'::jsonb)"""
    )
    if previous_replay_receipt:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS chat_schema_migrations "
            "(name TEXT PRIMARY KEY); "
            "INSERT INTO chat_schema_migrations VALUES "
            "('20260810-canonical-replay-terminal-order-v1')"
        )
    runtime = await _runtime_for_schema(conn)
    try:
        await runtime.initialize()
        rows = await conn.fetch(
            "SELECT turn_id,status FROM chat_turns ORDER BY ordinal"
        )
        assert [(row["turn_id"], row["status"]) for row in rows] == [
            ("turn", "completed"),
            ("old-bad", "failed"),
        ]
        starts = await conn.fetch(
            "SELECT turn_id FROM chat_protocol_records "
            "WHERE record_kind='turn_started' ORDER BY sequence"
        )
        assert [row["turn_id"] for row in starts] == ["turn", "old-bad"]
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM chat_hardcut_archive "
                "WHERE relation_name='chat_run_events'"
            )
            == 2
        )
        assert not await migration._legacy_schema_present(conn)
        assert not await migration.migrate_legacy_chat_hardcut(runtime)
    finally:
        await runtime.close()
