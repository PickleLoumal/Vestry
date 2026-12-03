from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from vestry.attribution.contracts import AnswerDocument
from vestry.automation.memory_store import AutomationMemoryStore
from vestry.automation.output import build_automation_run_result
from vestry.automation.service import AutomationConflictError, AutomationService
from vestry.automation.session_identity import automation_attempt_session_id
from vestry.automation.triggers import schedule_trigger
from vestry.runtime.app_updates import AppUpdateBus


@pytest.mark.asyncio
async def test_successful_attempt_requires_and_appends_staged_memory(
    automation_db,
    tmp_path,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=UTC)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        memory_store=AutomationMemoryStore(root=tmp_path),
    )
    automation = await service.create_automation(
        user_id=user_id,
        name="Daily brief",
        instruction="Prepare the daily brief.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    await service.run_now(user_id=user_id, automation_id=automation.id)
    claimed = await service.claim_next_run(
        worker_id="worker",
        user_id=user_id,
        now=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    assert claimed is not None
    assert claimed.attempt.session_id == automation_attempt_session_id(
        automation_id=automation.id,
        run_id=claimed.run.id,
        attempt_no=1,
    )

    await service.stage_memory_update(
        chat_run_id=claimed.attempt.chat_run_id,
        bullets=["Prepared and validated the daily brief."],
        now=now,
    )
    completed = await service.complete_attempt(
        chat_run_id=claimed.attempt.chat_run_id,
        now=now,
    )

    assert completed.status == "succeeded"
    content = await service.get_memory(user_id=user_id, automation_id=automation.id)
    assert "## 2026-07-10T00:00:00Z" in content
    assert "- Prepared and validated the daily brief." in content


@pytest.mark.asyncio
async def test_verified_report_survives_missing_memory_update(
    automation_db,
    tmp_path,
) -> None:
    memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=UTC)
    update_bus = AppUpdateBus(
        connection_factory=memory.notification_connection,
    )
    service = AutomationService(
        store=store,
        clock=lambda: now,
        memory_store=AutomationMemoryStore(root=tmp_path),
    )
    automation = await service.create_automation(
        user_id=user_id,
        name="Daily brief",
        instruction="Prepare the daily brief.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    await service.run_now(user_id=user_id, automation_id=automation.id)
    claimed = await service.claim_next_run(
        worker_id="worker",
        user_id=user_id,
        now=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    assert claimed is not None

    result = build_automation_run_result(
        AnswerDocument.create(
            document_id="automation-report-1",
            revision=1,
            visibility="user",
            blocks=(),
            plain_text="# Daily brief\n\nThe complete report was generated.",
        )
    )
    async with update_bus.subscribe(user_id=user_id) as subscription:
        completed = await service.complete_attempt(
            chat_run_id=claimed.attempt.chat_run_id,
            now=now,
            result=result,
        )
        update = await update_bus.receive(subscription, timeout=1)
    runs = await store.list_runs(user_id=user_id, automation_id=automation.id)

    assert completed.status == "succeeded"
    assert completed.result == result
    assert runs[0].status == "succeeded"
    assert runs[0].result == result
    assert runs[0].attempt_count == 1
    assert runs[0].attempts[0].memory_status == "failed"
    assert "required memory update" in (runs[0].attempts[0].memory_error or "")
    assert runs[0].error is None
    assert update is not None
    assert update.event == "automation_projection_changed"
    assert update.automation_id == completed.automation_id
    memory = await service.get_memory(user_id=user_id, automation_id=automation.id)
    assert "required memory update" not in memory


@pytest.mark.asyncio
async def test_failure_memory_is_visible_to_a_new_retry_attempt(
    automation_db,
    tmp_path,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=UTC)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        memory_store=AutomationMemoryStore(root=tmp_path),
    )
    automation = await service.create_automation(
        user_id=user_id,
        name="Daily brief",
        instruction="Prepare the daily brief.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    await service.run_now(user_id=user_id, automation_id=automation.id)
    first = await service.claim_next_run(
        worker_id="worker-1",
        user_id=user_id,
        now=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    assert first is not None

    retrying = await service.fail_attempt(
        chat_run_id=first.attempt.chat_run_id,
        error="upstream timeout",
        now=now,
    )
    content = await service.get_memory(user_id=user_id, automation_id=automation.id)
    second = await service.claim_next_run(
        worker_id="worker-2",
        user_id=user_id,
        now=retrying.available_at,
        lease_expires_at=retrying.available_at + timedelta(minutes=5),
    )

    assert second is not None
    assert second.attempt.attempt_no == 2
    assert second.attempt.session_id != first.attempt.session_id
    assert "- Attempt 1 failed: upstream timeout" in content


@pytest.mark.asyncio
async def test_needs_approval_keeps_attempt_chat_and_does_not_write_memory(
    automation_db,
    tmp_path,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=UTC)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        memory_store=AutomationMemoryStore(root=tmp_path),
    )
    automation = await service.create_automation(
        user_id=user_id,
        name="Daily brief",
        instruction="Prepare the daily brief.",
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    )
    await service.run_now(user_id=user_id, automation_id=automation.id)
    claimed = await service.claim_next_run(
        worker_id="worker",
        user_id=user_id,
        now=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    assert claimed is not None
    before = await service.get_memory(user_id=user_id, automation_id=automation.id)

    await service.mark_needs_approval(
        chat_run_id=claimed.attempt.chat_run_id,
        reason="ledger write requires approval",
        now=now,
    )
    runs = await store.list_runs(user_id=user_id, automation_id=automation.id)
    after = await service.get_memory(user_id=user_id, automation_id=automation.id)

    assert after == before
    assert runs[0].attempts[0].session_id == claimed.attempt.session_id
    assert runs[0].attempts[0].status == "needs_approval"


@pytest.mark.asyncio
async def test_unavailable_automation_memory_reports_and_rolls_back_creation(
    automation_db, tmp_path, monkeypatch
):
    _memory, store, user_id = automation_db
    occupied = tmp_path / "file-instead-of-directory"
    occupied.touch()
    service = AutomationService(
        store=store, memory_store=AutomationMemoryStore(root=occupied)
    )
    log = Mock()
    monkeypatch.setattr("vestry.automation.service.logger", log)
    with pytest.raises(AutomationConflictError) as error:
        await service.create_automation(
            user_id=user_id,
            name="Daily brief",
            instruction="Prepare the daily brief.",
            triggers=schedule_trigger(
                {"kind": "cron", "expression": "0 9 * * *", "timezone": "UTC"}
            ),
        )
    assert isinstance(error.value.__cause__, OSError)
    assert await service.list_automations(user_id=user_id) == []
    assert log.exception.call_args.args == ("automation_memory_initialization_failed",)
