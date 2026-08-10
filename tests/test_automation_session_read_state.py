from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from vestry.application.services.session_read_state import SessionReadState
from vestry.automation.models import (
    Automation,
    AutomationAttemptStatus,
    AutomationRun,
    AutomationRunAttempt,
    AutomationRunStatus,
    AutomationRunTrigger,
    AutomationStatus,
)
from vestry.automation.service import AutomationService

NOW = datetime(2026, 7, 17, 1, 0, tzinfo=timezone.utc)
RUN_ID = UUID("00000000-0000-0000-0000-000000000901")
AUTOMATION_ID = UUID("00000000-0000-0000-0000-000000000902")
ATTEMPT_ID = UUID("00000000-0000-0000-0000-000000000903")
SESSION_ID = "automation-attempt-session:test"


def automation_run(*, reviewed_at: datetime | None = None) -> AutomationRun:
    attempt = AutomationRunAttempt(
        id=ATTEMPT_ID,
        run_id=RUN_ID,
        user_id="user-1",
        attempt_no=1,
        chat_run_id="automation-attempt:test",
        session_id=SESSION_ID,
        status=AutomationAttemptStatus.SUCCEEDED,
        lease_owner="worker-1",
        lease_expires_at=NOW,
        heartbeat_at=NOW,
        completed_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    return AutomationRun(
        id=RUN_ID,
        automation_id=AUTOMATION_ID,
        user_id="user-1",
        trigger=AutomationRunTrigger.SCHEDULED,
        status=AutomationRunStatus.SUCCEEDED,
        occurrence_key="scheduled:test",
        scheduled_for=NOW,
        available_at=NOW,
        instruction_snapshot="Summarize my finances.",
        reviewed_at=reviewed_at,
        completed_at=NOW,
        created_at=NOW,
        updated_at=NOW,
        attempts=(attempt,),
    )


@pytest.mark.asyncio
async def test_automation_lists_use_the_session_cursor_as_the_read_source() -> None:
    run = automation_run(reviewed_at=NOW)
    store = AsyncMock()
    store.get_automation.return_value = Automation(
        id=AUTOMATION_ID,
        user_id="user-1",
        name="Daily review",
        instruction="Summarize my finances.",
        status=AutomationStatus.ACTIVE,
        triggers={},
        created_at=NOW,
        updated_at=NOW,
    )
    store.list_runs.return_value = [run]
    store.list_review_runs.return_value = [run]
    session_read_service = AsyncMock()
    session_read_service.get_states.return_value = {
        SESSION_ID: SessionReadState(
            session_id=SESSION_ID,
            last_read_global_seq=3,
            latest_attention_global_seq=4,
        )
    }
    service = AutomationService(
        store=store,
        clock=lambda: NOW,
        session_read_service=session_read_service,
    )

    detail_runs = await service.list_runs(
        user_id="user-1",
        automation_id=AUTOMATION_ID,
    )
    unread_runs = await service.list_review_runs(user_id="user-1")

    assert detail_runs[0].reviewed_at is None
    assert [candidate.id for candidate in unread_runs] == [RUN_ID]
    store.list_review_runs.assert_awaited_with(
        user_id="user-1",
        unread_only=False,
    )

    session_read_service.get_states.return_value = {
        SESSION_ID: SessionReadState(
            session_id=SESSION_ID,
            last_read_global_seq=4,
            latest_attention_global_seq=4,
        )
    }

    detail_runs = await service.list_runs(
        user_id="user-1",
        automation_id=AUTOMATION_ID,
    )
    unread_runs = await service.list_review_runs(user_id="user-1")

    assert detail_runs[0].reviewed_at is not None
    assert unread_runs == []


@pytest.mark.asyncio
async def test_marking_an_automation_run_read_advances_the_same_session_cursor(
) -> None:
    run = automation_run()
    store = AsyncMock()
    store.mark_run_reviewed.return_value = replace(run, reviewed_at=NOW)
    session_read_service = AsyncMock()
    read_state = SessionReadState(
        session_id=SESSION_ID,
        last_read_global_seq=4,
        latest_attention_global_seq=4,
    )
    session_read_service.get_state.return_value = read_state
    session_read_service.mark_read.return_value = read_state
    session_read_service.get_states.return_value = {SESSION_ID: read_state}
    service = AutomationService(
        store=store,
        clock=lambda: NOW,
        session_read_service=session_read_service,
    )

    reviewed = await service.mark_run_reviewed(
        user_id="user-1",
        run_id=RUN_ID,
    )

    session_read_service.mark_read.assert_awaited_once_with(
        session_id=SESSION_ID,
        user_id="user-1",
        through_global_seq=4,
    )
    assert reviewed.reviewed_at is not None


@pytest.mark.asyncio
async def test_unread_count_uses_the_canonical_session_cursor_source() -> None:
    store = AsyncMock()
    session_read_service = AsyncMock()
    session_read_service.count_unread_automation_sessions.return_value = 3
    service = AutomationService(
        store=store,
        clock=lambda: NOW,
        session_read_service=session_read_service,
    )

    count = await service.count_unread_review_runs(user_id="user-1")

    assert count == 3
    session_read_service.count_unread_automation_sessions.assert_awaited_once_with(
        user_id="user-1"
    )
    store.count_unread_review_runs.assert_not_awaited()
