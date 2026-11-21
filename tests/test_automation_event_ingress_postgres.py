"""Actual event matching/run admission under concurrent PostgreSQL transactions."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from vestry.automation.events import AutomationDomainEvent
from vestry.automation.postgres import PostgresAutomationStore


@pytest.fixture
async def ingress():
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires an isolated PostgreSQL test database")
    schema = "event_ingress_" + uuid4().hex
    admin = await asyncpg.connect(dsn)
    await admin.execute(f"CREATE SCHEMA {schema}")
    await admin.execute(f"SET search_path TO {schema}, public")
    await admin.execute("""
        CREATE TABLE automation_events (
            id uuid PRIMARY KEY, user_id text NOT NULL, event_type text NOT NULL,
            source_ref text, occurred_at timestamptz, payload jsonb);
        CREATE TABLE automations (
            id uuid PRIMARY KEY, user_id text NOT NULL, name text, instruction text,
            status text, triggers jsonb, meta jsonb DEFAULT '{}',
            execution_config jsonb DEFAULT '{}', grants jsonb DEFAULT '[]',
            version int DEFAULT 1, next_run_at timestamptz,
            consecutive_failures int DEFAULT 0, pause_reason text,
            event_cursor_at timestamptz, created_at timestamptz,
            updated_at timestamptz, kind text DEFAULT 'user');
        CREATE TABLE automation_event_deliveries (
            automation_id uuid, event_id uuid, matched_at timestamptz, run_id uuid,
            PRIMARY KEY(automation_id,event_id));
        CREATE TABLE automation_runs (
            id uuid PRIMARY KEY, automation_id uuid, user_id text, trigger text,
            status text, occurrence_key text, scheduled_for timestamptz,
            available_at timestamptz, instruction_snapshot text,
            config_snapshot jsonb, grants_snapshot jsonb,
            trigger_evidence_snapshot jsonb, contributing_event_ids jsonb,
            definition_version int, attempt_count int, coalesced_count int,
            created_at timestamptz, updated_at timestamptz, error text,
            lease_owner text, lease_expires_at timestamptz, started_at timestamptz,
            completed_at timestamptz, result jsonb,
            UNIQUE(automation_id,occurrence_key));
    """)

    class ScopedConnection:
        def __init__(self, connection):
            self.connection = connection

        def transaction(self):
            return self.connection.transaction()

        async def fetchval(self, sql, *args):
            return await self.connection.fetchval(
                sql.replace("memory.", schema + "."), *args
            )

        async def fetchrow(self, sql, *args):
            return await self.connection.fetchrow(
                sql.replace("memory.", schema + "."), *args
            )

        async def fetch(self, sql, *args):
            return await self.connection.fetch(
                sql.replace("memory.", schema + "."), *args
            )

        async def execute(self, sql, *args):
            return await self.connection.execute(
                sql.replace("memory.", schema + "."), *args
            )

    @asynccontextmanager
    async def connection():
        conn = await asyncpg.connect(dsn, server_settings={"application_name": schema})
        try:
            yield ScopedConnection(conn)
        finally:
            await conn.close()

    store = PostgresAutomationStore(memory=SimpleNamespace(_connection=connection))
    now, owner, automation = datetime.now(UTC), str(uuid4()), uuid4()
    for user, identifier in [(owner, automation), ("other-owner", uuid4())]:
        await admin.execute(
            """INSERT INTO automations
            (id,user_id,name,instruction,status,triggers,created_at,updated_at)
            VALUES($1,$2,'Synthetic','Review payment','active',$3,$4,$4)""",
            identifier,
            user,
            json.dumps(
                {
                    "version": 1,
                    "root": {
                        "kind": "event",
                        "event_type": "ledger.transaction.created",
                        "condition": {
                            "op": "compare",
                            "field": "amount",
                            "operator": "gte",
                            "value": 0,
                        },
                        "coalesce_seconds": 60,
                    },
                }
            ),
            now - timedelta(minutes=1),
        )
    event = AutomationDomainEvent(
        id=uuid4(),
        user_id=owner,
        event_type="ledger.transaction.created",
        source_ref=str(uuid4()),
        occurred_at=now,
        payload={"amount": 10, "description": "Synthetic"},
    )
    try:
        yield store, admin, automation, event
    finally:
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


async def wait_for_ingress_lock(admin, task):
    async with asyncio.timeout(2):
        while not task.done() and not await admin.fetchval(
            "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
            "WHERE application_name=$1 AND wait_event_type='Lock')",
            await admin.fetchval("SELECT current_schema()"),
        ):
            await admin.execute("SELECT pg_stat_clear_snapshot()")
            await asyncio.sleep(0.001)
    assert not task.done()


@pytest.mark.asyncio
async def test_locked_matching_definition_waits_before_receipt_commit(ingress):
    store, admin, automation, event = ingress
    tx = admin.transaction()
    await tx.start()
    await admin.fetchrow("SELECT * FROM automations WHERE id=$1 FOR UPDATE", automation)
    task = asyncio.create_task(store.ingest_event(event))
    try:
        await wait_for_ingress_lock(admin, task)
        assert await admin.fetchval("SELECT count(*) FROM automation_events") == 0
    finally:
        await tx.rollback()
    runs = await asyncio.wait_for(task, timeout=2)
    assert len(runs) == 1
    assert runs[0].automation_id == automation
    assert await store.ingest_event(event) == []
    assert await admin.fetchval("SELECT count(*) FROM automation_events") == 1
    assert await admin.fetchval("SELECT count(*) FROM automation_runs") == 1
    assert await admin.fetchval("SELECT count(*) FROM automation_event_deliveries") == 1


@pytest.mark.asyncio
async def test_concurrent_same_source_event_has_one_run_and_delivery(ingress):
    store, admin, _, event = ingress
    results = await asyncio.gather(store.ingest_event(event), store.ingest_event(event))
    assert sorted(map(len, results)) == [0, 1]
    assert await admin.fetchval("SELECT count(*) FROM automation_events") == 1
    assert await admin.fetchval("SELECT count(*) FROM automation_runs") == 1
    assert await admin.fetchval("SELECT count(*) FROM automation_event_deliveries") == 1
    assert (
        await admin.fetchval(
            "SELECT count(*) FROM automation_runs WHERE user_id='other-owner'"
        )
        == 0
    )


@pytest.mark.asyncio
async def test_failed_admission_rolls_back_receipt_and_allows_same_id_retry(
    ingress, monkeypatch
):
    store, admin, _, event = ingress
    original = store._enqueue_run_on_connection

    async def fail_after_insert(conn, run):
        await original(conn, run)
        raise RuntimeError("synthetic failure before receipt commit")

    monkeypatch.setattr(store, "_enqueue_run_on_connection", fail_after_insert)
    with pytest.raises(RuntimeError, match="before receipt commit"):
        await store.ingest_event(event)
    for table in (
        "automation_events",
        "automation_runs",
        "automation_event_deliveries",
    ):
        assert await admin.fetchval(f"SELECT count(*) FROM {table}") == 0
    monkeypatch.setattr(store, "_enqueue_run_on_connection", original)
    assert len(await store.ingest_event(event)) == 1


@pytest.mark.asyncio
async def test_distinct_concurrent_events_coalesce_without_losing_either(ingress):
    from dataclasses import replace

    store, admin, _, first = ingress
    second = replace(first, id=uuid4(), source_ref=str(uuid4()))
    results = await asyncio.gather(
        store.ingest_event(first), store.ingest_event(second)
    )
    assert all(len(runs) == 1 for runs in results)
    assert results[0][0].id == results[1][0].id
    row = await admin.fetchrow("SELECT * FROM automation_runs")
    assert set(json.loads(row["contributing_event_ids"])) == {
        str(first.id),
        str(second.id),
    }
    assert row["coalesced_count"] == 1
    assert await admin.fetchval("SELECT count(*) FROM automation_event_deliveries") == 2


@pytest.mark.asyncio
async def test_cancelled_lock_wait_does_not_commit_event_receipt(ingress):
    store, admin, automation, event = ingress
    tx = admin.transaction()
    await tx.start()
    await admin.fetchrow("SELECT * FROM automations WHERE id=$1 FOR UPDATE", automation)
    task = asyncio.create_task(store.ingest_event(event))
    try:
        await wait_for_ingress_lock(admin, task)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        await tx.rollback()
    assert await admin.fetchval("SELECT count(*) FROM automation_events") == 0
    assert len(await store.ingest_event(event)) == 1
