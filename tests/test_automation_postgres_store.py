from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from vestry.automation.events import AutomationDomainEvent
from vestry.automation.models import AutomationRunStatus
from vestry.automation.service import AutomationService
from vestry.automation.session_identity import automation_attempt_session_id
from vestry.automation.triggers import schedule_trigger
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
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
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
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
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
async def test_manual_run_registers_chat_history_before_scheduler_claim(
    automation_db,
) -> None:
    memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        session_registrar=memory.register_session,
    )

    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Daily review",
            instruction="Review my finances.",
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
        )
        queued = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        summaries = await memory.get_session_summaries(limit=10, user_id=user_id)
        titles = await memory.get_session_titles_for_ids(
            [summaries[0]["session_id"]],
            user_id=user_id,
        )
        title_lookup, _title_statuses = (
            await memory.get_session_title_lookup_for_ids(
                [summaries[0]["session_id"]],
                user_id=user_id,
            )
        )

    assert summaries[0]["automation_run_id"] == str(queued.id)
    assert summaries[0]["automation_id"] == str(automation.id)
    assert summaries[0]["is_processing"] is True
    assert summaries[0]["title"] == "Daily review"
    assert titles[summaries[0]["session_id"]] == "Daily review"
    assert title_lookup[summaries[0]["session_id"]] == "Daily review"

    async with memory._connection() as conn:
        stored_title = await conn.fetchval(
            "SELECT title FROM rag_session_meta WHERE session_id = $1",
            summaries[0]["session_id"],
        )
    assert stored_title == "Daily review · 2026-07-10 08:00 HKT · Attempt 1"

    with ledger_owner_scope(user_id):
        first_attempt = await service.claim_next_run(
            worker_id="worker-1",
            user_id=user_id,
            now=now,
            lease_expires_at=now + timedelta(minutes=5),
        )
        assert first_attempt is not None
        await service.fail_attempt(
            chat_run_id=first_attempt.attempt.chat_run_id,
            error="upstream timeout",
            now=now,
        )
        retried = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        retry_summaries = await memory.get_session_summaries(limit=10, user_id=user_id)

    assert retried.id == queued.id
    assert retried.attempt_count == 1
    assert retried.available_at == now
    assert retry_summaries[0]["session_id"] == automation_attempt_session_id(
        automation_id=automation.id,
        run_id=queued.id,
        attempt_no=2,
    )
    assert retry_summaries[0]["title"] == "Daily review"

    async with memory._connection() as conn:
        stored_retry_title = await conn.fetchval(
            "SELECT title FROM rag_session_meta WHERE session_id = $1",
            retry_summaries[0]["session_id"],
        )
    assert stored_retry_title == (
        "Daily review · 2026-07-10 08:00 HKT · Attempt 2"
    )

    with ledger_owner_scope(user_id):
        second_attempt = await service.claim_next_run(
            worker_id="worker-2",
            user_id=user_id,
            now=retried.available_at,
            lease_expires_at=retried.available_at + timedelta(minutes=5),
        )
        assert second_attempt is not None
        await service.complete_attempt(
            chat_run_id=second_attempt.attempt.chat_run_id,
            now=retried.available_at,
        )
        completed_summaries = await memory.get_session_summaries(
            limit=10,
            user_id=user_id,
        )

    assert completed_summaries[0]["is_processing"] is False


@pytest.mark.asyncio
async def test_legacy_automation_session_projects_title_without_source_metadata(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    session_id = f"automation:{uuid4()}:run:{uuid4()}:attempt:1"
    stored_title = (
        "Dream profile consolidation · 2026-07-13 03:00 HKT · Attempt 1"
    )

    async with memory._connection() as conn:
        await conn.execute(
            """
            INSERT INTO rag_session_meta (
                session_id, user_id, title, title_status, title_source, updated_at
            )
            VALUES ($1, $2, $3, 'ready', 'auto', NOW())
            """,
            session_id,
            user_id,
            stored_title,
        )

    summaries = await memory.get_session_summaries(limit=10, user_id=user_id)
    titles = await memory.get_session_titles_for_ids([session_id], user_id=user_id)
    title_lookup, _statuses = await memory.get_session_title_lookup_for_ids(
        [session_id],
        user_id=user_id,
    )

    summary = next(row for row in summaries if row["session_id"] == session_id)
    assert summary["automation_id"] is None
    assert summary["title"] == "Dream profile consolidation"
    assert titles[session_id] == "Dream profile consolidation"
    assert title_lookup[session_id] == "Dream profile consolidation"

    async with memory._connection() as conn:
        raw_title = await conn.fetchval(
            "SELECT title FROM rag_session_meta WHERE session_id = $1",
            session_id,
        )
    assert raw_title == stored_title

    await memory.upsert_session_title(
        session_id,
        "Dream profile consolidation · Personal",
        user_id=user_id,
    )
    manually_renamed = await memory.get_session_titles_for_ids(
        [session_id],
        user_id=user_id,
    )
    assert manually_renamed[session_id] == "Dream profile consolidation · Personal"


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
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 * * * *",
                    "timezone": "UTC",
                }
            ),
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
    assert runs[0].scheduled_for == datetime(2026, 7, 10, 1, 0, tzinfo=timezone.utc)
    assert duplicate == []
    assert refreshed.next_run_at == datetime(2026, 7, 10, 5, 0, tzinfo=timezone.utc)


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
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 * * * *",
                    "timezone": "UTC",
                }
            ),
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
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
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
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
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


