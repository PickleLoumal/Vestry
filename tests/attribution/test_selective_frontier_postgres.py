"""Selective reads must equal full-snapshot replay, including native proof closure."""

import json
import os
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from tests.vql.test_domain_protocol import engine, materialize
from vestry.attribution.references import ReplayEvidenceRequest, ReplayEvidenceSelection
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.runtime_store.attribution_records import (
    RECORD_KINDS,
    _replay_closure_query,
    _replay_records_query,
    append_snapshot,
    create_attribution_records,
    ensure_record_indexes,
    load_snapshots,
    snapshot_frontier,
)
from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore


@pytest_asyncio.fixture
async def connection():
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for record storage acceptance")
    conn = await asyncpg.connect(dsn)
    schema = "selective_frontier_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}"')
    try:
        yield conn
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


async def snapshot(n=12):
    service, _ = engine(n=n)
    payload = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "total",
                    "source": "tx",
                    "group_by": ["currency"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                }
            ],
        }
    )
    return materialize(payload)[0]


def selection(run_id, *, references=(), aliases=(), ids=(), query=""):
    store = CanonicalChatTranscriptStore()
    store._replay_requests[run_id, query] = ReplayEvidenceRequest(
        frozenset(references),
        frozenset(aliases),
        frozenset(ids),
        query,
    )
    seeds = {}

    def select(view):
        seeds[view.run_id] = store.evidence_ids_for_replay(view, current_query=query)
        return seeds[view.run_id]

    return ReplayEvidenceSelection(
        {run_id: store._evidence_request(run_id, query)}, select
    ), seeds


def replay(snapshot, seeds):
    target = AttributionRun.open(run_id="next", session_id=snapshot.session_id)
    target.import_snapshot(snapshot, evidence_ids=seeds)
    return target.freeze()


@pytest.mark.asyncio
async def test_selective_replay_matches_full_for_refs_formula_aliases_and_density(
    connection,
):
    conn = connection
    await create_attribution_records(conn)
    original = await snapshot()
    await append_snapshot(conn, original, user_id="owner")
    await conn.execute("ANALYZE rag_attribution_records")
    await conn.execute("ANALYZE rag_attribution_record_index")
    persisted = (
        await load_snapshots(conn, (snapshot_frontier(original),), user_id="owner")
    )[0]
    leaf = next(item for item in original.evidence if item.locator.endswith(".amount"))
    root = next(item for item in original.evidence if item.metadata.get("vql_result"))
    native = "vql://results/" + root.metadata["vql_result"]["presentation_id"]
    formula = original.formulas[0]
    handle = next(h for h in original.handles if h.evidence_id == leaf.evidence_id)
    cases = [
        {"ids": [leaf.evidence_id]},
        {"ids": [item.evidence_id for item in original.evidence]},
        {"ids": [item.evidence_id for item in original.evidence[::2]]},
        {
            "ids": [
                item.evidence_id
                for item in original.evidence
                if not item.metadata.get("vql_result")
            ]
        },
        {"references": [native]},
        {"references": [native + "#/rows/0/total"]},
        {"references": [native + "#/row_count"]},
        {"references": [handle.model_reference]},
        {"aliases": [handle.alias]},
        {"ids": [formula.output_evidence_id]},
        {"query": leaf.evidence_id},
        {"ids": [leaf.evidence_id], "query": leaf.evidence_id},
        {
            "ids": [item.evidence_id for item in original.evidence],
            "query": " ".join(item.evidence_id for item in original.evidence),
        },
        {"query": "[cite:" + native + "#/rows/0/currency]"},
        {},
    ]
    for mode in ("force_custom_plan", "force_generic_plan"):
        await conn.execute(f"SET plan_cache_mode={mode}")
        for case in cases:
            selector, seeds = selection(original.run_id, **case)
            expected_seeds = selector(persisted)
            expected = replay(persisted, expected_seeds)
            loaded = (
                await load_snapshots(
                    conn,
                    (snapshot_frontier(original),),
                    user_id="owner",
                    select_evidence=selector,
                )
            )[0]
            assert seeds[original.run_id] == expected_seeds, (mode, case)
            actual = replay(loaded, seeds[original.run_id])
            assert tuple(e.evidence_id for e in actual.evidence) == tuple(
                e.evidence_id for e in expected.evidence
            )
            assert actual == expected, (mode, case)
        # Same logical run may be supplied twice; both positions preserve order.
        selector, seeds = selection(original.run_id, ids=[leaf.evidence_id])
        loaded = await load_snapshots(
            conn,
            (snapshot_frontier(original),) * 2,
            user_id="owner",
            select_evidence=selector,
        )
        assert loaded[0] == loaded[1]
        assert loaded[0].evidence[0] is loaded[1].evidence[0]
    # No cross-tenant lookup can return another owner's payload.
    selector, _ = selection(original.run_id, ids=[leaf.evidence_id])
    loaded = (
        await load_snapshots(
            conn,
            (snapshot_frontier(original),),
            user_id="other-owner",
            select_evidence=selector,
        )
    )[0]
    assert not loaded.evidence
    source = next(
        span.source_id
        for span in original.evidence_spans
        if span.span_id in leaf.source_span_ids
    )
    await conn.execute(
        "DELETE FROM rag_attribution_records WHERE kind='sources' "
        "AND payload->>'source_id'=$1",
        source,
    )
    with pytest.raises(ValueError, match="missing records"):
        await load_snapshots(
            conn,
            (snapshot_frontier(original),),
            user_id="owner",
            select_evidence=selector,
        )


