from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient

from vestry.automation.service import AutomationService
from vestry.automation.triggers import schedule_trigger
from vestry.automation.updates import (
    AutomationProjectionChanged,
    AutomationUpdateBus,
    AutomationUpdateTransportError,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.routers import automations as automations_router

USER_ID = "00000000-0000-0000-0000-000000000101"
AUTOMATION_ID = UUID("00000000-0000-0000-0000-000000000102")


async def _create_automation(store, *, user_id: str, now: datetime, name: str):
    service = AutomationService(store=store, clock=lambda: now)
    with ledger_owner_scope(user_id):
        return await service.create_automation(
            user_id=user_id,
            name=name,
            instruction="Prepare an update.",
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
        )


async def test_postgres_bus_fans_out_only_after_notify(automation_db) -> None:
    memory, store, user_id = automation_db
    bus = AutomationUpdateBus(connection_factory=memory.notification_connection)
    now = datetime(2026, 8, 14, 12, 0, tzinfo=UTC)

    async with bus.subscribe(user_id=user_id) as subscription:
        automation = await _create_automation(
            store,
            user_id=user_id,
            now=now,
            name="Projection fanout",
        )
        received = await bus.receive(subscription, timeout=1)

    assert received is not None
    assert received.automation_id == automation.id
    assert received.updated_at == now


async def test_postgres_notification_endpoint_passes_session_capability_probe(
    automation_db,
) -> None:
    memory, _store, _user_id = automation_db
    bus = AutomationUpdateBus(connection_factory=memory.notification_connection)

    await bus.verify_transport(timeout=1)


async def test_postgres_bus_listens_outside_request_tenant_transaction(
    automation_db,
) -> None:
    memory, store, user_id = automation_db
    bus = AutomationUpdateBus(connection_factory=memory.notification_connection)
    now = datetime(2026, 8, 14, 12, 0, tzinfo=UTC)

    with ledger_owner_scope(user_id):
        async with bus.subscribe(user_id=user_id) as subscription:
            automation = await _create_automation(
                store,
                user_id=user_id,
                now=now,
                name="Tenant transaction isolation",
            )
            received = await bus.receive(subscription, timeout=1)

    assert received is not None
    assert received.automation_id == automation.id


async def test_last_unsubscribe_cannot_stop_listener_for_new_subscriber(
    automation_db,
) -> None:
    memory, store, user_id = automation_db
    bus = AutomationUpdateBus(connection_factory=memory.notification_connection)
    first_scope = bus.subscribe(user_id=user_id)
    await first_scope.__aenter__()

    await bus._listener_lock.acquire()
    try:
        exit_first = asyncio.create_task(first_scope.__aexit__(None, None, None))
        await asyncio.sleep(0)
        second_scope = bus.subscribe(user_id=user_id)
        enter_second = asyncio.create_task(second_scope.__aenter__())
        await asyncio.sleep(0)
    finally:
        bus._listener_lock.release()

    await exit_first
    second_subscription = await enter_second
    try:
        automation = await _create_automation(
            store,
            user_id=user_id,
            now=datetime(2026, 8, 14, 12, 0, tzinfo=UTC),
            name="Listener handoff",
        )
        received = await bus.receive(second_subscription, timeout=1)
    finally:
        await second_scope.__aexit__(None, None, None)

    assert received is not None
    assert received.automation_id == automation.id


class _ScriptedUpdateBus:
    def __init__(self) -> None:
        self.user_ids: list[str] = []
        self.receive_count = 0

    async def set_online(self, _subscription, *, user_id: str, online: bool):
        assert user_id == USER_ID
        assert isinstance(online, bool)

    @asynccontextmanager
    async def subscribe(self, *, user_id: str) -> AsyncIterator[object]:
        self.user_ids.append(user_id)
        yield object()

    async def receive(self, _subscription: object, *, timeout: float):
        self.receive_count += 1
        if self.receive_count == 1:
            return AutomationProjectionChanged(
                automation_id=AUTOMATION_ID,
                updated_at=datetime(2026, 8, 14, 12, 0, tzinfo=UTC),
            )
        await asyncio.sleep(min(timeout, 0.01))
        return None


@pytest.mark.parametrize("failure_phase", ["subscribe", "receive"])
@pytest.mark.parametrize("close_error", [None, OSError, RuntimeError])
async def test_transport_failure_closes_socket_for_reconnect(
    monkeypatch, failure_phase: str, close_error: type[Exception] | None
) -> None:
    class FailingUpdateBus:
        async def set_online(self, _subscription, **_kwargs):
            pass

        @asynccontextmanager
        async def subscribe(self, *, user_id: str) -> AsyncIterator[object]:
            assert user_id == USER_ID
            if failure_phase == "subscribe":
                raise AutomationUpdateTransportError("Private database failure")
            yield object()

        async def receive(self, _subscription: object, *, timeout: float):
            assert timeout > 0
            raise AutomationUpdateTransportError("Private database failure")

    async def authorize(_websocket, *, access_token):
        assert access_token is None
        return True, USER_ID

    monkeypatch.setattr(automations_router, "authorize_ws", authorize)
    monkeypatch.setattr(automations_router, "ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        automations_router, "get_automation_update_bus", FailingUpdateBus
    )
    incoming = iter(
        [
            {"type": "websocket.connect"},
            {
                "type": "websocket.receive",
                "text": json.dumps({"type": "automation_updates_subscribe"}),
            },
        ]
    )
    outgoing = []

    async def receive():
        try:
            return next(incoming)
        except StopIteration:
            await asyncio.Event().wait()

    async def send(message):
        outgoing.append(message)
        if message["type"] == "websocket.close" and close_error is not None:
            raise close_error("Socket already disconnected")

    websocket = WebSocket(
        {"type": "websocket", "headers": [], "subprotocols": ["vestry.v2"]},
        receive=receive,
        send=send,
    )
    await automations_router.automation_updates_ws(websocket)

    assert outgoing[-1]["type"] == "websocket.close"
    assert outgoing[-1]["code"] == 1011
    assert "Private database failure" not in json.dumps(outgoing)


def test_user_subscription_receives_typed_projection_update(monkeypatch) -> None:
    bus = _ScriptedUpdateBus()

    async def authorize(_websocket, *, access_token):
        assert access_token == "valid-token"
        return True, USER_ID

    monkeypatch.setattr(automations_router, "authorize_ws", authorize)
    monkeypatch.setattr(automations_router, "ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        automations_router,
        "get_automation_update_bus",
        lambda: bus,
    )
    app = FastAPI()
    app.include_router(automations_router.updates_router)

    with TestClient(app).websocket_connect(
        "/automations/ws",
        subprotocols=["vestry.v2"],
    ) as websocket:
        websocket.send_json(
            {
                "schema_version": 1,
                "type": "automation_updates_subscribe",
                "access_token": "valid-token",
            }
        )

        assert websocket.receive_json() == {
            "schema_version": 1,
            "event": "automation_updates_ready",
        }
        assert websocket.receive_json() == {
            "schema_version": 1,
            "event": "automation_projection_changed",
            "automation_id": str(AUTOMATION_ID),
            "updated_at": "2026-08-14T12:00:00Z",
        }

    assert bus.user_ids == [USER_ID]
