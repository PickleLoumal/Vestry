from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vestry.imports.contracts import (
    CsvReviewResolutionRun,
    CsvReviewResolutionRunStatus,
)
from vestry.imports.review_resolution_events import (
    CSV_REVIEW_RESOLUTION_TRANSPORT_CONTRACT_VERSION,
    RESOLUTION_LEASE_SIGNAL_EVENT,
    CsvReviewResolutionTransportError,
)
from vestry.presentation.routers import csv_imports as csv_imports_router

RUN_ID = UUID("00000000-0000-0000-0000-000000000811")
SESSION_ID = UUID("00000000-0000-0000-0000-000000000812")
ROW_ID = UUID("00000000-0000-0000-0000-000000000813")
OWNER_USER_ID = "00000000-0000-0000-0000-000000000814"
WS_PATH = f"/imports/{SESSION_ID}/review-resolution-runs/{RUN_ID}/ws"
_WAIT_FOR_DISCONNECT = object()
_WAIT_FOR_RECEIVE_TIMEOUT = object()


def _run(
    *,
    status: CsvReviewResolutionRunStatus = CsvReviewResolutionRunStatus.WORKING,
    row_status: str = "working",
    lease_expires_at: datetime | None = None,
) -> CsvReviewResolutionRun:
    now = datetime.now(UTC)
    return CsvReviewResolutionRun(
        id=RUN_ID,
        session_id=SESSION_ID,
        owner_user_id=OWNER_USER_ID,
        base_session_version=3,
        selected_row_ids=(ROW_ID,),
        status=status,
        provider="deepseek",
        model="deepseek-chat",
        provider_mode="responses",
        prompt_version="csv-review-v1",
        stage="model",
        row_statuses={str(ROW_ID): row_status},
        resolution_status_counts={
            "unprocessed": 0,
            "resolved": 0,
            "applied": 0,
            "needs_user": 0,
            "failed": 0,
        },
        token_usage={},
        task_id=str(RUN_ID),
        error=None,
        created_at=now,
        updated_at=now,
        items=(),
        selection_hash="selection-hash",
        lease_owner=(
            "delivery-1"
            if status is CsvReviewResolutionRunStatus.WORKING
            else None
        ),
        lease_expires_at=(
            lease_expires_at
            if lease_expires_at is not None
            else now + timedelta(minutes=2)
        ),
        heartbeat_at=now,
    )


class RecordingService:
    def __init__(self, run: CsvReviewResolutionRun | None) -> None:
        self.run = run
        self.read_count = 0

    async def get_review_resolution(self, **_kwargs):
        self.read_count += 1
        return self.run


class ScriptedEventBus:
    def __init__(
        self,
        events: list[
            dict[str, object] | CsvReviewResolutionTransportError | object | None
        ],
    ) -> None:
        self.events = list(events)
        self.subscribed_run_ids: list[UUID] = []
        self.receive_count = 0

    @asynccontextmanager
    async def subscribe(self, run_id: UUID) -> AsyncIterator[object]:
        self.subscribed_run_ids.append(run_id)
        yield SimpleNamespace()

    async def receive(
        self,
        _subscription: object,
        *,
        timeout: float = 1.0,
    ) -> dict[str, object] | None:
        self.receive_count += 1
        if not self.events:
            raise AssertionError("WebSocket read beyond the scripted event stream")
        event = self.events.pop(0)
        if event is _WAIT_FOR_DISCONNECT:
            await asyncio.Event().wait()
            raise AssertionError("A cancelled event-bus receive resumed")
        if event is _WAIT_FOR_RECEIVE_TIMEOUT:
            await asyncio.sleep(timeout)
            return None
        if isinstance(event, CsvReviewResolutionTransportError):
            raise event
        assert event is None or isinstance(event, dict)
        return event


def _app(
    monkeypatch: pytest.MonkeyPatch,
    *,
    service: RecordingService,
    event_bus: ScriptedEventBus,
    authorized: bool = True,
) -> FastAPI:
    async def authorize(_websocket, *, access_token):
        assert access_token in {None, "valid-token"}
        return (authorized, OWNER_USER_ID if authorized else "")

    monkeypatch.setattr(csv_imports_router, "authorize_ws", authorize)
    monkeypatch.setattr(csv_imports_router, "ws_origin_allowed", lambda _ws: True)
    monkeypatch.setattr(
        csv_imports_router,
        "get_csv_import_service",
        lambda: service,
    )
    monkeypatch.setattr(
        csv_imports_router,
        "get_csv_review_resolution_event_bus",
        lambda: event_bus,
    )
    app = FastAPI()
    app.include_router(csv_imports_router.router)
    return app


