"""Physical capture storage, portable exports and independent proof replay."""

import asyncio
import json
import os
from uuid import uuid4

import asyncpg
import pytest

from tests.vql.test_domain_protocol import engine, materialize
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.query_session import QuerySession, query_session_scope
from vestry.vql.contracts import Program
from vestry.vql.observation_storage import observation_records
from vestry.vql.source_storage import (
    SOURCE_STORAGE_SCHEMA,
    restore_sources,
    split_sources,
)


def proof(payload, call="query", owner="owner", session="session"):
    return ToolResultSnapshot.capture(
        interaction_id="run",
        user_id=owner,
        session_id=session,
        run_id="run",
        call_id=call,
        tool_name="vql",
        arguments={},
        payload=payload,
    )


@pytest.mark.asyncio
async def test_source_encoding_keeps_coordinates_and_arbitrary_json_lossless():
    service, _ = engine(n=3)
    bundle = await service.execute(
        {"queries": [{"name": "rows", "domain": "transaction"}]}
    )
    root = next(
        o for o in observation_records(bundle) if o["locator"] == "items.rows.result_id"
    )
    assert root["metadata"]["vql_result_locator"] == "items.rows"
    assert "vql_result" not in root["metadata"]
    bundle["sources"][0]["data"]["source_text"] = "literal\\u0000 and actual\x00"
    payload = {**bundle, "sources": [bundle["sources"][0], bundle["sources"][0]]}
    original = json.dumps(payload)
    body, sources, refs = split_sources(payload)
    assert len(sources) == 1 and len(refs) == 2
    assert json.dumps(payload) == original
    assert body["sources"] == [None, None]
    restored = restore_sources(json.loads(json.dumps(body)), refs, sources)
    assert json.dumps(restored) == original
    assert restored["sources"][0] is restored["sources"][1]
    source = proof(payload)
    encoded = source.storage_payload(canonical_payload=body)
    encoded["source_references"] = refs
    result = RuntimeStore._tool_result_snapshot_from_row(
        {
            "payload": json.dumps(encoded),
            "source_nodes": sources,
        }
    )
    assert result == source
    # Portable archival export is self-contained and still verifies on load.
    assert (
        RuntimeStore._tool_result_snapshot_from_row(
            {
                "payload": json.dumps(source.storage_payload()),
            }
        )
        == source
    )


