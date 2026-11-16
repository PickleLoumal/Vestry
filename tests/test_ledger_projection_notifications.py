"""Synthetic PostgreSQL contract tests; every test owns and drops its schema."""

import asyncio
import importlib.util
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from vestry.runtime.app_updates import (
    AppUpdateBus,
    LedgerProjectionChanged,
    NotificationProjectionChanged,
)


@pytest.fixture
async def ledger_updates():
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_POSTGRES_DSN to an isolated PostgreSQL instance")
    schema = f"ledger_updates_{uuid4().hex}"
    conn = await asyncpg.connect(dsn)
    await conn.execute(f"CREATE SCHEMA {schema}")
    await conn.execute(f"SET search_path TO {schema}, public")
    await conn.execute(
        "CREATE TABLE mission_ledger_event_outbox(id uuid PRIMARY KEY, "
        "user_id text, ledger_id uuid, payload jsonb)"
    )
    path = Path("alembic/versions/20261115_0133_ledger_projection_notifications.py")
    spec = importlib.util.spec_from_file_location("ledger_notify_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Exercise the actual Alembic/SQLAlchemy asyncpg path. Raw asyncpg.execute
    # accepts multiple commands and would conceal an invalid prepared DDL call.
    engine = create_async_engine(dsn.replace("postgresql://", "postgresql+asyncpg://"))
    try:
        async with engine.begin() as migration_conn:
            await migration_conn.execute(
                text(f"SET LOCAL search_path TO {schema}, public")
            )

            def apply_revisions(sync_conn):
                with Operations.context(MigrationContext.configure(sync_conn)):
                    module.upgrade()
                    module.downgrade()
                    module.upgrade()

            await migration_conn.run_sync(apply_revisions)
    finally:
        await engine.dispose()
    opened = []

    @asynccontextmanager
    async def connection():
        listener = await asyncpg.connect(dsn)
        opened.append(listener)
        try:
            yield listener
        finally:
            await listener.close()

    try:
        yield conn, connection, opened
    finally:
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()


@pytest.mark.asyncio
async def test_commit_only_owner_isolated_hint_uses_same_app_subscription(
    ledger_updates,
):
    conn, factory, _ = ledger_updates
    bus = AppUpdateBus(connection_factory=factory, ledger_connection_factory=factory)
    wakeups, relays = [], []
    bus.set_maintenance_listener(lambda owner: wakeups.append(owner))
    bus.set_event_relay_listener(lambda: relays.append(True))
    owner = str(uuid4())
    ledger = uuid4()
    async with (
        bus.subscribe(user_id=owner) as queue,
        bus.subscribe(user_id="other") as other,
    ):
        wakeups.clear()
        tx = conn.transaction()
        await tx.start()
        await conn.execute(
            "INSERT INTO mission_ledger_event_outbox VALUES ($1,$2,$3,$4)",
            uuid4(),
            owner,
            ledger,
            json.dumps({"changed_sources": {"subscriptions": {"all_records": True}}}),
        )
        assert await bus.receive(queue, timeout=0.02) is None
        await tx.rollback()
        assert await bus.receive(queue, timeout=0.02) is None
        assert wakeups == []
        await conn.execute(
            "INSERT INTO mission_ledger_event_outbox VALUES ($1,$2,$3,$4)",
            uuid4(),
            owner,
            ledger,
            json.dumps({"changed_sources": {"subscriptions": {"all_records": True}}}),
        )
        update = await bus.receive(queue, timeout=1)
        assert isinstance(update, LedgerProjectionChanged)
        assert update.ledger_id == ledger and update.recurring_changed
        assert set(update.model_dump()) == {
            "schema_version",
            "event",
            "ledger_id",
            "recurring_changed",
        }
        assert len(wakeups) == len(relays) == 1
        assert await bus.receive(other, timeout=0.02) is None
        await conn.execute(
            "SELECT pg_notify($1,$2)",
            "vestry_app_updates",
            json.dumps(
                {
                    "user_id": owner,
                    "update": {"event": "notification_projection_changed"},
                }
            ),
        )
        assert isinstance(
            await bus.receive(queue, timeout=1), NotificationProjectionChanged
        )
        assert len(wakeups) == 1
    await bus.close()


@pytest.mark.asyncio
async def test_listener_stays_for_cloud_worker_without_browser_and_reconnect_wakes(
    ledger_updates,
):
    conn, factory, opened = ledger_updates
    bus = AppUpdateBus(connection_factory=factory, ledger_connection_factory=factory)
    wakeups = []
    bus.set_maintenance_listener(lambda owner: wakeups.append(owner))
    await bus.verify_transport()
    await bus.start()
    wakeups.clear()
    try:
        await conn.execute(
            "INSERT INTO mission_ledger_event_outbox VALUES ($1,$2,$3,$4)",
            uuid4(),
            str(uuid4()),
            uuid4(),
            json.dumps({"changed_sources": {"installments": {}}}),
        )
        async with asyncio.timeout(1):
            while not wakeups:
                await asyncio.sleep(0.001)
        # A transport break wakes the existing worker; start reconnects all
        # sources and asks it to catch up from canonical storage.
        await opened[-1].close()
        before = len(wakeups)
        await bus.start()
        assert len(wakeups) > before
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_separate_connection_sources_do_not_double_deliver(ledger_updates):
    conn, factory, opened = ledger_updates

    @asynccontextmanager
    async def ledger_factory():
        async with factory() as connection:
            yield connection

    bus = AppUpdateBus(
        connection_factory=factory, ledger_connection_factory=ledger_factory
    )
    owner = str(uuid4())
    try:
        async with bus.subscribe(user_id=owner) as queue:
            assert len(opened) == 2
            await conn.execute(
                "INSERT INTO mission_ledger_event_outbox VALUES ($1,$2,$3,$4)",
                uuid4(),
                owner,
                uuid4(),
                json.dumps({"changed_sources": {"transactions": {}}}),
            )
            message = await bus.receive(queue, timeout=1)
            assert (
                isinstance(message, LedgerProjectionChanged)
                and not message.recurring_changed
            )
            assert await bus.receive(queue, timeout=0.02) is None
    finally:
        await bus.close()


@pytest.mark.asyncio
async def test_one_final_hint_for_transaction_then_subscription_capture(ledger_updates):
    conn, factory, _ = ledger_updates
    bus = AppUpdateBus(connection_factory=factory, ledger_connection_factory=factory)
    owner, event_id, ledger = str(uuid4()), uuid4(), uuid4()
    async with bus.subscribe(user_id=owner) as queue:
        async with conn.transaction():
            await conn.execute(
                "INSERT INTO mission_ledger_event_outbox VALUES ($1,$2,$3,$4)",
                event_id,
                owner,
                ledger,
                json.dumps({"changed_sources": {"transactions": {}}}),
            )
            await conn.execute(
                "UPDATE mission_ledger_event_outbox SET payload=$1 WHERE id=$2",
                json.dumps(
                    {"changed_sources": {"transactions": {}, "subscriptions": {}}}
                ),
                event_id,
            )
            assert await bus.receive(queue, timeout=0.02) is None
        message = await bus.receive(queue, timeout=1)
        assert (
            isinstance(message, LedgerProjectionChanged) and message.recurring_changed
        )
        assert await bus.receive(queue, timeout=0.02) is None
        # Relay/lease bookkeeping is not a financial projection mutation.
        await conn.execute(
            "UPDATE mission_ledger_event_outbox SET payload=payload WHERE id=$1",
            event_id,
        )
        assert await bus.receive(queue, timeout=0.02) is None
    await bus.close()


@pytest.mark.asyncio
async def test_local_ledger_listener_defaults_to_existing_ledger_dsn(
    monkeypatch, ledger_updates
):
    from vestry.config import settings
    from vestry.ledger.db import ledger_notification_connection

    monkeypatch.setattr(settings, "ledger_db_mode", "local")
    monkeypatch.setattr(
        settings, "ledger_db_local_dsn", os.environ["VESTRY_TEST_POSTGRES_DSN"]
    )
    monkeypatch.setattr(settings, "ledger_db_notification_dsn", None)
    async with ledger_notification_connection() as connection:
        assert await connection.fetchval(
            "SELECT current_database()"
        ) == await ledger_updates[0].fetchval("SELECT current_database()")