def _resolution_result(*, status: str = "ready") -> dict[str, object]:
    return {
        "event": "resolution_result",
        "contract_version": "csv-review-action-v1",
        "run_id": str(RUN_ID),
        "session_id": str(SESSION_ID),
        "affected_row_ids": [str(ROW_ID)],
        "row_statuses": {str(ROW_ID): status},
        "items": [],
        "resolution_status_counts": {
            "unprocessed": 0,
            "resolved": 1 if status == "ready" else 0,
            "applied": 0,
            "needs_user": 1 if status == "needs_user" else 0,
            "failed": 1 if status == "failed" else 0,
        },
        "persisted_at": "2026-08-04T10:00:01+00:00",
        "published_at": "2026-08-04T10:00:01.010000+00:00",
    }


def _lease_signal(*, lease_expires_at: datetime) -> dict[str, object]:
    return {
        "event": RESOLUTION_LEASE_SIGNAL_EVENT,
        "contract_version": CSV_REVIEW_RESOLUTION_TRANSPORT_CONTRACT_VERSION,
        "run_id": str(RUN_ID),
        "session_id": str(SESSION_ID),
        "lease_expires_at": lease_expires_at.isoformat(),
        "published_at": datetime.now(UTC).isoformat(),
    }


@pytest.mark.parametrize("terminal_status", ["ready", "needs_user", "failed"])
def test_websocket_sends_one_snapshot_then_only_resolution_results(
    monkeypatch: pytest.MonkeyPatch,
    terminal_status: str,
) -> None:
    service = RecordingService(_run())
    event_bus = ScriptedEventBus(
        [None, _resolution_result(status=terminal_status)]
    )
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe", "access_token": "valid-token"})

        snapshot = websocket.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["run"]["id"] == str(RUN_ID)

        result = websocket.receive_json()
        assert result == {
            "type": "event",
            "data": _resolution_result(status=terminal_status),
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 1000
    assert service.read_count == 1
    assert event_bus.subscribed_run_ids == [RUN_ID]
    assert event_bus.receive_count == 2


def test_websocket_reconnect_restores_the_same_durable_snapshot_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(_run())
    event_bus = ScriptedEventBus([_WAIT_FOR_DISCONNECT])
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app) as client:
        with client.websocket_connect(
            WS_PATH,
            subprotocols=["vestry.v1"],
        ) as websocket:
            websocket.send_json({"op": "subscribe"})
            first = websocket.receive_json()
            assert first["type"] == "snapshot"
            assert first["run"]["row_statuses"] == {str(ROW_ID): "working"}

        service.run = _run(
            status=CsvReviewResolutionRunStatus.READY,
            row_status="ready",
        )
        with client.websocket_connect(
            WS_PATH,
            subprotocols=["vestry.v1"],
        ) as restored:
            restored.send_json({"op": "subscribe"})
            snapshot = restored.receive_json()
            assert snapshot["type"] == "snapshot"
            assert snapshot["run"]["row_statuses"] == {str(ROW_ID): "ready"}
            with pytest.raises(WebSocketDisconnect) as closed:
                restored.receive_json()

    assert closed.value.code == 1000
    assert service.read_count == 2


