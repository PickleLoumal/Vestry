from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.automation.chat_bridge import (
    build_automation_event_listener,
    build_automation_heartbeat,
)
from vestry.automation.scheduler import AutomationDispatchRequest
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.session_actor import SessionManager


@pytest.mark.asyncio
async def test_persisted_permission_event_updates_automation_lifecycle() -> None:
    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(),
        touch_attempt=AsyncMock(),
    )
    listener = build_automation_event_listener(service)
    record = ChatRunEventRecord(
        global_seq=4,
        run_id="automation-attempt:attempt-1",
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=3,
        item_kind="emitted_event",
        event={
            "event": "tool_permission_request",
            "reason": "Approval is required for this ledger write.",
        },
        created_at=datetime(2026, 7, 10, tzinfo=UTC),
    )

    await listener(record)

    service.handle_chat_runtime_event.assert_awaited_once_with(
        chat_run_id=record.run_id,
        event_type="tool_permission_request",
        error="Approval is required for this ledger write.",
    )


@pytest.mark.asyncio
async def test_dream_tool_error_fails_automation_before_chat_completion() -> None:
    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(),
        touch_attempt=AsyncMock(),
    )
    listener = build_automation_event_listener(service)
    record = ChatRunEventRecord(
        global_seq=5,
        run_id="automation-attempt:attempt-1",
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=4,
        item_kind="emitted_event",
        event={
            "event": "tool_result",
            "tool_name": "memory_dream_consolidate",
            "status": "error",
            "summary": "Internal provider details that must not be persisted here.",
        },
        created_at=datetime(2026, 7, 10, tzinfo=UTC),
    )

    await listener(record)

    service.handle_chat_runtime_event.assert_awaited_once_with(
        chat_run_id=record.run_id,
        event_type="run_failed",
        error="Dream consolidation failed",
    )
    service.touch_attempt.assert_not_awaited()


@pytest.mark.asyncio
async def test_normal_chat_event_does_not_touch_automation_store() -> None:
    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(),
        touch_attempt=AsyncMock(),
    )
    listener = build_automation_event_listener(service)
    record = ChatRunEventRecord(
        global_seq=1,
        run_id="normal-chat-run",
        session_id="session-1",
        user_id="tenant-1",
        seq=0,
        item_kind="emitted_event",
        event={"event": "run_completed"},
        created_at=datetime(2026, 7, 10, tzinfo=UTC),
    )

    await listener(record)

    service.handle_chat_runtime_event.assert_not_awaited()
    service.touch_attempt.assert_not_awaited()


