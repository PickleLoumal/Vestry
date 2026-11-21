"""History/live ordering against real SQL and the canonical notification store."""

import os
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from vestry.ledger.tenancy import ledger_owner_scope
from vestry.notifications.monitor import sync_history
from vestry.notifications.store import NotificationEvent, NotificationStore


@pytest.mark.asyncio
@pytest.mark.parametrize("live_first", [False, True])
async def test_outbox_owned_payment_stays_unread_while_true_history_stays_read(
    monkeypatch, live_first
):
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_POSTGRES_DSN to an isolated PostgreSQL instance")
    schema = "notification_history_" + uuid4().hex
    owner, ledger, old, live, subscription = (str(uuid4()) for _ in range(5))
    conn = await asyncpg.connect(dsn)
    await conn.execute(f"CREATE SCHEMA {schema}")
    await conn.execute(f"SET search_path TO {schema}, public")
    await conn.execute("""CREATE TABLE ledgers(id UUID, owner_user_id TEXT);
        CREATE TABLE current_transactions(id UUID, ledger_id UUID, source_type TEXT,
        source_id TEXT, description TEXT, created_at TIMESTAMPTZ, date DATE,
        amount NUMERIC, currency TEXT, journal_entry_id UUID, entry_kind TEXT);
        CREATE TABLE fx_execution_contexts(journal_entry_id UUID, ledger_id UUID,
        original_amount NUMERIC, original_currency TEXT);
        CREATE TABLE installment_payment_requests(
            transaction_id UUID, idempotency_key TEXT);
        CREATE TABLE automation_event_outbox(
            ledger_id UUID, user_id TEXT, event_type TEXT, source_ref TEXT);
        CREATE TABLE automations(id UUID, user_id TEXT, name TEXT, kind TEXT);
        CREATE TABLE automation_runs(id UUID, user_id TEXT,
            automation_id UUID, status TEXT, completed_at TIMESTAMPTZ);
    """)
    await conn.execute(
        Path("vestry/notifications/schema.sql")
        .read_text()
        .replace("memory.", f"{schema}.")
        .replace("search_path = memory", f"search_path = {schema}")
    )
    await conn.execute("INSERT INTO ledgers VALUES($1,$2)", ledger, owner)
    now = datetime.now(UTC)
    for transaction in (old, live):
        await conn.execute(
            "INSERT INTO current_transactions "
            "VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)",
            transaction,
            ledger,
            "subscription",
            subscription,
            "Synthetic payment",
            now,
            date.today(),
            46.54,
            "HKD",
            uuid4(),
            "subscription_charge",
        )
    await conn.execute(
        "INSERT INTO automation_event_outbox VALUES($1,$2,$3,$4)",
        ledger,
        owner,
        "notification.recurring_posted",
        live,
    )

    class ScopedConnection:
        def transaction(self):
            return conn.transaction()

        async def execute(self, sql, *args):
            return await conn.execute(sql.replace("memory.", f"{schema}."), *args)

        async def fetch(self, sql, *args):
            return await conn.fetch(sql.replace("memory.", f"{schema}."), *args)

        async def fetchval(self, sql, *args):
            return await conn.fetchval(sql.replace("memory.", f"{schema}."), *args)

    @asynccontextmanager
    async def connection():
        yield ScopedConnection()

    runtime = SimpleNamespace(_connection=connection)
    engine = create_async_engine(
        dsn.replace("postgresql://", "postgresql+asyncpg://"),
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )
    factory = async_sessionmaker(engine)

    @asynccontextmanager
    async def session_scope():
        async with factory() as session:
            yield session

    monkeypatch.setattr("vestry.ledger.db.session_scope", session_scope)
    event = NotificationEvent(
        event_key=f"subscription:posted:{live}",
        category="subscription",
        source_id=subscription,
        title="Synthetic payment",
        body="Payment",
        href=f"/transactions?transaction_id={live}",
        occurred_at=now,
        payment_amount=46.54,
        payment_currency="HKD",
        payment_date=date.today(),
    )
    store = NotificationStore(runtime)
    try:
        await conn.execute(
            "INSERT INTO notification_source_cursors "
            "VALUES($1,'history-v2:memory','done')",
            owner,
        )
        if live_first:
            await store.publish(owner, event)
        with ledger_owner_scope(owner):
            await sync_history(runtime, owner, None)
        await store.publish(owner, event)
        page = await store.list_page(owner)
        assert page.unread_count == 1
        assert len(page.items) == 2
        live_item = next(
            item for item in page.items if item.event_key == event.event_key
        )
        assert live_item.read_at is None
        assert (
            next(
                item for item in page.items if item.event_key != event.event_key
            ).read_at
            is not None
        )
        await store.mark_read(owner, [live_item.id])
        await conn.execute(
            "DELETE FROM notification_source_cursors "
            "WHERE user_id=$1 AND source='history-v2:recurring'",
            owner,
        )
        with ledger_owner_scope(owner):
            await sync_history(runtime, owner, None)
        await store.publish(owner, event)
        assert (await store.list_page(owner)).unread_count == 0
        assert not (await store.list_page("another-owner")).items
    finally:
        await engine.dispose()
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()
