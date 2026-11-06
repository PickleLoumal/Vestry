"""Turn preparation and publication confirmation use narrow SQL read models."""

import json
import os
from contextlib import asynccontextmanager
from unittest.mock import Mock

import asyncpg
import pytest

from vestry.infrastructure.runtime_store.store import RuntimeStore


@pytest.fixture
async def projection_store():
    dsn = os.environ.get("VESTRY_HISTORY_TEST_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    conn = await asyncpg.connect(dsn)
    await conn.execute("""
        CREATE TEMP TABLE rag_conversations (
            id text, session_id text, user_id text, created_at timestamptz,
            interaction_metadata jsonb, success boolean,
            document jsonb, attribution jsonb
        )
    """)
    store = RuntimeStore()

    @asynccontextmanager
    async def connection():
        yield conn

    store._connection = connection
    store._interaction_from_rag_conversation_row = Mock(
        side_effect=AssertionError("The read model must not decode an answer")
    )
    try:
        yield store, conn
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_runtime_state_projection_keeps_owner_order_and_limit(projection_store):
    store, conn = projection_store
    await conn.execute("""
        INSERT INTO rag_conversations VALUES
          ('old','session','owner',now()-interval '2 seconds',
           '{"tool_runtime_state":{"value":"old"}}',true,'{}','{}'),
          ('new','session','owner',now()-interval '1 second',
           '{"tool_runtime_state":{"value":"new"}}',true,'{}','{}'),
          ('foreign','session','someone-else',now(),
           '{"tool_runtime_state":{"value":"foreign"}}',true,'{}','{}')
    """)
    assert await store.retrieve_session_tool_runtime_states(
        "session", user_id="owner", limit=2
    ) == [{"value": "new"}, {"value": "old"}]
    assert await store.retrieve_session_tool_runtime_states(
        "session", user_id="owner", limit=1
    ) == [{"value": "new"}]
    store._interaction_from_rag_conversation_row.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "success,document,attribution,expected",
    [
        (True, "{}", "{}", True),
        (False, "{}", "{}", False),
        (True, None, "{}", False),
        (True, "{}", None, False),
    ],
)
async def test_publication_confirmation_requires_complete_owned_row(
    projection_store, success, document, attribution, expected
):
    store, conn = projection_store
    await conn.execute(
        """
        INSERT INTO rag_conversations
            (id,session_id,user_id,success,document,attribution)
        VALUES ('turn','session','owner',$1,$2::jsonb,$3::jsonb)
    """,
        success,
        document,
        attribution,
    )
    assert (
        await store.has_completed_interaction(
            session_id="session", interaction_id="turn", user_id="owner"
        )
        is expected
    )
    assert not await store.has_completed_interaction(
        session_id="session", interaction_id="turn", user_id="someone-else"
    )
    store._interaction_from_rag_conversation_row.assert_not_called()


@pytest.mark.asyncio
async def test_latest_artifact_is_independent_of_compacted_model_window(
    projection_store,
):
    store, conn = projection_store
    await conn.execute("""
        CREATE TEMP TABLE chat_protocol_records (
            user_id text, thread_id text, turn_id text, record_kind text,
            sequence bigint, payload jsonb
        )
    """)
    artifact = {
        "schema_version": 2,
        "artifact_id": "old-table",
        "kind": "table",
        "name": "table.json",
        "mime": "application/json",
        "sha256": "5021a18642f0f17c1bfce9b758550e34b4cc89b286b179e6dd71a5a4d6194c95",
        "byte_length": 24,
        "content": {"kind": "inline", "data": {"columns": [], "rows": []}},
        "source_ids": [],
        "evidence_ids": [],
        "derivation_ids": [],
    }
    for owner, run, sequence, identity in [
        ("owner", "old", 1, "old-table"),
        ("owner", "active", 3, "active-table"),
        ("foreign", "other", 4, "foreign-table"),
    ]:
        payload = {
            "markerKind": "emitted_event",
            "item": {
                "event": "run_completed",
                "output": {
                    "artifacts": [{**artifact, "artifact_id": identity}],
                },
            },
        }
        await conn.execute(
            """
            INSERT INTO chat_protocol_records VALUES
                ($1,'session',$2,'context_marker',$3,$4::jsonb)
        """,
            owner,
            run,
            sequence,
            json.dumps(payload),
        )
    await conn.execute("""
        INSERT INTO chat_protocol_records VALUES
            ('owner','session','checkpoint','context_marker',2,
             '{"markerKind":"context_checkpoint","item":{}}')
    """)
    result = await store.latest_chat_artifact(
        session_id="session",
        user_id="owner",
        mime="application/json",
        exclude_run_id="active",
    )
    assert result.artifact_id == "old-table"
    assert (
        await store.latest_chat_artifact(
            session_id="session", user_id="owner", mime="image/png"
        )
        is None
    )
    store._interaction_from_rag_conversation_row.assert_not_called()


