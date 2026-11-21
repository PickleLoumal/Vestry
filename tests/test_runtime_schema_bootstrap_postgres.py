"""The cloud attribution migration must support tenant-scoped writes and replay."""

import os
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio


@pytest_asyncio.fixture
async def database():
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL for startup acceptance")
    name = "vestry_bootstrap_" + uuid4().hex
    admin = await asyncpg.connect(dsn)
    await admin.execute(f'CREATE DATABASE "{name}" TEMPLATE template0')
    parts = urlsplit(dsn)
    target = urlunsplit(
        (parts.scheme, parts.netloc, "/" + name, parts.query, parts.fragment)
    )
    try:
        yield target
    finally:
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


@pytest.mark.asyncio
async def test_cloud_migration_and_bulk_writes_preserve_tenant_policies(database):
    from pathlib import Path

    from tests.attribution.test_selective_frontier_postgres import snapshot
    from vestry.infrastructure.runtime_store.attribution_records import (
        _ensure_record_index,
        append_snapshot,
        load_snapshot,
        snapshot_frontier,
    )

    original = await snapshot(n=12)
    role = "attribution_test_" + uuid4().hex
    conn = await asyncpg.connect(database)
    await conn.execute(f'CREATE ROLE "{role}"')
    try:
        await conn.execute("CREATE SCHEMA memory")
        await conn.execute("""CREATE FUNCTION memory.current_memory_user_id()
            RETURNS text LANGUAGE sql STABLE AS $$
                SELECT current_setting('app.current_user_id', true)
            $$""")
        sql = (
            Path(__file__).resolve().parents[1]
            / "supabase/migrations/20261109010000_attribution_lazy_index.sql"
        ).read_text()
        await conn.execute(sql.replace("vestry_memory", role))
        await conn.execute(f'GRANT USAGE ON SCHEMA memory TO "{role}"')
        await conn.execute(f'SET ROLE "{role}"')
        await conn.execute("SELECT set_config('app.current_user_id','owner',false)")
        async with conn.transaction():
            await append_snapshot(conn, original, user_id="owner")
        frontier = snapshot_frontier(original)
        assert await load_snapshot(conn, frontier, user_id="owner") == original
        await conn.execute("DELETE FROM rag_attribution_record_index")
        await _ensure_record_index(conn, (frontier,), user_id="owner")
        assert await conn.fetchval(
            "SELECT count(*) FROM rag_attribution_record_index"
        ) == sum(frontier["counts"].values())
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await append_snapshot(conn, original, user_id="another-owner")
        await conn.execute(
            "SELECT set_config('app.current_user_id','another-owner',false)"
        )
        for table in (
            "rag_attribution_records",
            "rag_attribution_record_index",
        ):
            assert await conn.fetchval(f"SELECT count(*) FROM {table}") == 0
    finally:
        await conn.execute("RESET ROLE")
        await conn.execute(f'DROP OWNED BY "{role}"')
        await conn.execute(f'DROP ROLE "{role}"')
        await conn.close()