@pytest.mark.asyncio
async def test_event_trigger_snapshots_evidence_and_ignores_events_while_paused(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: now)
    trigger = {
        "version": 1,
        "root": {
            "kind": "event",
            "event_type": "ledger.transaction.created",
            "condition": {
                "op": "compare",
                "field": "description",
                "operator": "contains",
                "value": "Apple",
            },
            "coalesce_seconds": 300,
        },
    }
    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Apple purchase follow-up",
            instruction="Review the matching purchase and summarize its impact.",
            triggers=trigger,
        )
        event = AutomationDomainEvent(
            id=uuid4(),
            user_id=user_id,
            event_type="ledger.transaction.created",
            source_ref="transaction:tx-1",
            occurred_at=now,
            payload={
                "description": "Apple Store",
                "reporting_amount": "999.00",
                "reporting_currency": "HKD",
            },
        )
        runs = await service.ingest_event(event)
        assert len(runs) == 1
        assert runs[0].trigger.value == "event"
        assert runs[0].contributing_event_ids == (str(event.id),)
        observation = runs[0].trigger_evidence_snapshot[0]
        assert observation.metadata is not None
        assert observation.metadata["event_id"] == str(event.id)
        assert observation.numeric_value == Decimal("999.00")

        await service.pause_automation(user_id=user_id, automation_id=automation.id)
        paused_event = AutomationDomainEvent(
            id=uuid4(),
            user_id=user_id,
            event_type="ledger.transaction.created",
            source_ref="transaction:tx-2",
            occurred_at=now.replace(minute=1),
            payload={"description": "Apple Store", "reporting_amount": "10"},
        )
        assert await service.ingest_event(paused_event) == []


@pytest.mark.asyncio
async def test_event_coalescing_stops_at_the_configured_window(automation_db) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(store=store, clock=lambda: now)
    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="Transaction follow-up",
            instruction="Summarize matching purchases.",
            triggers={
                "version": 1,
                "root": {
                    "kind": "event",
                    "event_type": "ledger.transaction.created",
                    "condition": {
                        "op": "compare",
                        "field": "description",
                        "operator": "ne",
                        "value": "",
                    },
                    "coalesce_seconds": 300,
                },
            },
        )
        first = AutomationDomainEvent(
            id=uuid4(),
            user_id=user_id,
            event_type="ledger.transaction.created",
            source_ref="transaction:first",
            occurred_at=now,
            payload={"description": "First", "reporting_amount": "10"},
        )
        second = AutomationDomainEvent(
            id=uuid4(),
            user_id=user_id,
            event_type="ledger.transaction.created",
            source_ref="transaction:second",
            occurred_at=now.replace(minute=6),
            payload={"description": "Second", "reporting_amount": "20"},
        )
        third = AutomationDomainEvent(
            id=uuid4(),
            user_id=user_id,
            event_type="ledger.transaction.created",
            source_ref="transaction:third",
            occurred_at=now.replace(minute=7),
            payload={"description": "Third", "reporting_amount": "30"},
        )

        assert len(await service.ingest_event(first)) == 1
        assert len(await service.ingest_event(second)) == 1
        assert len(await service.ingest_event(third)) == 1
        runs = await service.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert len(runs) == 2
    assert {run.contributing_event_ids for run in runs} == {
        (str(first.id),),
        (str(second.id), str(third.id)),
    }