@pytest.mark.asyncio
async def test_archived_artifact_loads_only_its_owned_published_proof_frontier(
    projection_store,
):
    from tests.vql.test_domain_protocol import engine, materialize
    from vestry.attribution.run import AttributionRun
    from vestry.infrastructure.runtime_store.attribution_records import (
        append_snapshot,
        snapshot_frontier,
    )

    store, conn = projection_store
    await conn.execute("""
        CREATE TEMP TABLE chat_protocol_records (
            user_id text, thread_id text, turn_id text, record_kind text,
            sequence bigint, payload jsonb
        );
        CREATE TEMP TABLE rag_attribution_records (
            user_id text, session_id text, run_id text, kind text,
            ordinal bigint, payload jsonb,
            PRIMARY KEY (user_id, session_id, run_id, kind, ordinal)
        )
    """)
    service, _ = engine(n=2)
    bundle = await service.execute(
        {"queries": [{"name": "rows", "domain": "transaction"}]}
    )
    original, _ = materialize(
        bundle, run=AttributionRun.open(run_id="old", session_id="session")
    )
    unrelated = original.model_copy(update={"run_id": "unrelated"})
    await append_snapshot(conn, original, user_id="owner")
    await append_snapshot(conn, unrelated, user_id="owner")

    async def insert(owner, turn, sequence, payload):
        await conn.execute(
            "INSERT INTO chat_protocol_records VALUES "
            "($1,'session',$2,'context_marker',$3,$4::jsonb)",
            owner,
            turn,
            sequence,
            json.dumps(payload),
        )

    await insert(
        "owner",
        "old",
        1,
        {
            "markerKind": "attribution_frontier",
            "item": {"snapshot": snapshot_frontier(original)},
        },
    )
    await insert(
        "owner",
        "old",
        2,
        {
            "markerKind": "emitted_event",
            "item": {
                "event": "run_completed",
                "output": {"artifacts": [{"artifact_id": "old-chart"}]},
            },
        },
    )
    await insert(
        "owner",
        "checkpoint",
        3,
        {
            "markerKind": "context_checkpoint",
            "item": {},
        },
    )
    await insert(
        "owner",
        "unrelated",
        4,
        {
            "markerKind": "attribution_frontier",
            "item": {"snapshot": snapshot_frontier(unrelated)},
        },
    )
    # A different actor's identically named artifact cannot select their run.
    await insert(
        "foreign",
        "foreign",
        5,
        {
            "markerKind": "emitted_event",
            "item": {
                "event": "run_completed",
                "output": {"artifacts": [{"artifact_id": "old-chart"}]},
            },
        },
    )
    restored = await store.load_chat_artifact_evidence(
        session_id="session",
        artifact_id="old-chart",
        user_id="owner",
    )
    assert restored == original
    current = AttributionRun.open(run_id="current", session_id="session")
    current.import_snapshot(restored, evidence_ids=(original.evidence[0].evidence_id,))
    assert current.freeze().evidence == (original.evidence[0],)
    assert current.freeze().sources
    assert current.freeze().evidence_spans
    assert (
        await store.load_chat_artifact_evidence(
            session_id="session",
            artifact_id="unknown-chart",
            user_id="owner",
        )
        is None
    )
    assert (
        await store.load_chat_artifact_evidence(
            session_id="another-session",
            artifact_id="old-chart",
            user_id="owner",
        )
        is None
    )
