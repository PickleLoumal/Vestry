"""Lossless, incremental attribution storage on a disposable PostgreSQL schema."""

import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from tests.vql.test_domain_protocol import engine, materialize
from vestry.infrastructure.runtime_store.attribution_records import (
    _frontier_records_query,
    append_snapshot,
    create_attribution_records,
    load_snapshot,
    load_snapshots,
    snapshot_frontier,
)


@pytest.mark.asyncio
async def test_bulk_snapshot_roundtrip_reuse_and_transaction_rollback():
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for record storage acceptance")
    conn = await asyncpg.connect(dsn)
    schema = "attribution_records_" + uuid4().hex
    try:
        await conn.execute(f'CREATE SCHEMA "{schema}"')
        await conn.execute(f'SET search_path TO "{schema}"')
        await create_attribution_records(conn)
        service, _ = engine(n=2000)
        bundle = await service.execute(
            {"queries": [{"name": "rows", "domain": "transaction"}]}
        )
        snapshot, _ = materialize(bundle)
        frontier = snapshot_frontier(snapshot)
        async with conn.transaction():
            await append_snapshot(conn, snapshot, user_id="owner")
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM rag_attribution_records "
                "WHERE kind='evidence' AND payload ? 'presentation'"
            )
            == 0
        )
        rows_before = await conn.fetchval(
            "SELECT count(*) FROM rag_attribution_records"
        )
        async with conn.transaction():
            await append_snapshot(conn, snapshot, user_id="owner")
        assert (
            await conn.fetchval("SELECT count(*) FROM rag_attribution_records")
            == rows_before
            == sum(frontier["counts"].values())
        )
        restored = await load_snapshot(conn, frontier, user_id="owner")
        assert restored == snapshot
        next_snapshot = snapshot.model_copy(update={"run_id": "next-run"})
        async with conn.transaction():
            await append_snapshot(conn, next_snapshot, user_id="owner")
        restored_batch = await load_snapshots(
            conn, (frontier, snapshot_frontier(next_snapshot)), user_id="owner"
        )
        assert restored_batch == (snapshot, next_snapshot)
        assert restored_batch[0].evidence[0] is restored_batch[1].evidence[0]

        # SQL row arrival order is not part of the persistence contract.
        class ReversedRows:
            async def fetch(self, query, *args):
                return list(reversed(await conn.fetch(query, *args)))

        mixed = await load_snapshots(
            ReversedRows(),
            (
                snapshot_frontier(next_snapshot),
                snapshot.model_dump(mode="json"),
                frontier,
                frontier,
            ),
            user_id="owner",
        )
        assert mixed == (next_snapshot, snapshot, snapshot, snapshot)
        assert mixed[2].evidence[0] is mixed[3].evidence[0]
        assert await load_snapshots(conn, (), user_id="owner") == ()
        with pytest.raises(ValueError, match="missing records"):
            await load_snapshot(conn, frontier, user_id="other-owner")
        with pytest.raises(RuntimeError, match="roll back"):
            async with conn.transaction():
                await append_snapshot(conn, snapshot, user_id="aborted-owner")
                raise RuntimeError("roll back")
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM rag_attribution_records "
                "WHERE user_id='aborted-owner'"
            )
            == 0
        )
        # Prefix reads exclude later append-only rows; a hole inside the
        # requested prefix still fails the existing frontier completeness check.
        await conn.execute(
            "INSERT INTO rag_attribution_records "
            "SELECT user_id, session_id, run_id, kind, ordinal+100000, payload "
            "FROM rag_attribution_records WHERE run_id=$1 AND kind='evidence'",
            snapshot.run_id,
        )
        assert await load_snapshot(conn, frontier, user_id="owner") == snapshot
        await conn.execute(
            "DELETE FROM rag_attribution_records "
            "WHERE run_id=$1 AND kind='evidence' AND ordinal=0",
            snapshot.run_id,
        )
        with pytest.raises(ValueError, match="missing records"):
            await load_snapshot(conn, frontier, user_id="owner")
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
async def test_sparse_and_dense_frontier_prepared_plans():
    """Sparse reads seek the PK; dense reads do not sort/spill JSON payloads."""
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for record storage acceptance")
    conn = await asyncpg.connect(dsn)
    schema = "attribution_plans_" + uuid4().hex

    def literal(value):
        if isinstance(value, (list, tuple)):
            return "ARRAY[" + ",".join(map(literal, value)) + "]"
        if isinstance(value, int):
            return str(value)
        return "'" + value.replace("'", "''") + "'"

    def nodes(plan):
        yield plan
        for child in plan.get("Plans", ()):
            yield from nodes(child)

    try:
        await conn.execute(f'CREATE SCHEMA "{schema}"')
        await conn.execute(f'SET search_path TO "{schema}"')
        await create_attribution_records(conn)
        await conn.execute("""
            INSERT INTO rag_attribution_records
            SELECT 'owner', 'session', 'run-' || r, 'evidence', i,
                jsonb_build_object('id', r || '-' || i, 'body', repeat('x', 400))
            FROM generate_series(0,199) r CROSS JOIN generate_series(0,999) i
        """)
        await conn.execute("ANALYZE rag_attribution_records")
        for mode in ("force_custom_plan", "force_generic_plan"):
            await conn.execute(f"SET plan_cache_mode={mode}")
            for run_count, record_count in ((1, 10), (200, 1000)):
                frontiers = tuple(
                    {
                        "session_id": "session",
                        "run_id": f"run-{index}",
                        "counts": {
                            "sources": 0,
                            "evidence": record_count,
                            "evidence_spans": 0,
                            "handles": 0,
                            "formulas": 0,
                        },
                    }
                    for index in range(run_count)
                )
                query, args = _frontier_records_query(frontiers, user_id="owner")
                await conn.execute("PREPARE frontier_read AS " + query)
                execution = (
                    "EXECUTE frontier_read(" + ",".join(map(literal, args)) + ")"
                )
                plan = json.loads(
                    await conn.fetchval(
                        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + execution
                    )
                )[0]["Plan"]
                await conn.execute("DEALLOCATE frontier_read")
                assert plan["Actual Rows"] == run_count * record_count
                assert plan["Temp Read Blocks"] == plan["Temp Written Blocks"] == 0
                if run_count == 1:
                    scans = [
                        node
                        for node in nodes(plan)
                        if node.get("Relation Name") == "rag_attribution_records"
                    ]
                    assert scans
                    for scan in scans:
                        assert scan["Node Type"] in ("Index Scan", "Index Only Scan")
                        assert all(
                            column in scan["Index Cond"]
                            for column in (
                                "user_id",
                                "session_id",
                                "run_id",
                                "kind",
                                "ordinal",
                            )
                        )
                        assert scan["Actual Rows"] * scan["Actual Loops"] <= 10
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
async def test_record_index_is_created_with_its_owner_despite_search_path_shadow():
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for record storage acceptance")
    conn = await asyncpg.connect(dsn)
    fallback = "attribution_fallback_" + uuid4().hex
    owner = "attribution_owner_" + uuid4().hex
    try:
        await conn.execute(f'CREATE SCHEMA "{fallback}"')
        await conn.execute(f'CREATE SCHEMA "{owner}"')
        await conn.execute(f'SET search_path TO "{fallback}"')
        await create_attribution_records(conn)
        await conn.execute(
            "CREATE INDEX idx_attribution_native_result "
            "ON rag_attribution_records(user_id)"
        )
        await conn.execute(f'SET search_path TO "{owner}", "{fallback}"')
        await create_attribution_records(conn)
        assert (
            await conn.fetchval(
                f"SELECT to_regclass('{fallback}.idx_attribution_native_result')"
            )
            is not None
        )
        service, _ = engine(n=2)
        bundle = await service.execute(
            {"queries": [{"name": "rows", "domain": "transaction"}]}
        )
        snapshot, _ = materialize(bundle)
        async with conn.transaction():
            await append_snapshot(conn, snapshot, user_id="owner")
        assert (
            await load_snapshot(conn, snapshot_frontier(snapshot), user_id="owner")
            == snapshot
        )
        assert (
            await conn.fetchval(
                f'SELECT count(*) FROM "{fallback}".rag_attribution_record_index'
            )
            == 0
        )
    finally:
        await conn.execute(f'DROP SCHEMA "{owner}" CASCADE')
        await conn.execute(f'DROP SCHEMA "{fallback}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
async def test_checkpoint_and_terminal_share_lossless_records():
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.infrastructure.runtime_store.store import RuntimeStore
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.contracts import RunCompletedEvent, RunOutput
    from vestry.runtime.durable_intent import (
        DurableIntentCheckpointStore,
        IntentFrontierCheckpoint,
    )

    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for record storage acceptance")
    conn = await asyncpg.connect(dsn)
    schema = "attribution_owners_" + uuid4().hex

    @asynccontextmanager
    async def connection():
        yield conn

    memory = SimpleNamespace(_connection=connection, _parse_jsonb=json.loads)
    try:
        await conn.execute(f'CREATE SCHEMA "{schema}"')
        await conn.execute(f'SET search_path TO "{schema}"')
        await conn.execute(f'SET search_path TO "{schema}", public')
        await RuntimeStore()._create_table_if_needed(conn)
        service, _ = engine(n=20)
        bundle = await service.execute(
            {"queries": [{"name": "rows", "domain": "transaction"}]}
        )
        snapshot, _ = materialize(bundle)
        checkpoint = IntentFrontierCheckpoint(
            phase="admitted",
            run_id=snapshot.run_id,
            session_id=snapshot.session_id,
            user_id="owner",
            actor="owner",
            query="Analyze finances",
            provider="test",
            provider_model="test",
            runtime_metadata={},
            frontier_index=0,
            attribution_snapshot=snapshot,
        )
        store = DurableIntentCheckpointStore(memory=memory)
        lease = str(uuid4())
        assert await store.admit(checkpoint, lease_id=lease)
        assert await store.save(checkpoint, lease_id=lease)
        restored = await store.read_checkpoint(
            user_id="owner", session_id=snapshot.session_id, run_id=snapshot.run_id
        )
        assert restored.attribution_snapshot == snapshot
        count = await conn.fetchval("SELECT count(*) FROM rag_attribution_records")
        answer = AnswerAttributor.compile(raw_markdown="Analysis", evidence=snapshot)
        events = ChatRunEventStore(memory=memory)
        await events.commit_terminal(
            run_id=snapshot.run_id,
            session_id=snapshot.session_id,
            user_id="owner",
            items=[],
            terminal=RunCompletedEvent(
                run_id=snapshot.run_id,
                sequence=1,
                final_response_identity={
                    "response_id": None,
                    "item_id": "answer",
                    "output_index": 0,
                    "provider_turn": 0,
                    "phase": "final_answer",
                },
                output=RunOutput(
                    document=answer.document, attribution=answer.attribution
                ),
                attribution_frontier=snapshot,
            ),
        )
        assert (
            await conn.fetchval("SELECT count(*) FROM rag_attribution_records") == count
        )
        restored_events = await events.list_events(
            session_id=snapshot.session_id,
            user_id="owner",
            item_kind="attribution_frontier",
        )
        assert restored_events[0].event["snapshot"] == snapshot_frontier(snapshot)
        stored = json.loads(
            await conn.fetchval(
                "SELECT event FROM chat_run_events "
                "WHERE item_kind='attribution_frontier'"
            )
        )
        assert stored["snapshot"] == snapshot_frontier(snapshot)
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()