@pytest.mark.asyncio
async def test_old_storage_backfill_and_incremental_append_respect_frontier(connection):
    conn = connection
    original = await snapshot()
    builder = AttributionRun.open(run_id="indexed", session_id=original.session_id)
    leaf = next(item for item in original.evidence if item.locator.endswith(".amount"))
    builder.import_snapshot(original, evidence_ids=(leaf.evidence_id,))
    before = builder.freeze()
    builder.import_snapshot(
        original, evidence_ids=tuple(e.evidence_id for e in original.evidence)
    )
    original = builder.freeze()
    await conn.execute("""CREATE TABLE rag_attribution_records (
        user_id text NOT NULL,session_id text NOT NULL,run_id text NOT NULL,
        kind text NOT NULL,ordinal bigint NOT NULL,payload jsonb NOT NULL,
        PRIMARY KEY(user_id,session_id,run_id,kind,ordinal))""")
    await conn.copy_records_to_table(
        "rag_attribution_records",
        records=[
            ("owner", before.session_id, before.run_id, kind, i, r.model_dump_json())
            for kind in RECORD_KINDS
            for i, r in enumerate(getattr(before, kind))
        ],
    )
    async with conn.transaction():
        await create_attribution_records(conn)
    await append_snapshot(conn, original, user_id="owner")
    output = original.formulas[0].output_evidence_id
    for origin in (before, original):
        selector, seeds = selection(origin.run_id, ids=[output])
        persisted = (
            await load_snapshots(conn, (snapshot_frontier(origin),), user_id="owner")
        )[0]
        expected = replay(persisted, selector(persisted))
        restored = (
            await load_snapshots(
                conn,
                (snapshot_frontier(origin),),
                user_id="owner",
                select_evidence=selector,
            )
        )[0]
        assert replay(restored, seeds[origin.run_id]) == expected

    # A second schema initialization must not read/decode historical payloads.
    class SchemaRead:
        def transaction(self):
            return conn.transaction()

        async def execute(self, query, *args):
            return await conn.execute(query, *args)

        async def fetchval(self, query, *args):
            return await conn.fetchval(query, *args)

        async def fetch(self, *_args):
            pytest.fail("Already migrated storage must not scan historical records")

    await create_attribution_records(SchemaRead())


