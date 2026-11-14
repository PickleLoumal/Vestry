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
