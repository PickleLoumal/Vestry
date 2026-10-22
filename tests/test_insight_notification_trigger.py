"""The real PostgreSQL producer must not create system-insight inbox events."""

import asyncio
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from vestry.desktop.embedded_pg import EmbeddedPostgres


@pytest.mark.asyncio
@pytest.mark.parametrize("forward_migration", [False, True])
async def test_only_user_runs_publish_transactional_notifications(
    tmp_path, forward_migration
):
    postgres = EmbeddedPostgres(tmp_path / "home", preferred_port=38704)
    try:
        runtime = postgres.ensure_running()
        postgres.ensure_database(runtime, "vestry_rag")
        conn = await asyncpg.connect(runtime.dsn("vestry_rag"))
        listener = await asyncpg.connect(runtime.dsn("vestry_rag"))
        try:
            await conn.execute("""
                CREATE SCHEMA memory;
                CREATE TABLE memory.automations(
                    id uuid PRIMARY KEY, name text, kind text);
                CREATE TABLE memory.automation_runs(
                    id uuid PRIMARY KEY, automation_id uuid,
                    user_id text, status text, completed_at timestamptz,
                    result jsonb, error text);
            """)
            schema = Path("vestry/notifications/schema.sql").read_text()
            if forward_migration:
                # Reproduce the installed predecessor's producer before upgrading.
                schema = schema.replace("AND kind = 'user'", "")
            await conn.execute(schema)
            if forward_migration:
                migration = Path(
                    "supabase/migrations/20261022000200_system_insight_notifications.sql"
                ).read_text()
                await conn.execute(migration)
                await conn.execute(migration)
            events = []
            await listener.add_listener(
                "vestry_app_updates", lambda *args: events.append(args[-1])
            )
            for kind in ("system", "user"):
                automation = uuid4()
                await conn.execute(
                    "INSERT INTO memory.automations VALUES ($1,'Review',$2)",
                    automation,
                    kind,
                )
                for status in ("succeeded", "failed"):
                    run = uuid4()
                    await conn.execute(
                        """INSERT INTO memory.automation_runs
                        (id,automation_id,user_id,status)
                        VALUES ($1,$2,'test','running')""",
                        run,
                        automation,
                    )
                    tx = conn.transaction()
                    await tx.start()
                    await conn.execute(
                        "UPDATE memory.automation_runs SET status=$2 WHERE id=$1",
                        run,
                        status,
                    )
                    await tx.rollback()
                    assert (
                        await conn.fetchval(
                            "SELECT count(*) FROM memory.notifications "
                            "WHERE event_key LIKE $1",
                            f"automation:{run}:%",
                        )
                        == 0
                    )
                    before_events = len(events)
                    await conn.execute(
                        "UPDATE memory.automation_runs SET status=$2 WHERE id=$1",
                        run,
                        status,
                    )
                    await conn.execute(
                        "UPDATE memory.automation_runs SET status=$2 WHERE id=$1",
                        run,
                        status,
                    )
                    # Synchronize both connections so committed NOTIFY is processed.
                    await listener.execute("SELECT 1")
                    await asyncio.sleep(0)
                    count = await conn.fetchval(
                        "SELECT count(*) FROM memory.notifications "
                        "WHERE event_key LIKE $1",
                        f"automation:{run}:%",
                    )
                    assert count == (1 if kind == "user" else 0)
                    assert len(events) - before_events == count
            assert await conn.fetchval("SELECT count(*) FROM memory.notifications") == 2
        finally:
            await listener.close()
            await conn.close()
    finally:
        postgres.stop()
