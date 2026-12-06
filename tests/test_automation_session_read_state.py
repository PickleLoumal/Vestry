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


def automation_run() -> AutomationRun:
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
        completed_at=NOW,
        created_at=NOW,
        updated_at=NOW,
        attempts=(attempt,),
    )


@pytest.fixture
def projections():
    store = AsyncMock()
    store.get_automation.return_value = Automation(
        id=AUTOMATION_ID,
        user_id="user-1",
        name="Daily review",
        instruction="Review",
        status=AutomationStatus.ACTIVE,
        triggers={},
        created_at=NOW,
        updated_at=NOW,
    )
    store.list_runs.return_value = [automation_run()]
    store.list_run_sessions.return_value = [(AUTOMATION_ID, SESSION_ID)]
    cursors = AsyncMock()
    service = AutomationService(store=store, session_read_store=cursors)
    return service, store, cursors


@pytest.mark.asyncio
@pytest.mark.parametrize("read_seq,expected", [(3, 1), (4, 0)])
async def test_detail_and_compact_counts_share_the_cursor(
    projections, read_seq, expected
):
    service, store, cursors = projections
    state = SessionReadState(SESSION_ID, read_seq, 4)
    cursors.get_states.return_value = {SESSION_ID: state}
    runs = await service.list_runs(user_id="user-1", automation_id=AUTOMATION_ID)
    store.list_runs.reset_mock()
    counts = await service.unread_counts(user_id="user-1")
    assert runs[0].read_state == state
    assert (
        sum(counts.values())
        == sum(run.read_state.is_unread for run in runs)
        == expected
    )
    assert counts == ({AUTOMATION_ID: 1} if expected else {})
    # Counting must not load result documents or complete attempt histories.
    store.list_runs.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_session_has_no_unreachable_unread_marker(projections):
    service, _, cursors = projections
    cursors.get_states.return_value = {}
    runs = await service.list_runs(user_id="user-1", automation_id=AUTOMATION_ID)
    assert runs[0].read_state is None
    assert await service.unread_counts(user_id="user-1") == {}


@pytest.mark.asyncio
async def test_lookup_failure_is_not_a_successful_read_projection(projections):
    service, _, cursors = projections
    cursors.get_states.side_effect = RuntimeError("database unavailable")
    with pytest.raises(RuntimeError, match="database unavailable"):
        await service.list_runs(user_id="user-1", automation_id=AUTOMATION_ID)
    with pytest.raises(RuntimeError, match="database unavailable"):
        await service.unread_counts(user_id="user-1")


@pytest.mark.asyncio
async def test_unread_old_attempt_does_not_override_the_current_attempt(projections):
    service, store, cursors = projections
    run = automation_run()
    previous = replace(run.attempts[0], session_id="previous-session")
    latest = replace(run.attempts[0], attempt_no=2)
    store.list_runs.return_value = [replace(run, attempts=(previous, latest))]
    cursors.get_states.return_value = {
        "previous-session": SessionReadState("previous-session", 0, 4),
        SESSION_ID: SessionReadState(SESSION_ID, 4, 4),
    }
    runs = await service.list_runs(user_id="user-1", automation_id=AUTOMATION_ID)
    assert not runs[0].read_state.is_unread
    assert await service.unread_counts(user_id="user-1") == {}
    cursors.get_states.assert_awaited_with([SESSION_ID], user_id="user-1")


@pytest.mark.asyncio
async def test_notification_run_lookup_passes_exact_id_to_store(projections):
    from uuid import uuid4

    service, store, cursors = projections
    cursors.get_states.return_value = {}
    run_id = uuid4()
    await service.list_runs(
        user_id="user-1", automation_id=AUTOMATION_ID, run_id=run_id
    )
    store.list_runs.assert_awaited_once_with(
        user_id="user-1", automation_id=AUTOMATION_ID, run_id=run_id
    )


async def test_overview_batches_owned_latest_results_and_uses_the_same_read_state(projections):
    service, store, cursors = projections
    owned = store.get_automation.return_value
    store.list_automations.return_value = [owned]
    store.list_overview_runs.return_value = [automation_run()]
    state = SessionReadState(SESSION_ID, 3, 4)
    cursors.get_states.return_value = {SESSION_ID: state}
    automations, runs = await service.read_overview(user_id="user-1")
    assert automations[0].id == owned.id
    assert runs[0].read_state == state
    store.list_overview_runs.assert_awaited_once_with(
        user_id="user-1", automation_ids=[AUTOMATION_ID]
    )
    store.list_runs.assert_not_awaited()
    store.get_automation.assert_not_awaited()
    cursors.get_states.assert_awaited_once_with([SESSION_ID], user_id="user-1")
