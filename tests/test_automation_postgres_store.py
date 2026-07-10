from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from vestry.automation.models import AutomationRunStatus
from vestry.automation.service import AutomationService
from vestry.ledger.tenancy import ledger_owner_scope


@pytest.mark.asyncio
async def test_postgres_store_persists_owner_scoped_automation(automation_db) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: now)

    with ledger_owner_scope(user_id):
        created = await service.create_automation(
            user_id=user_id,
            name="Daily review",
            instruction="Review my finances.",
            schedule={
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            },
            execution_config={"model": "gemini-3.5-flash"},
            grants=[{"tool_name": "get_net_worth", "actions": ["invoke"]}],
        )
        listed = await service.list_automations(user_id=user_id)

    assert listed == [created]
    assert listed[0].execution_config["model"] == "gemini-3.5-flash"
    assert listed[0].grants[0]["tool_name"] == "get_net_worth"


@pytest.mark.asyncio
async def test_manual_runs_coalesce_into_one_pending_snapshot(automation_db) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: now)

    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Daily review",
            instruction="Review my finances.",
            schedule={
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            },
            execution_config={"model": "gemini-3.5-flash"},
            grants=[{"tool_name": "get_net_worth", "actions": ["invoke"]}],
        )
        first = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        second = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert second.id == first.id
    assert second.status == "queued"
    assert second.coalesced_count == 1
    assert second.instruction_snapshot == "Review my finances."
    assert second.config_snapshot["model"] == "gemini-3.5-flash"
    assert second.grants_snapshot[0]["tool_name"] == "get_net_worth"


@pytest.mark.asyncio
async def test_due_schedule_materializes_once_and_advances_past_misfires(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    created_at = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: created_at)

    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Hourly review",
            instruction="Review my finances.",
            schedule={
                "kind": "cron",
                "expression": "0 * * * *",
                "timezone": "UTC",
            },
        )
        runs = await service.materialize_due_runs(
            user_id=user_id,
            now=datetime(2026, 7, 10, 4, 30, tzinfo=timezone.utc),
        )
        duplicate = await service.materialize_due_runs(
            user_id=user_id,
            now=datetime(2026, 7, 10, 4, 30, tzinfo=timezone.utc),
        )
        refreshed = await service.get_automation(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert len(runs) == 1
    assert runs[0].trigger == "scheduled"
    assert runs[0].scheduled_for == datetime(
        2026, 7, 10, 1, 0, tzinfo=timezone.utc
    )
    assert duplicate == []
    assert refreshed.next_run_at == datetime(
        2026, 7, 10, 5, 0, tzinfo=timezone.utc
    )


@pytest.mark.asyncio
async def test_unscoped_discovery_returns_only_owner_ids_with_runnable_work(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    created_at = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: created_at)
    with ledger_owner_scope(user_id):
        await service.create_automation(
            user_id=user_id,
            name="Hourly review",
            instruction="Review my finances.",
            schedule={
                "kind": "cron",
                "expression": "0 * * * *",
                "timezone": "UTC",
            },
        )

    discovered = await service.list_runnable_user_ids(
        now=datetime(2026, 7, 10, 1, 0, tzinfo=timezone.utc)
    )

    assert user_id in discovered


@pytest.mark.asyncio
async def test_grant_update_and_pause_cancel_queued_snapshots(automation_db) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: now)
    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Daily review",
            instruction="Review my finances.",
            schedule={
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            },
            grants=[{"tool_name": "get_net_worth", "actions": ["invoke"]}],
        )
        first = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        updated = await service.update_automation(
            user_id=user_id,
            automation_id=automation.id,
            changes={"grants": []},
        )
        after_update = await service.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )
        second = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        await service.pause_automation(
            user_id=user_id,
            automation_id=automation.id,
        )
        after_pause = await service.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert first.definition_version == 1
    assert updated.version == 2
    assert after_update[0].status == "cancelled"
    assert second.definition_version == 2
    assert {run.status for run in after_pause} == {"cancelled"}


@pytest.mark.asyncio
async def test_new_definition_trigger_replaces_a_racing_stale_queued_run(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: now)
    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Daily review",
            instruction="Review my finances.",
            schedule={
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            },
            grants=[{"tool_name": "get_net_worth", "actions": ["invoke"]}],
        )
        old_snapshot = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        updated = await service.update_automation(
            user_id=user_id,
            automation_id=automation.id,
            changes={"grants": []},
        )
        stale_id = uuid4()
        await store.enqueue_run(
            replace(
                old_snapshot,
                id=stale_id,
                occurrence_key=f"manual:{stale_id}",
                status=AutomationRunStatus.QUEUED,
                completed_at=None,
                error=None,
            )
        )

        current = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        runs = await service.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    stale = next(run for run in runs if run.id == stale_id)
    assert stale.status == "cancelled"
    assert stale.error == "definition changed before enqueue"
    assert current.status == "queued"
    assert current.definition_version == updated.version
    assert current.id != stale.id
