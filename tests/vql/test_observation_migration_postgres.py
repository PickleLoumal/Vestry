"""One-time proof conversion preserves hashes, source refs and rendered answers."""

import hashlib
import json
import os
from uuid import uuid4

import asyncpg
import pytest

from tests.vql.test_domain_protocol import engine, materialize
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.attribution.tool_evidence import canonical_tool_result_hash
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.infrastructure.runtime_store.vql_observation_migration import (
    MIGRATION,
    migrate_vql_observations,
)
from vestry.vql.observation_storage import observation_records
from vestry.vql.source_storage import split_sources

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)


@pytest.fixture
async def database():
    conn = await asyncpg.connect(os.environ["VESTRY_TEST_RAG_POSTGRES_DSN"])
    schema = "vql_migration_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}"')
    await conn.execute(
        "CREATE TABLE rag_tool_result_snapshots "
        "(snapshot_id text PRIMARY KEY, payload jsonb NOT NULL)"
    )
    try:
        yield conn
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


@pytest.mark.parametrize("shared_sources", [False, True])
async def test_existing_proof_ids_hashes_and_answers_survive_migration(
    database, shared_sources
):
    bundle = await engine(n=3)[0].execute(
        {"queries": [{"name": "tx", "domain": "transaction"}]}
    )
    state, projected = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["tx"]["ref"],), evidence=state
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    legacy = {**proof.canonical_payload, "observations": observation_records(bundle)}
    # Independent hash recipe from the former JSON writer, without using the
    # new decoder or trusting the stored digest as the expected value.
    old_hash = hashlib.sha256(
        json.dumps(
            {"tool_name": "vql", "payload": legacy},
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
    ).hexdigest()
    assert proof.payload_hash == old_hash
    body, sources, refs = split_sources(legacy) if shared_sources else (legacy, {}, [])
    # More than one cursor prefetch batch, all retaining the original proof body.
    rows = []
    for i in range(130):
        captured = (
            proof
            if i == 0
            else ToolResultSnapshot.capture(
                interaction_id="vql-test",
                user_id="user",
                session_id="vql-session",
                run_id="vql-test",
                call_id=f"query-{i}",
                tool_name="vql",
                arguments={},
                payload=bundle,
            )
        )
        envelope = captured.storage_payload(canonical_payload=body)
        if refs:
            envelope["source_references"] = refs
        rows.append((captured.snapshot_id, json.dumps(envelope)))
    await database.executemany(
        "INSERT INTO rag_tool_result_snapshots VALUES ($1, $2::jsonb)",
        rows,
    )
    unrelated = {
        "tool_name": "vql_query",
        "canonical_payload": json.dumps({"protocol": "vql/1", "items": {}}),
    }
    await database.execute(
        "INSERT INTO rag_tool_result_snapshots VALUES ('receipt', $1::jsonb)",
        json.dumps(unrelated),
    )
    assert await migrate_vql_observations(database) == 130
    assert await migrate_vql_observations(database) == 0
    stored = await database.fetchval(
        "SELECT payload FROM rag_tool_result_snapshots WHERE snapshot_id = $1",
        proof.snapshot_id,
    )
    restored = RuntimeStore._tool_result_snapshot_from_row(
        {"payload": stored, "source_nodes": sources}
    )
    assert restored.snapshot_id == proof.snapshot_id
    assert restored.payload_hash == old_hash
    assert ToolResultProofRef.from_snapshot(
        restored
    ) == ToolResultProofRef.from_snapshot(proof)
    assert (
        canonical_tool_result_hash(tool_name="vql", payload=restored.canonical_payload)
        == old_hash
    )
    assert observation_records(restored.canonical_payload) == legacy["observations"]
    assert restored.canonical_payload["sources"] == legacy["sources"]
    assert (
        verify_answer_snapshot(
            answer, interaction_id="vql-test", source_snapshots=(restored,)
        ).status
        == "passed"
    )
    assert (
        json.loads(
            await database.fetchval(
                "SELECT payload FROM rag_tool_result_snapshots "
                "WHERE snapshot_id = 'receipt'"
            )
        )
        == unrelated
    )
    assert (
        await database.fetchval(
            "SELECT count(*) FROM chat_schema_migrations WHERE name = $1", MIGRATION
        )
        == 1
    )


async def test_invalid_record_rolls_back_the_entire_conversion(database):
    good = {
        "tool_name": "vql",
        "canonical_payload": json.dumps(
            {"protocol": "vql/1", "observations": [{"locator": "a"}]}
        )
    }
    bad = {"tool_name": "vql", "canonical_payload": json.dumps({"protocol": "vql/1", "observations": [42]})}
    await database.executemany(
        "INSERT INTO rag_tool_result_snapshots VALUES ($1, $2::jsonb)",
        [("a", json.dumps(good)), ("z", json.dumps(bad))],
    )
    with pytest.raises(TypeError):
        await migrate_vql_observations(database)
    stored = json.loads(
        await database.fetchval(
            "SELECT payload FROM rag_tool_result_snapshots WHERE snapshot_id = 'a'"
        )
    )
    assert stored == good
    assert not await database.fetchval("SELECT to_regclass('chat_schema_migrations')")