def test_websocket_rejects_deleted_event_contracts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(_run())
    event_bus = ScriptedEventBus(
        [
            {
                "event": "legacy_event",
                "run_id": str(RUN_ID),
                "session_id": str(SESSION_ID),
            }
        ]
    )
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe"})
        assert websocket.receive_json()["type"] == "snapshot"
        assert websocket.receive_json() == {
            "type": "error",
            "code": "resolution_transport_contract_error",
            "detail": "CSV review resolution transport emitted an unsupported event",
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 4402
    assert (
        closed.value.reason
        == "CSV review resolution transport emitted an unsupported event"
    )
    assert service.read_count == 1


def test_websocket_surfaces_event_transport_failure_as_a_transient_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(_run())
    event_bus = ScriptedEventBus(
        [CsvReviewResolutionTransportError("Redis receive timed out")]
    )
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe"})
        assert websocket.receive_json()["type"] == "snapshot"
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 1011
    assert closed.value.reason == "CSV review resolution transport is unavailable"
    assert service.read_count == 1


def test_websocket_consumes_lease_signals_without_forwarding_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial_expiry = datetime.now(UTC) + timedelta(minutes=1)
    renewed_expiry = initial_expiry + timedelta(minutes=1)
    observed_deadlines: list[datetime | None] = []

    def lease_seconds_remaining(deadline: datetime | None) -> float:
        observed_deadlines.append(deadline)
        return 1.0

    service = RecordingService(_run(lease_expires_at=initial_expiry))
    event_bus = ScriptedEventBus(
        [
            _lease_signal(lease_expires_at=renewed_expiry),
            _WAIT_FOR_RECEIVE_TIMEOUT,
            _resolution_result(),
        ]
    )
    monkeypatch.setattr(
        csv_imports_router,
        "_MAX_RESOLUTION_EVENT_WAIT_SECONDS",
        0.001,
    )
    monkeypatch.setattr(
        csv_imports_router,
        "_resolution_lease_seconds_remaining",
        lease_seconds_remaining,
    )
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe"})
        assert websocket.receive_json()["type"] == "snapshot"
        assert websocket.receive_json() == {
            "type": "event",
            "data": _resolution_result(),
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 1000
    assert service.read_count == 1
    assert event_bus.receive_count == 3
    assert initial_expiry in observed_deadlines
    assert renewed_expiry in observed_deadlines


def test_websocket_fail_closes_at_the_durable_lease_deadline_without_polling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(
        _run(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    event_bus = ScriptedEventBus([])
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe"})
        assert websocket.receive_json()["type"] == "snapshot"
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 1011
    assert closed.value.reason == "CSV review resolution stream stalled"
    assert service.read_count == 1
    assert event_bus.receive_count == 0


def test_websocket_rejects_an_invalid_internal_lease_signal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(_run())
    invalid_signal = _lease_signal(
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=2)
    )
    invalid_signal["unexpected"] = True
    event_bus = ScriptedEventBus([invalid_signal])
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe"})
        assert websocket.receive_json()["type"] == "snapshot"
        assert websocket.receive_json() == {
            "type": "error",
            "code": "resolution_transport_contract_error",
            "detail": "CSV review resolution transport emitted an invalid lease signal",
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 4402
    assert service.read_count == 1


def test_websocket_protocol_error_is_terminal_and_explains_the_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(_run())
    event_bus = ScriptedEventBus([])
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "start"})
        assert websocket.receive_json() == {
            "type": "error",
            "code": "invalid_subscription",
            "detail": "First op must be 'subscribe'",
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 4400
    assert closed.value.reason == "First op must be 'subscribe'"
    assert service.read_count == 0


def test_websocket_auth_failure_is_terminal_and_explains_the_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(_run())
    event_bus = ScriptedEventBus([])
    app = _app(
        monkeypatch,
        service=service,
        event_bus=event_bus,
        authorized=False,
    )

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe"})
        assert websocket.receive_json() == {
            "type": "error",
            "code": "unauthorized",
            "detail": "Unauthorized",
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 4401
    assert closed.value.reason == "Unauthorized"
    assert service.read_count == 0


def test_websocket_origin_rejection_explains_the_pre_accept_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(_run())
    event_bus = ScriptedEventBus([])
    app = _app(monkeypatch, service=service, event_bus=event_bus)
    monkeypatch.setattr(csv_imports_router, "ws_origin_allowed", lambda _ws: False)

    with (
        pytest.raises(WebSocketDisconnect) as closed,
        TestClient(app).websocket_connect(
            WS_PATH,
            subprotocols=["vestry.v1"],
        ),
    ):
        pass

    assert closed.value.code == 4403
    assert closed.value.reason == "WebSocket origin is not allowed"
    assert service.read_count == 0


def test_websocket_missing_run_is_terminal_and_explains_the_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = RecordingService(None)
    event_bus = ScriptedEventBus([])
    app = _app(monkeypatch, service=service, event_bus=event_bus)

    with TestClient(app).websocket_connect(
        WS_PATH,
        subprotocols=["vestry.v1"],
    ) as websocket:
        websocket.send_json({"op": "subscribe"})
        assert websocket.receive_json() == {
            "type": "error",
            "code": "resolution_not_found",
            "detail": "AI review resolution not found",
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()

    assert closed.value.code == 4404
    assert closed.value.reason == "AI review resolution not found"
    assert service.read_count == 1