@pytest.mark.asyncio
async def test_persisted_automation_activity_renews_the_attempt_lease() -> None:
    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(),
        touch_attempt=AsyncMock(return_value=True),
    )
    now = datetime(2026, 7, 10, 0, 2, tzinfo=UTC)
    listener = build_automation_event_listener(
        service,
        clock=lambda: now,
        lease_duration=timedelta(minutes=5),
    )
    record = ChatRunEventRecord(
        global_seq=2,
        run_id="automation-attempt:attempt-1",
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=1,
        item_kind="emitted_event",
        event={"event": "reasoning_delta", "delta": "Working"},
        created_at=now,
    )

    await listener(record)

    service.touch_attempt.assert_awaited_once_with(
        chat_run_id=record.run_id,
        now=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    service.handle_chat_runtime_event.assert_not_awaited()


@pytest.mark.asyncio
async def test_automation_heartbeat_callback_touches_the_owner_scoped_attempt() -> None:
    now = datetime(2026, 7, 10, 0, 3, tzinfo=UTC)
    service = SimpleNamespace(touch_attempt=AsyncMock(return_value=True))
    heartbeat = build_automation_heartbeat(
        service,
        clock=lambda: now,
        lease_duration=timedelta(minutes=5),
    )

    alive = await heartbeat(
        chat_run_id="automation-attempt:attempt-1",
        user_id="tenant-1",
    )

    assert alive is True
    service.touch_attempt.assert_awaited_once_with(
        chat_run_id="automation-attempt:attempt-1",
        now=now,
        lease_expires_at=now + timedelta(minutes=5),
    )


@pytest.mark.asyncio
async def test_session_manager_translates_dispatch_request_into_background_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    submitted = []
    actor = SimpleNamespace(submit=submitted.append)
    manager = SessionManager(
        chat_service=SimpleNamespace(),  # type: ignore[arg-type]
        event_store=SimpleNamespace(),  # type: ignore[arg-type]
    )
    monkeypatch.setattr(manager, "get_or_create", AsyncMock(return_value=actor))
    automation_id = uuid4()
    automation_run_id = uuid4()
    attempt_id = uuid4()
    request = AutomationDispatchRequest(
        automation_id=automation_id,
        automation_run_id=automation_run_id,
        attempt_id=attempt_id,
        chat_run_id=f"automation-attempt:{attempt_id}",
        session_id=f"automation:{automation_id}",
        user_id="tenant-1",
        instruction="Run Dream once.",
        provider="gemini",
        model="gemini-test",
        options={"thinking": True},
        web_search=False,
        skill_ids=("dream-profile",),
        enabled_tool_names=("memory_dream_consolidate",),
        grant_snapshot=(
            {
                "tool_name": "memory_dream_consolidate",
                "scope": {"user_id": "tenant-1"},
            },
        ),
        trigger="scheduled",  # type: ignore[arg-type]
        scheduled_for=datetime(2026, 7, 10, 19, 0, tzinfo=UTC),
    )

    accepted = await manager.dispatch_automation_turn(request)

    assert accepted is True
    op = submitted[0]
    assert op.run_id == request.chat_run_id
    assert op.queue_if_busy is True
    assert op.surface == "automation.scheduled"
    assert op.runtime_metadata["automation_run_id"] == str(automation_run_id)
    assert op.runtime_metadata["automation_grants"] == list(request.grant_snapshot)


@pytest.mark.asyncio
async def test_session_manager_renews_claim_while_automation_turn_is_queued(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    submitted = []
    actor = SimpleNamespace(submit=submitted.append)
    heartbeat = AsyncMock(side_effect=[True, False])
    manager = SessionManager(
        chat_service=SimpleNamespace(),  # type: ignore[arg-type]
        event_store=SimpleNamespace(),  # type: ignore[arg-type]
    )
    manager.set_automation_heartbeat(heartbeat, interval_seconds=0.001)
    monkeypatch.setattr(manager, "get_or_create", AsyncMock(return_value=actor))
    automation_id = uuid4()
    attempt_id = uuid4()
    request = AutomationDispatchRequest(
        automation_id=automation_id,
        automation_run_id=uuid4(),
        attempt_id=attempt_id,
        chat_run_id=f"automation-attempt:{attempt_id}",
        session_id=f"automation:{automation_id}",
        user_id="tenant-1",
        instruction="Run a scheduled review.",
        provider="xai",
        model="grok-test",
        options={},
        web_search=False,
        skill_ids=(),
        enabled_tool_names=(),
        grant_snapshot=(),
        trigger="scheduled",  # type: ignore[arg-type]
        scheduled_for=datetime(2026, 7, 10, 19, 0, tzinfo=UTC),
    )

    assert await manager.dispatch_automation_turn(request) is True
    for _ in range(50):
        if heartbeat.await_count >= 2:
            break
        await asyncio.sleep(0.002)

    assert heartbeat.await_count == 2
    heartbeat.assert_awaited_with(
        chat_run_id=request.chat_run_id,
        user_id=request.user_id,
    )
    assert request.chat_run_id not in manager._automation_heartbeat_tasks


@pytest.mark.asyncio
async def test_heartbeat_replays_persisted_terminal_before_stopping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    terminal = ChatRunEventRecord(
        global_seq=9,
        run_id="automation-attempt:terminal-1",
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=8,
        item_kind="emitted_event",
        event={"event": "run_completed"},
        created_at=datetime(2026, 7, 10, 0, 4, tzinfo=UTC),
    )
    event_store = SimpleNamespace(list_events=AsyncMock(return_value=[terminal]))
    lifecycle_listener = AsyncMock()
    heartbeat = AsyncMock(return_value=True)
    actor = SimpleNamespace(submit=lambda _op: None)
    manager = SessionManager(
        chat_service=SimpleNamespace(),  # type: ignore[arg-type]
        event_store=event_store,  # type: ignore[arg-type]
        event_listener=lifecycle_listener,
        automation_heartbeat=heartbeat,
        automation_heartbeat_interval_seconds=0.001,
    )
    monkeypatch.setattr(manager, "get_or_create", AsyncMock(return_value=actor))
    automation_id = uuid4()
    request = AutomationDispatchRequest(
        automation_id=automation_id,
        automation_run_id=uuid4(),
        attempt_id=uuid4(),
        chat_run_id=terminal.run_id,
        session_id=terminal.session_id,
        user_id=terminal.user_id or "tenant-1",
        instruction="Run a review.",
        provider="xai",
        model="grok-test",
        options={},
        web_search=False,
        skill_ids=(),
        enabled_tool_names=(),
        grant_snapshot=(),
        trigger="scheduled",  # type: ignore[arg-type]
        scheduled_for=None,
    )

    await manager.dispatch_automation_turn(request)
    for _ in range(50):
        if lifecycle_listener.await_count:
            break
        await asyncio.sleep(0.002)

    lifecycle_listener.assert_awaited_once_with(terminal)
    heartbeat.assert_not_awaited()
    assert request.chat_run_id not in manager._automation_heartbeat_tasks


@pytest.mark.asyncio
async def test_heartbeat_replays_permission_after_initial_projection_failure() -> None:
    permission = ChatRunEventRecord(
        global_seq=7,
        run_id="automation-attempt:permission-retry",
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=6,
        item_kind="emitted_event",
        event={
            "event": "tool_permission_request",
            "call_id": "call-1",
            "tool_name": "propose_transaction",
            "reason": "Approval required",
        },
        created_at=datetime(2026, 7, 10, 0, 5, tzinfo=UTC),
    )
    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(
            side_effect=[RuntimeError("transient projection failure"), None]
        ),
        touch_attempt=AsyncMock(),
    )
    listener = build_automation_event_listener(service)
    with pytest.raises(RuntimeError, match="transient projection failure"):
        await listener(permission)

    heartbeat = AsyncMock(return_value=True)
    manager = SessionManager(
        chat_service=SimpleNamespace(),  # type: ignore[arg-type]
        event_store=SimpleNamespace(list_events=AsyncMock(return_value=[permission])),  # type: ignore[arg-type]
        event_listener=listener,
        automation_heartbeat=heartbeat,
        automation_heartbeat_interval_seconds=0.001,
    )

    await asyncio.wait_for(
        manager._automation_heartbeat_loop(
            chat_run_id=permission.run_id,
            user_id=permission.user_id or "tenant-1",
        ),
        timeout=0.1,
    )

    assert service.handle_chat_runtime_event.await_count == 2
    service.handle_chat_runtime_event.assert_awaited_with(
        chat_run_id=permission.run_id,
        event_type="tool_permission_request",
        error="Approval required",
    )
    heartbeat.assert_awaited_once()


@pytest.mark.asyncio
async def test_dream_failure_projection_blocks_completion_until_ordered_replay(
) -> None:
    dream_error = ChatRunEventRecord(
        global_seq=10,
        run_id="automation-attempt:dream-retry",
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=9,
        item_kind="emitted_event",
        event={
            "event": "tool_result",
            "tool_name": "memory_dream_consolidate",
            "status": "error",
            "summary": "private provider detail",
        },
        created_at=datetime(2026, 7, 10, 0, 6, tzinfo=UTC),
    )
    completed = ChatRunEventRecord(
        global_seq=11,
        run_id=dream_error.run_id,
        session_id=dream_error.session_id,
        user_id=dream_error.user_id,
        seq=10,
        item_kind="emitted_event",
        event={"event": "run_completed"},
        created_at=datetime(2026, 7, 10, 0, 6, 1, tzinfo=UTC),
    )

    class _LifecycleService:
        def __init__(self) -> None:
            self.status = "running"
            self.fail_once = True
            self.events: list[str] = []

        async def touch_attempt(self, **_kwargs: object) -> bool:
            return self.status == "running"

        async def handle_chat_runtime_event(
            self,
            *,
            chat_run_id: str,
            event_type: str,
            error: str | None = None,
        ) -> None:
            del chat_run_id, error
            self.events.append(event_type)
            if event_type == "run_failed" and self.fail_once:
                self.fail_once = False
                raise RuntimeError("transient projection failure")
            if event_type == "run_failed" and self.status == "running":
                self.status = "failed"
            elif event_type == "run_completed" and self.status == "running":
                self.status = "succeeded"

    service = _LifecycleService()
    listener = build_automation_event_listener(service)
    with pytest.raises(RuntimeError, match="transient projection failure"):
        await listener(dream_error)
    # The bridge must not project a later completion past the failed earlier
    # lifecycle record; SessionActor persists/broadcasts it and heartbeat
    # performs the ordered retry.
    with pytest.raises(RuntimeError, match="earlier event"):
        await listener(completed)
    assert service.status == "running"

    manager = SessionManager(
        chat_service=SimpleNamespace(),  # type: ignore[arg-type]
        event_store=SimpleNamespace(
            list_events=AsyncMock(return_value=[dream_error, completed])
        ),  # type: ignore[arg-type]
        event_listener=listener,
        automation_heartbeat=service.touch_attempt,
        automation_heartbeat_interval_seconds=0.001,
    )
    await asyncio.wait_for(
        manager._automation_heartbeat_loop(
            chat_run_id=dream_error.run_id,
            user_id=dream_error.user_id or "tenant-1",
        ),
        timeout=0.1,
    )

    assert service.events == ["run_failed", "run_failed", "run_completed"]
    assert service.status == "failed"
