"""Real PostgreSQL commit/reconnect boundaries for the shared app transport."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from tests.test_automation_updates_websocket import _create_automation
from vestry.notifications.store import NotificationEvent, NotificationStore
from vestry.runtime.app_updates import (
    AppUpdateBus,
    AppUpdateTransportError,
    NotificationProjectionChanged,
)


async def test_inbox_commit_rollback_deduplication_and_owner_isolation(automation_db):
    memory, _, owner = automation_db
    bus = AppUpdateBus(connection_factory=memory.notification_connection)
    store = NotificationStore(memory)
    event = NotificationEvent(
        event_key=f"test:{uuid4()}",
        category="memory",
        title="Published",
        body="Durable content",
        href="/memory",
        occurred_at=datetime.now(UTC),
    )
    async with (
        bus.subscribe(user_id=owner) as own,
        bus.subscribe(user_id="other") as other,
    ):
        async with memory._connection() as conn:
            tx = conn.transaction()
            await tx.start()
            await conn.execute(
                """INSERT INTO memory.notifications
                (user_id,event_key,category,severity,title,body,href)
                VALUES ($1,$2,'memory','info','Rolled back','','/memory')""",
                owner,
                event.event_key,
            )
            assert await bus.receive(own, timeout=0.05) is None
            await tx.rollback()
        assert (await store.list_page(owner)).unread_count == 0
        await store.publish(owner, event)
        assert isinstance(
            await bus.receive(own, timeout=1), NotificationProjectionChanged
        )
        assert await bus.receive(other, timeout=0.05) is None
        page = await store.list_page(owner)
        assert page.unread_count == 1
        await store.mark_read(owner, [page.items[0].id])
        assert isinstance(
            await bus.receive(own, timeout=1), NotificationProjectionChanged
        )
        await store.publish(owner, event)
        assert isinstance(
            await bus.receive(own, timeout=1), NotificationProjectionChanged
        )
        page = await store.list_page(owner)
        assert len(page.items) == 1 and page.unread_count == 0
        await store.update_state(
            owner, [page.items[0].id], {"deleted_at": datetime.now(UTC)}
        )
        assert isinstance(
            await bus.receive(own, timeout=1), NotificationProjectionChanged
        )
        assert not (await store.list_page(owner)).items


async def test_restored_run_completion_survives_no_subscriber_and_replay(automation_db):
    memory, automation_store, owner = automation_db
    task = await _create_automation(
        automation_store,
        user_id=owner,
        now=datetime.now(UTC),
        name="Restored task",
    )
    run_id = uuid4()
    async with memory._connection() as conn:
        await conn.execute(
            """INSERT INTO memory.automation_runs
            (id,automation_id,user_id,trigger,status,occurrence_key,instruction_snapshot)
            VALUES ($1,$2,$3,'scheduled','running','restored','Review')""",
            run_id,
            task.id,
            owner,
        )
        # Complete without a subscriber; reconnect reads the durable inbox.
        await conn.execute(
            """UPDATE memory.automation_runs SET status='succeeded', completed_at=NOW()
            WHERE id=$1""",
            run_id,
        )
    bus = AppUpdateBus(connection_factory=memory.notification_connection)
    store = NotificationStore(memory)
    async with bus.subscribe(user_id=owner):
        page = await store.list_page(owner)
        assert page.unread_count == 1
        assert page.items[0].event_key == f"automation:{run_id}:succeeded"
        await store.mark_read(owner, [page.items[0].id])
        async with memory._connection() as conn:
            await conn.execute(
                "UPDATE memory.automation_runs SET status='succeeded' WHERE id=$1",
                run_id,
            )
        page = await store.list_page(owner)
        assert len(page.items) == 1 and page.unread_count == 0


async def test_snooze_deadline_is_owner_scoped_and_excludes_deleted(automation_db):
    memory, _, owner = automation_db
    store = NotificationStore(memory)
    assert (await store.list_page(owner)).next_snooze_seconds is None
    async with memory._connection() as conn:
        await conn.execute(
            """INSERT INTO memory.notifications
            (user_id,event_key,category,severity,title,body,href,snoozed_until)
            VALUES ($1,'future','budget','info','Budget','','/budgeting',
                NOW()+INTERVAL '2 minutes')""",
            owner,
        )
    page = await store.list_page(owner)
    assert not page.items and page.unread_count == 0
    assert 0 < page.next_snooze_seconds <= 120
    assert (await store.list_page("other")).next_snooze_seconds is None
    async with memory._connection() as conn:
        await conn.execute(
            "UPDATE memory.notifications SET deleted_at=NOW() WHERE user_id=$1", owner
        )
    assert (await store.list_page(owner)).next_snooze_seconds is None


async def test_overflow_and_listener_loss_require_snapshot_reconnect():
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def unused():
        raise AssertionError("not used")
        yield

    bus = AppUpdateBus(connection_factory=unused)
    import asyncio

    queue = asyncio.Queue(maxsize=1)
    bus._subscribers["owner"] = {queue}
    payload = (
        '{"user_id":"owner","update":{"schema_version":1,'
        '"event":"notification_projection_changed"}}'
    )
    bus._on_notification(None, 0, "vestry_app_updates", payload)
    bus._on_notification(None, 0, "vestry_app_updates", payload)
    with pytest.raises(AppUpdateTransportError):
        await bus.receive(queue, timeout=0.1)
    bus._on_listener_terminated(None)
    with pytest.raises(AppUpdateTransportError):
        await bus.receive(queue, timeout=0.1)


@pytest.mark.parametrize(
    "category",
    ["automation", "memory", "subscription", "installment", "budget", "usage"],
)
async def test_every_inbox_source_uses_the_same_commit_signal(automation_db, category):
    memory, _, owner = automation_db
    bus = AppUpdateBus(connection_factory=memory.notification_connection)
    async with bus.subscribe(user_id=owner) as queue:
        await NotificationStore(memory).publish(
            owner,
            NotificationEvent(
                event_key=f"{category}:{uuid4()}",
                category=category,
                title="Update",
                body="Committed",
                href="/notifications",
                occurred_at=datetime.now(UTC),
            ),
        )
        assert isinstance(
            await bus.receive(queue, timeout=1), NotificationProjectionChanged
        )


async def test_real_postgres_to_websocket_to_rest_snapshot(automation_db, monkeypatch):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vestry.infrastructure.runtime_store.store import RuntimeStore
    from vestry.presentation.dependencies import get_current_user
    from vestry.presentation.routers import notifications, updates

    memory, _, owner = automation_db

    @asynccontextmanager
    async def lifespan(app):
        # TestClient owns a separate loop; use its own pool/listener.
        runtime = RuntimeStore(dsn=memory._dsn)
        bus = AppUpdateBus(connection_factory=runtime.notification_connection)
        app.state.runtime = runtime
        app.state.bus = bus
        try:
            yield
        finally:
            await bus.close()
            await runtime.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(updates.router)
    app.include_router(notifications.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(actor=owner)

    async def authorize(*_args, **_kwargs):
        return True, owner

    monkeypatch.setattr(updates, "authorize_ws", authorize)
    monkeypatch.setattr(updates, "ws_origin_allowed", lambda _: True)
    monkeypatch.setattr(updates, "get_app_update_bus", lambda: app.state.bus)
    monkeypatch.setattr(notifications, "get_runtime_store", lambda: app.state.runtime)

    @app.post("/test-publish")
    async def publish():
        await NotificationStore(app.state.runtime).publish(
            owner,
            NotificationEvent(
                event_key="test:wire",
                category="budget",
                title="Budget update",
                body="Ready",
                href="/budgeting",
                occurred_at=datetime.now(UTC),
            ),
        )
        return {"ok": True}

    with (
        TestClient(app) as client,
        client.websocket_connect("/updates/ws", subprotocols=["vestry.v2"]) as ws,
    ):
        ws.send_json({"type": "app_updates_subscribe", "schema_version": 1})
        assert ws.receive_json()["event"] == "app_updates_ready"
        assert client.get("/notifications").json()["unread_count"] == 0
        assert client.post("/test-publish").status_code == 200
        assert ws.receive_json()["event"] == "notification_projection_changed"
        snapshot = client.get("/notifications").json()
        assert snapshot["unread_count"] == 1
        assert snapshot["items"][0]["title"] == "Budget update"