@pytest.mark.asyncio
async def test_reuse_and_read_share_one_node():
    service, calls = engine()
    with query_session_scope(QuerySession(), "owner"):
        original = await service.execute(
            {"queries": [{"name": "rows", "domain": "transaction"}]}
        )
        combined = await service.execute_prepared(
            service.prepare(
                Program.model_validate(
                    {
                        "reuse": [
                            {
                                "name": "previous",
                                "result_id": original["items"]["rows"]["result_id"],
                            }
                        ],
                        "queries": [{"name": "again", "domain": "transaction"}],
                    }
                ),
                reused={"previous": (original, "rows")},
            )
        )
    assert len(calls) == len(combined["sources"]) == 1
    assert combined["read_sources"] == [0]
    assert combined["items"]["previous"]["rows"] == combined["items"]["again"]["rows"]
    captured, model = materialize(combined)
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["previous"]["ref"], model["items"]["again"]["ref"]),
        evidence=captured,
    )
    assert len(answer.document.blocks) == 2
    table_sources = [
        [
            inline.evidence_id
            for row in block.rows
            for cell in row
            for inline in cell.inlines
            if inline.type == "evidence_value"
        ]
        for block in answer.document.blocks
    ]
    assert table_sources[0] == table_sources[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("computed", [False, True])
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN"), reason="isolated PostgreSQL required"
)
async def test_2000_rows_ten_calls_store_one_capture_and_replay_after_restart(computed):
    dsn = os.environ["VESTRY_TEST_RAG_POSTGRES_DSN"]
    schema = "vql_source_" + uuid4().hex
    connection = await asyncpg.connect(dsn)
    await connection.execute(f'CREATE SCHEMA "{schema}"')
    await connection.execute(f'SET search_path TO "{schema}"')
    await connection.execute(SOURCE_STORAGE_SCHEMA)
    await connection.execute("""
        CREATE TABLE rag_tool_result_snapshots (
            snapshot_id text PRIMARY KEY, interaction_id text, user_id text,
            session_id text, run_id text, call_id text, tool_name text,
            ledger_id text, arguments_hash text, payload_hash text,
            canonicalization_version text, extractor_version text,
            payload jsonb, captured_at timestamptz,
            UNIQUE(user_id, run_id, call_id));
    """)

    async def open_store():
        store = RuntimeStore(dsn=dsn)
        store._pool = await asyncpg.create_pool(
            dsn, min_size=1, max_size=2, server_settings={"search_path": schema}
        )
        store._table_ensured = True
        store._runtime_persistence_hardcut_ensured = True
        return store

    store = await open_store()
    try:
        service, calls = engine(n=2000)
        program = {"queries": [{"name": "rows", "domain": "transaction"}]}
        if computed:
            program["windows"] = [
                {
                    "name": "rows",
                    "source": "source",
                    "order_by": [{"field": "amount"}],
                    "functions": [{"name": "running", "op": "sum", "field": "amount"}],
                }
            ]
            program["queries"][0]["name"] = "source"
        proofs = []
        with query_session_scope(QuerySession(), "owner"):
            for i in range(10):
                bundle = await service.execute(program)
                captured = proof(bundle, str(i))
                await store.save_tool_result_snapshot(captured)
                proofs.append(captured)
        assert len(calls) == 1
        assert await connection.fetchval(
            "SELECT count(*) FROM rag_tool_result_sources"
        ) == (2 if computed else 1)
        assert (
            await connection.fetchval("SELECT count(*) FROM rag_tool_result_snapshots")
            == 10
        )
        stored = await connection.fetch("SELECT payload FROM rag_tool_result_snapshots")
        assert all(
            "derived" not in json.loads(json.loads(row["payload"])["canonical_payload"])
            for row in stored
        )
        assert all(
            json.loads(json.loads(row["payload"])["canonical_payload"])["sources"]
            == [None] * (2 if computed else 1)
            for row in stored
        )
        source_bytes = await connection.fetchval(
            "SELECT sum(octet_length(payload)) FROM rag_tool_result_sources"
        )
        logical_bytes = sum(
            len(
                json.dumps(
                    source,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode()
            )
            for p in proofs
            for source in p.canonical_payload["sources"]
        )
        assert source_bytes * 10 == logical_bytes
        print(
            {
                "physical_source_bytes": source_bytes,
                "logical_source_bytes": logical_bytes,
                "source_copies": 1,
                "computed": computed,
                "calls": 10,
            }
        )
        await store.close()
        store = await open_store()
        refs = tuple(ToolResultProofRef.from_snapshot(p) for p in proofs)
        loaded = await store.get_tool_result_snapshots_for_proofs(
            session_id="session", user_id="owner", proof_refs=refs
        )
        assert loaded == tuple(proofs)
        concurrent = [proof(bundle, f"parallel-{i}") for i in range(2)]
        await asyncio.gather(*(store.save_tool_result_snapshot(p) for p in concurrent))
        assert await connection.fetchval(
            "SELECT count(*) FROM rag_tool_result_sources"
        ) == (2 if computed else 1)
        changed = await service.execute(program)
        with pytest.raises(ValueError, match="different result snapshot"):
            await store.save_tool_result_snapshot(proof(changed, "0"))
        assert await connection.fetchval(
            "SELECT count(*) FROM rag_tool_result_sources"
        ) == (2 if computed else 1)
        assert (
            await store.get_tool_result_snapshots_for_proofs(
                session_id="session", user_id="different", proof_refs=refs
            )
            == ()
        )
        assert (
            await store.get_tool_result_snapshots_for_proofs(
                session_id="different", user_id="owner", proof_refs=refs
            )
            == ()
        )
        snapshot, model = materialize(loaded[0].canonical_payload)
        answer = AnswerAttributor.compile_results(
            references=(model["items"]["rows"]["ref"],), evidence=snapshot
        )
        # The materialize fixture owns the original vql-test/query identities.
        replay = ToolResultSnapshot.capture(
            interaction_id="vql-test",
            user_id="owner",
            session_id="vql-session",
            run_id="vql-test",
            call_id="query",
            tool_name="vql",
            arguments={},
            payload=loaded[0].canonical_payload,
        )
        checked = verify_answer_snapshot(
            answer, interaction_id="vql-test", source_snapshots=(replay,)
        )
        assert checked.status == "passed"
        assert len(answer.document.blocks[0].rows) == 2000
    finally:
        await store.close()
        await connection.execute("SET search_path TO public")
        await connection.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await connection.close()


async def test_scalar_reuse_imports_only_its_calculation_dependency_closure():
    service, calls = engine(n=1000)
    original = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "windows": [
                {
                    "name": "unrelated",
                    "source": "t",
                    "order_by": [{"field": "amount"}],
                    "functions": [{"name": "running", "op": "sum", "field": "amount"}],
                }
            ],
            "metrics": [{"name": "selected", "expression": "sum(t.amount)*2"}],
            "outputs": ["selected", "unrelated"],
        }
    )
    assert any(s["parameters"].get("name") == "unrelated" for s in original["sources"])
    result = await service.execute_prepared(
        service.prepare(
            Program.model_validate(
                {"reuse": [{"name": "selected", "result_id": "saved"}]}
            ),
            reused={"selected": (original, "selected")},
        )
    )
    assert len(calls) == 1
    assert not any(
        s["parameters"].get("name") == "unrelated" for s in result["sources"]
    )
    assert "derived" not in result and "derived_scopes" not in result
    from tests.vql.test_set_analysis_postgres import assert_proof

    assert_proof(result, "selected")
