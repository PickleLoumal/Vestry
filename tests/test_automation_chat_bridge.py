from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
    AttributionRunSnapshot,
)
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.automation.chat_bridge import (
    build_automation_event_listener,
    build_automation_heartbeat,
)
from vestry.automation.publication import AutomationPublication
from vestry.automation.scheduler import AutomationDispatchRequest
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.contracts import RunCompletedEvent, RunOutput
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
async def test_persisted_terminal_projects_verified_result_before_completion() -> None:
    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(),
        touch_attempt=AsyncMock(),
    )
    listener = build_automation_event_listener(service)
    run_id = "automation-attempt:attempt-1"
    document = AnswerDocument.create(
        document_id="automation-document-1",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="# Weekly cash-flow outlook\n\nCash flow remains healthy.",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="automation-graph-1",
        run_id=run_id,
        session_id="automation:automation-1",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    publication_snapshot = AttributionRunSnapshot(
        run_id=run_id,
        session_id="automation:automation-1",
    )
    publication_title = AnswerAttributor.compile_model_draft(
        raw_markdown="Weekly cash-flow outlook",
        evidence=publication_snapshot,
        document_id=f"{run_id}:publication:title",
    )
    publication_summary = AnswerAttributor.compile_model_draft(
        raw_markdown="Cash flow remains healthy.",
        evidence=publication_snapshot,
        document_id=f"{run_id}:publication:summary",
    )
    publication = AutomationPublication.from_attributed_fields(
        title=publication_title,
        summary=publication_summary,
        verification_status="passed",
    )
    terminal = RunCompletedEvent(
        run_id=run_id,
        sequence=4,
        output=RunOutput(
            document=document,
            attribution=attribution,
            publication=publication,
        ),
        final_response_identity={
            "response_id": None,
            "item_id": f"{run_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )
    record = ChatRunEventRecord(
        global_seq=5,
        run_id=run_id,
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=4,
        item_kind="emitted_event",
        event=terminal.model_dump(mode="json"),
        created_at=datetime(2026, 7, 10, tzinfo=UTC),
    )

    await listener(record)

    call = service.handle_chat_runtime_event.await_args
    assert call.kwargs["chat_run_id"] == run_id
    assert call.kwargs["event_type"] == "run_completed"
    result = call.kwargs["result"]
    assert result.title == "Weekly cash-flow outlook"
    assert result.summary == "Cash flow remains healthy."
    assert result.publication_availability == "available"
    assert result.publication_verification_status == "passed"
    assert result.full_text == document.plain_text
    assert result.document_digest == document.digest


def test_run_output_rejects_publication_metadata_from_another_run() -> None:
    body_run_id = "automation-attempt:body"
    session_id = "automation:automation-1"
    document = AnswerDocument.create(
        document_id="automation-document-body",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="The complete report.",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="automation-graph-body",
        run_id=body_run_id,
        session_id=session_id,
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    other_snapshot = AttributionRunSnapshot(
        run_id="automation-attempt:other",
        session_id=session_id,
    )
    publication = AutomationPublication.from_attributed_fields(
        title=AnswerAttributor.compile_model_draft(
            raw_markdown="Another run's headline",
            evidence=other_snapshot,
            document_id="automation-attempt:other:publication:title",
        ),
        summary=AnswerAttributor.compile_model_draft(
            raw_markdown="Another run's summary.",
            evidence=other_snapshot,
            document_id="automation-attempt:other:publication:summary",
        ),
        verification_status="passed",
    )

    with pytest.raises(
        ValueError,
        match="publication metadata must belong to the answer run",
    ):
        RunOutput(
            document=document,
            attribution=attribution,
            publication=publication,
        )


@pytest.mark.asyncio
async def test_non_retryable_chat_failure_stays_terminal_for_its_attempt() -> None:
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
            "event": "run_failed",
            "error": {
                "code": "FINALIZE_FAILED",
                "message": "Answer finalization failed",
                "retryable": False,
            },
        },
        created_at=datetime(2026, 7, 10, tzinfo=UTC),
    )

    await listener(record)

    service.handle_chat_runtime_event.assert_awaited_once_with(
        chat_run_id=record.run_id,
        event_type="run_failed",
        error="Answer finalization failed",
        retryable=False,
    )


@pytest.mark.asyncio
async def test_retryable_checkpoint_corruption_failure_requeues_the_attempt() -> None:
    """A corrupt durable checkpoint abandons its frontier and fails the chat
    run with retryable=True; the bridge must forward that flag so the
    automation service schedules one brand-new attempt from admission."""

    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(),
        touch_attempt=AsyncMock(),
    )
    listener = build_automation_event_listener(service)
    record = ChatRunEventRecord(
        global_seq=6,
        run_id="automation-attempt:attempt-2",
        session_id="automation:automation-1",
        user_id="tenant-1",
        seq=5,
        item_kind="emitted_event",
        event={
            "event": "run_failed",
            "error": {
                "code": "SESSION_TURN_FAILED",
                "message": (
                    "The saved analysis state failed integrity validation. "
                    "The corrupted checkpoint was discarded and this run "
                    "will be retried from the beginning."
                ),
                "retryable": True,
            },
        },
        created_at=datetime(2026, 7, 10, tzinfo=UTC),
    )

    await listener(record)

    service.handle_chat_runtime_event.assert_awaited_once_with(
        chat_run_id=record.run_id,
        event_type="run_failed",
        error=(
            "The saved analysis state failed integrity validation. "
            "The corrupted checkpoint was discarded and this run "
            "will be retried from the beginning."
        ),
        retryable=True,
    )


@pytest.mark.asyncio
async def test_tool_error_is_activity_until_the_chat_reports_terminal_status() -> None:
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
            "tool_name": "dream_profile_commit",
            "status": "error",
            "summary": "Internal provider details that must not be persisted here.",
        },
        created_at=datetime(2026, 7, 10, tzinfo=UTC),
    )

    await listener(record)

    service.handle_chat_runtime_event.assert_not_awaited()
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
async def test_persisted_activity_leaves_lease_to_the_dedicated_heartbeat() -> None:
    service = SimpleNamespace(
        handle_chat_runtime_event=AsyncMock(),
        touch_attempt=AsyncMock(return_value=True),
    )
    now = datetime(2026, 7, 10, 0, 2, tzinfo=UTC)
    listener = build_automation_event_listener(service)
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

    service.touch_attempt.assert_not_awaited()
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
        coordinator=SimpleNamespace(),  # type: ignore[arg-type]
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
        enabled_tool_names=(
            "dream_profile_snapshot_read",
            "dream_profile_commit",
        ),
        grant_snapshot=(
            {
                "tool_name": "dream_profile_commit",
                "scope": {"user_id": "tenant-1"},
            },
        ),
        trigger_evidence=(
            EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Apple Store",
                display_value="HKD 999.00",
                locator="events[id=test].payload.reporting_amount",
                numeric_value=Decimal("999.00"),
                unit="currency",
                currency="HKD",
                scope="user_financial",
            ),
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
    assert (
        op.runtime_metadata["automation_trigger_evidence"][0]["numeric_value"]
        == "999.00"
    )
    assert "automation_trigger_facts" not in op.runtime_metadata


@pytest.mark.asyncio
async def test_session_manager_renews_claim_while_automation_turn_is_queued(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    submitted = []
    actor = SimpleNamespace(submit=submitted.append)
    heartbeat = AsyncMock(side_effect=[True, False])
    manager = SessionManager(
        coordinator=SimpleNamespace(),  # type: ignore[arg-type]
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
        coordinator=SimpleNamespace(),  # type: ignore[arg-type]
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
        coordinator=SimpleNamespace(),  # type: ignore[arg-type]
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