@pytest.mark.asyncio
async def test_sparse_closure_uses_key_index_amid_unrelated_history(connection):
    conn = connection
    await create_attribution_records(conn)
    original = await snapshot(n=2000)
    await append_snapshot(conn, original, user_id="owner")
    await conn.execute("""INSERT INTO rag_attribution_records
        SELECT 'unrelated','session','run-'||r,'evidence',i,'{}'::jsonb
        FROM generate_series(1,200) r CROSS JOIN generate_series(1,1000) i""")
    await conn.execute("""INSERT INTO rag_attribution_record_index
        SELECT user_id,session_id,run_id,kind,ordinal,
               'evidence:'||ordinal,ARRAY[]::text[]
        FROM rag_attribution_records WHERE user_id='unrelated'""")
    await conn.execute("ANALYZE rag_attribution_records")
    await conn.execute("ANALYZE rag_attribution_record_index")
    leaf = next(item for item in original.evidence if item.locator.endswith(".amount"))
    query, args = _replay_closure_query(
        [snapshot_frontier(original)], [{leaf.evidence_id}], user_id="owner"
    )
    for mode in ("force_custom_plan", "force_generic_plan"):
        await conn.execute(f"SET plan_cache_mode={mode}")
        statement = await conn.prepare("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + query)
        plan = json.loads(await statement.fetchval(*args))[0]["Plan"]

        def nodes(node):
            yield node
            for child in node.get("Plans", ()):
                yield from nodes(child)

        scans = [
            n
            for n in nodes(plan)
            if n.get("Relation Name") == "rag_attribution_record_index"
        ]
        assert scans
        assert all(
            n["Node Type"] in ("Index Scan", "Index Only Scan", "Bitmap Heap Scan")
            for n in scans
        )
        assert sum(n["Actual Rows"] * n["Actual Loops"] for n in scans) < 20, (
            json.dumps(plan)
        )
        assert plan["Temp Read Blocks"] == plan["Temp Written Blocks"] == 0

        root = next(
            item for item in original.evidence if item.metadata.get("vql_result")
        )
        native_query, native_args = _replay_records_query(
            [snapshot_frontier(original)],
            user_id="owner",
            lookups=[
                {
                    "evidence": {
                        "results": {root.metadata["vql_result"]["presentation_id"]}
                    }
                }
            ],
        )
        statement = await conn.prepare(
            "EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + native_query
        )
        native_plan = json.loads(await statement.fetchval(*native_args))[0]["Plan"]
        native_scans = [
            n
            for n in nodes(native_plan)
            if n.get("Relation Name") == "rag_attribution_records"
        ]
        assert any(
            n.get("Index Name") == "rag_attribution_records_pkey" for n in native_scans
        ), json.dumps(native_plan)
        assert (
            sum(
                (n["Actual Rows"] + n.get("Rows Removed by Filter", 0))
                * n["Actual Loops"]
                for n in native_scans
            )
            == 1
        ), json.dumps(native_plan)


@pytest.mark.asyncio
async def test_index_backfill_preserves_ordinals_and_validation_boundary(connection):
    conn = connection
    original = await snapshot()
    await conn.execute("""CREATE TABLE rag_attribution_records (
        user_id text NOT NULL,session_id text NOT NULL,run_id text NOT NULL,
        kind text NOT NULL,ordinal bigint NOT NULL,payload jsonb NOT NULL,
        PRIMARY KEY(user_id,session_id,run_id,kind,ordinal))""")
    await conn.copy_records_to_table(
        "rag_attribution_records",
        records=[
            (
                "owner",
                original.session_id,
                original.run_id,
                kind,
                i,
                r.model_dump_json(),
            )
            for kind in RECORD_KINDS
            for i, r in enumerate(getattr(original, kind))
        ],
    )
    await conn.execute(
        "DELETE FROM rag_attribution_records WHERE kind='evidence' AND ordinal=2"
    )
    await conn.execute("""UPDATE rag_attribution_records
        SET payload=jsonb_set(payload,'{confidence}','2')
        WHERE kind='evidence' AND ordinal=0""")
    # Startup must not touch archived proof. The lazy index preserves stored
    # ordinals without validating/reformatting historical proof payloads.
    await create_attribution_records(conn)
    assert await conn.fetchval("SELECT count(*) FROM rag_attribution_record_index") == 0
    await ensure_record_indexes(conn, (snapshot_frontier(original),), user_id="owner")
    assert (
        await conn.fetchval("""SELECT record_key FROM rag_attribution_record_index
        WHERE kind='evidence' AND ordinal=3""")
        == "evidence:" + original.evidence[3].evidence_id
    )
    with pytest.raises(ValueError):
        await load_snapshots(conn, (snapshot_frontier(original),), user_id="owner")


@pytest.mark.asyncio
async def test_dense_leaf_closure_returns_compact_lossless_ranges(connection):
    from collections import Counter

    from vestry.attribution.dependencies import replay_record_ordinals

    original = await snapshot(n=40)
    await create_attribution_records(connection)
    await append_snapshot(connection, original, user_id="owner")
    leaves = {
        item.evidence_id
        for item in original.evidence
        if not item.metadata.get("vql_result")
    }
    expected = Counter(
        (kind, ordinal)
        for kind, ordinals in replay_record_ordinals(original, leaves).items()
        for ordinal in ordinals
    )
    query, args = _replay_closure_query(
        [snapshot_frontier(original)], [leaves], user_id="owner"
    )
    for mode in ("force_custom_plan", "force_generic_plan"):
        await connection.execute(f"SET plan_cache_mode={mode}")
        rows = await connection.fetch(query, *args)
        actual = Counter(
            (row["kind"], ordinal)
            for row in rows
            for ordinal in range(row["start"], row["finish"])
        )
        assert actual == expected
        assert len(rows) < len(actual)


@pytest.mark.asyncio
async def test_lazy_index_is_scoped_atomic_and_reused(connection):
    conn = connection
    original = await snapshot(n=2000)
    await create_attribution_records(conn)
    # Simulate pre-index storage, including unrelated undecodable history.
    await conn.copy_records_to_table(
        "rag_attribution_records",
        records=[
            (
                "owner",
                original.session_id,
                original.run_id,
                kind,
                i,
                r.model_dump_json(),
            )
            for kind in RECORD_KINDS
            for i, r in enumerate(getattr(original, kind))
        ],
    )
    await conn.execute("""INSERT INTO rag_attribution_records
        SELECT 'unrelated','other-session','other-run','evidence',i,'{}'::jsonb
        FROM generate_series(1,10000) i""")
    await create_attribution_records(conn)
    assert await conn.fetchval("SELECT count(*) FROM rag_attribution_record_index") == 0
    assert (
        await conn.fetchval("SELECT to_regclass('idx_attribution_native_result')")
        is None
    )

    class FailingBatch:
        def __init__(self, fail_on):
            self.batches = 0
            self.fail_on = fail_on

        def __getattr__(self, name):
            return getattr(conn, name)

        async def execute(self, query, *args, **kwargs):
            if query.startswith("INSERT INTO rag_attribution_record_index "):
                self.batches += 1
                assert len(args[3]) <= 5000
                if self.batches == self.fail_on:
                    raise RuntimeError("interrupted index batch")
            return await conn.execute(query, *args, **kwargs)

    frontier = snapshot_frontier(original)
    before = await conn.fetchval("SELECT count(*) FROM rag_attribution_records")
    failed = FailingBatch(2)
    with pytest.raises(RuntimeError, match="interrupted index batch"):
        await ensure_record_indexes(failed, (frontier,), user_id="owner")
    assert failed.batches == 2
    assert await conn.fetchval("SELECT count(*) FROM rag_attribution_record_index") == 0
    assert (
        await conn.fetchval("SELECT count(*) FROM rag_attribution_index_frontiers") == 0
    )
    await ensure_record_indexes(conn, (frontier,), user_id="owner")
    assert await conn.fetchval(
        "SELECT count(*) FROM rag_attribution_record_index"
    ) == sum(frontier["counts"].values())
    assert await conn.fetchval("SELECT count(*) FROM rag_attribution_records") == before
    assert (
        await conn.fetchval("SELECT count(*) FROM rag_attribution_index_frontiers") == 1
    )
    await ensure_record_indexes(FailingBatch(1), (frontier, frontier), user_id="owner")
    assert (await load_snapshots(conn, (frontier,), user_id="owner"))[0] == original


@pytest.mark.asyncio
async def test_concurrent_first_reads_share_one_complete_index(connection):
    import asyncio

    conn = connection
    original = await snapshot(n=20)
    await create_attribution_records(conn)
    await append_snapshot(conn, original, user_id="owner")
    # A pre-receipt index must be adopted atomically as well.
    await conn.execute("DELETE FROM rag_attribution_index_frontiers")
    other = await asyncpg.connect(os.environ["VESTRY_TEST_RAG_POSTGRES_DSN"])
    schema = await conn.fetchval("SELECT current_schema()")
    try:
        await other.execute(f'SET search_path TO "{schema}"')
        frontier = snapshot_frontier(original)
        await asyncio.gather(
            ensure_record_indexes(conn, (frontier,), user_id="owner"),
            ensure_record_indexes(other, (frontier,), user_id="owner"),
        )
        assert await conn.fetchval(
            "SELECT count(*) FROM rag_attribution_record_index"
        ) == sum(frontier["counts"].values())
        assert (
            await conn.fetchval("SELECT count(*) FROM rag_attribution_index_frontiers")
            == 1
        )
    finally:
        await other.close()
