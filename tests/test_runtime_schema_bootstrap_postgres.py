"""Startup receipts belong to the initialized database and commit only on success."""

import os
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from vestry.infrastructure.runtime_store import store as store_module
from vestry.infrastructure.runtime_store.store import RuntimeStore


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
async def test_successful_bootstrap_is_reused_and_revision_change_reruns(
    database, monkeypatch
):
    first = RuntimeStore(dsn=database)
    try:
        await first.initialize()
    finally:
        await first.close()

    original = RuntimeStore._create_table_if_needed
    calls = []

    async def record(self, conn):
        calls.append(True)
        await original(self, conn)

    monkeypatch.setattr(RuntimeStore, "_create_table_if_needed", record)
    second = RuntimeStore(dsn=database)
    try:
        await second.initialize()
        assert second._schema_bootstrap_complete
        assert not calls
    finally:
        await second.close()
    monkeypatch.setattr(store_module, "_RUNTIME_SCHEMA_REVISION", "test-next-schema")
    third = RuntimeStore(dsn=database)
    try:
        await third.initialize()
        assert calls == [True]
        async with third._connection() as conn:
            assert await RuntimeStore._bootstrap_complete(conn)
    finally:
        await third.close()


@pytest.mark.asyncio
async def test_failed_initialization_never_publishes_success_receipt(
    database, monkeypatch
):
    from vestry.infrastructure.runtime_store import vql_observation_migration

    original = vql_observation_migration.migrate_vql_observations

    async def fail(_conn):
        raise RuntimeError("conversion interrupted")

    monkeypatch.setattr(vql_observation_migration, "migrate_vql_observations", fail)
    first = RuntimeStore(dsn=database)
    try:
        with pytest.raises(RuntimeError, match="conversion interrupted"):
            await first.initialize()
        async with first._connection() as conn:
            assert not await RuntimeStore._bootstrap_complete(conn)
    finally:
        await first.close()
    monkeypatch.setattr(vql_observation_migration, "migrate_vql_observations", original)
    second = RuntimeStore(dsn=database)
    try:
        await second.initialize()
        async with second._connection() as conn:
            assert await RuntimeStore._bootstrap_complete(conn)
    finally:
        await second.close()


@pytest.mark.asyncio
async def test_cloud_migration_and_bulk_writes_preserve_tenant_policies(database):
    from pathlib import Path

    from tests.attribution.test_selective_frontier_postgres import snapshot
    from vestry.infrastructure.runtime_store.attribution_records import (
        append_snapshot,
        ensure_record_indexes,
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
        await append_snapshot(conn, original, user_id="owner")
        frontier = snapshot_frontier(original)
        assert await load_snapshot(conn, frontier, user_id="owner") == original
        await conn.execute("DELETE FROM rag_attribution_index_frontiers")
        await conn.execute("DELETE FROM rag_attribution_record_index")
        await ensure_record_indexes(conn, (frontier,), user_id="owner")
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
            "rag_attribution_index_frontiers",
        ):
            assert await conn.fetchval(f"SELECT count(*) FROM {table}") == 0
    finally:
        await conn.execute("RESET ROLE")
        await conn.execute(f'DROP OWNED BY "{role}"')
        await conn.execute(f'DROP ROLE "{role}"')
        await conn.close()
