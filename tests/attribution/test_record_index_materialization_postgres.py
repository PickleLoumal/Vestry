"""Derived indexes recover from canonical records without startup graph scans."""

import asyncio
import os
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from tests.attribution.test_selective_frontier_postgres import snapshot
from vestry.infrastructure.runtime_store.attribution_records import (
    RECORD_BATCH_SIZE,
    _ensure_record_index,
    append_snapshot,
    create_attribution_records,
    load_snapshot,
    snapshot_frontier,
)


@pytest_asyncio.fixture
async def database():
    dsn = os.environ.get("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    conn = await asyncpg.connect(dsn)
    schema = "record_projection_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}"')
    try:
        await create_attribution_records(conn)
        yield conn, dsn, schema
    finally:
        await conn.execute("RESET ROLE")
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


class ConnectionProbe:
    def __init__(self, conn):
        self.conn = conn
        self.history_rows = 0
        self.batches = 0
        self.reads = 0

    def __getattr__(self, name):
        return getattr(self.conn, name)

    async def fetch(self, query, *args):
        self.reads += 1
        rows = await self.conn.fetch(query, *args)
        if query.startswith("SELECT ordinal,payload"):
            assert len(rows) <= RECORD_BATCH_SIZE
            self.history_rows += len(rows)
        return rows

    async def execute(self, query, *args):
        if query.startswith("INSERT INTO rag_attribution_record_index"):
            self.batches += 1
            assert len(args[0]) <= RECORD_BATCH_SIZE
        return await self.conn.execute(query, *args)


async def seed(conn, *, n=400):
    original = await snapshot(n=n)
    async with conn.transaction():
        await append_snapshot(conn, original, user_id="owner")
    return original


@pytest.mark.asyncio
async def test_first_schema_setup_does_not_materialize_history(database):
    conn, _, _ = database
    original = await seed(conn)
    foreign = original.model_copy(update={"run_id": "unrelated"})
    async with conn.transaction():
        await append_snapshot(conn, foreign, user_id="other")
    await conn.execute("DROP TABLE rag_attribution_record_index CASCADE")

    class SchemaOnly(ConnectionProbe):
        async def fetch(self, *_args):
            pytest.fail("Schema installation must not read attribution payloads")

    await create_attribution_records(SchemaOnly(conn))
    assert await conn.fetchval("SELECT count(*) FROM rag_attribution_record_index") == 0
    frontier = snapshot_frontier(original)
    probe = ConnectionProbe(conn)
    await _ensure_record_index(probe, (frontier, frontier), user_id="owner")
    assert probe.history_rows == sum(frontier["counts"].values())
    assert (
        await conn.fetchval(
            "SELECT count(*) FROM rag_attribution_record_index WHERE user_id='other'"
        )
        == 0
    )
    assert await load_snapshot(conn, frontier, user_id="owner") == original
    probe.history_rows = probe.batches = probe.reads = 0
    await _ensure_record_index(probe, (frontier,) * 100, user_id="owner")
    assert probe.history_rows == probe.batches == 0
    assert probe.reads == 1


@pytest.mark.asyncio
async def test_concurrent_readers_publish_the_same_projection_once(database):
    conn, dsn, schema = database
    original = await seed(conn)
    frontier = snapshot_frontier(original)
    await conn.execute("TRUNCATE rag_attribution_record_index")
    other = await asyncpg.connect(dsn, server_settings={"search_path": schema})
    try:
        await asyncio.gather(
            _ensure_record_index(conn, (frontier,), user_id="owner"),
            _ensure_record_index(other, (frontier,), user_id="owner"),
        )
        assert await conn.fetchval(
            "SELECT count(*) FROM rag_attribution_record_index"
        ) == sum(frontier["counts"].values())
    finally:
        await other.close()


@pytest.mark.asyncio
async def test_projection_failure_rolls_back_every_batch_and_retries(database):
    conn, _, _ = database
    original = await seed(conn)
    frontier = snapshot_frontier(original)
    assert sum(frontier["counts"].values()) > RECORD_BATCH_SIZE
    await conn.execute("TRUNCATE rag_attribution_record_index")

    class FailingProjection(ConnectionProbe):
        async def execute(self, query, *args):
            result = await super().execute(query, *args)
            if self.batches == 2:
                raise RuntimeError("interrupted projection")
            return result

    with pytest.raises(RuntimeError, match="interrupted projection"):
        await _ensure_record_index(
            FailingProjection(conn), (frontier,), user_id="owner"
        )
    assert await conn.fetchval("SELECT count(*) FROM rag_attribution_record_index") == 0
    await _ensure_record_index(conn, (frontier,), user_id="owner")
    assert await load_snapshot(conn, frontier, user_id="owner") == original


@pytest.mark.asyncio
async def test_bulk_append_obeys_row_security_and_rolls_back_other_owner(database):
    conn, _, schema = database
    original = await snapshot(n=10)
    role = "projection_reader_" + uuid4().hex
    await conn.execute(f'CREATE ROLE "{role}"')
    try:
        await conn.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO "{role}"')
        for table in ("rag_attribution_records", "rag_attribution_record_index"):
            await conn.execute(f'GRANT SELECT, INSERT ON {table} TO "{role}"')
            await conn.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            await conn.execute(
                f"CREATE POLICY owner_scope ON {table} "
                "USING (user_id=current_setting('test.owner'))"
            )
        await conn.execute(f'SET ROLE "{role}"')
        await conn.execute("SELECT set_config('test.owner','owner',false)")
        async with conn.transaction():
            await append_snapshot(conn, original, user_id="owner")
        assert (
            await load_snapshot(conn, snapshot_frontier(original), user_id="owner")
            == original
        )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with conn.transaction():
                await append_snapshot(conn, original, user_id="other")
        await conn.execute("RESET ROLE")
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM rag_attribution_records WHERE user_id='other'"
            )
            == 0
        )
    finally:
        await conn.execute("RESET ROLE")
        await conn.execute(f'DROP OWNED BY "{role}"')
        await conn.execute(f'DROP ROLE "{role}"')
