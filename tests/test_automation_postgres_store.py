from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from vestry.automation.capabilities import (
    AutomationCapability,
    AutomationCapabilityCatalog,
)
from vestry.automation.events import AutomationDomainEvent
from vestry.automation.models import AutomationRunStatus
from vestry.automation.service import AutomationService
from vestry.automation.triggers import schedule_trigger
from vestry.ledger.tenancy import ledger_owner_scope


def _service_with_net_worth(store, *, now: datetime) -> AutomationService:
    return AutomationService(
        store=store,
        clock=lambda: now,
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (AutomationCapability(name="get_net_worth", is_read_only=False),)
        ),
    )


@pytest.mark.asyncio
async def test_postgres_store_persists_owner_scoped_automation(automation_db) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = _service_with_net_worth(store, now=now)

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
            execution_config={
                "model": "gemini-3.5-flash",
                "enabled_tool_names": ["get_net_worth"],
            },
        )
        listed = await service.list_automations(user_id=user_id)

    assert listed == [created]
    assert listed[0].execution_config["model"] == "gemini-3.5-flash"
    assert listed[0].grants[0]["tool_name"] == "get_net_worth"


@pytest.mark.asyncio
async def test_overview_skips_terminal_failures_before_selecting_latest_run(
    automation_db,
) -> None:
    memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, tzinfo=UTC)
    service = _service_with_net_worth(store, now=now)

    with ledger_owner_scope(user_id):
        expert = await service.create_automation(
            user_id=user_id,
            name="Daily review",
            instruction="Review finances.",
            triggers=schedule_trigger(
                {"kind": "cron", "expression": "0 9 * * *", "timezone": "UTC"}
            ),
            execution_config={"model": "gemini-3.5-flash"},
        )

        async def overview_ids():
            runs = await store.list_overview_runs(
                user_id=user_id, automation_ids=[expert.id]
            )
            return [run.id for run in runs]

        report = {
            "schema_version": 2,
            "full_text": "A verified report.",
            "document_id": "report",
            "document_digest": "a" * 64,
            "title": None,
            "summary": None,
            "publication_availability": "unavailable",
            "publication_verification_status": "unavailable",
            "source": "verified_answer_output",
        }

        async def record_run(status, result, minute):
            run = await service.run_now(user_id=user_id, automation_id=expert.id)
            async with memory._connection() as conn:
                await conn.execute(
                    """UPDATE memory.automation_runs
                    SET status=$2, result=$3::jsonb, completed_at=$4, updated_at=$4
                    WHERE id=$1""",
                    run.id,
                    status,
                    json.dumps(result) if result else None,
                    now + timedelta(minutes=minute),
                )
            return run.id

        await record_run("failed", report, 0)
        assert await overview_ids() == []
        older_id = await record_run("succeeded", report, 1)
        report_id = await record_run("succeeded", report, 2)
        await record_run("failed", report, 3)
        await record_run("cancelled", None, 4)
        await record_run("succeeded", None, 5)
        async with memory._connection() as conn:
            await conn.execute(
                "UPDATE memory.automation_runs SET updated_at=$2 WHERE id=$1",
                older_id,
                now + timedelta(days=1),
            )
        assert await overview_ids() == [report_id]
        history = await store.list_runs(user_id=user_id, automation_id=expert.id)
        assert len(history) == 6

        next_run = await service.run_now(user_id=user_id, automation_id=expert.id)
        for status in ("queued", "running", "needs_approval"):
            async with memory._connection() as conn:
                await conn.execute(
                    "UPDATE memory.automation_runs SET status=$2, updated_at=$3 "
                    "WHERE id=$1",
                    next_run.id,
                    status,
                    now + timedelta(minutes=6),
                )
            assert set(await overview_ids()) == {report_id, next_run.id}


@pytest.mark.asyncio
async def test_manual_runs_coalesce_into_one_pending_snapshot(automation_db) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = _service_with_net_worth(store, now=now)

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
            execution_config={
                "model": "gemini-3.5-flash",
                "enabled_tool_names": ["get_net_worth"],
            },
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
async def test_manual_run_defers_chat_history_until_turn_dispatch(
    automation_db,
) -> None:
    memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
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
        claimed = await service.claim_next_run(
            worker_id="worker-1",
            user_id=user_id,
            now=now,
            lease_expires_at=now + timedelta(minutes=5),
        )

    assert summaries == []
    assert claimed is not None
    assert claimed.automation_name == "Daily review"
    assert claimed.run.id == queued.id


@pytest.mark.asyncio
async def test_legacy_automation_session_projects_title_without_source_metadata(
    automation_db,
) -> None:
    memory, _store, user_id = automation_db
    session_id = f"automation:{uuid4()}:run:{uuid4()}:attempt:1"
    stored_title = "Dream profile consolidation · 2026-07-13 03:00 HKT · Attempt 1"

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
async def test_capability_update_and_pause_cancel_queued_snapshots(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = _service_with_net_worth(store, now=now)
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
            execution_config={"enabled_tool_names": ["get_net_worth"]},
        )
        first = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        updated = await service.update_automation(
            user_id=user_id,
            automation_id=automation.id,
            changes={"execution_config": {"enabled_tool_names": []}},
        )
        after_update = await store.list_runs(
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
        after_pause = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert first.definition_version == 1
    assert updated.version == 2
    assert after_update[0].status == "cancelled"
    assert second.definition_version == 2
    assert {run.status for run in after_pause} == {"cancelled"}


@pytest.mark.asyncio
async def test_stale_definition_update_cannot_overwrite_newer_state(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = _service_with_net_worth(store, now=now)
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
        )
        first_writer = replace(
            created,
            name="First writer",
            version=created.version + 1,
            updated_at=now,
        )
        stale_writer = replace(
            created,
            name="Stale writer",
            version=created.version + 1,
            updated_at=now,
        )

        await store.update_automation(
            first_writer,
            expected_version=created.version,
        )
        with pytest.raises(LookupError):
            await store.update_automation(
                stale_writer,
                expected_version=created.version,
            )
        persisted = await service.get_automation(
            user_id=user_id,
            automation_id=created.id,
        )

    assert persisted.name == "First writer"
    assert persisted.version == created.version + 1


@pytest.mark.asyncio
async def test_new_definition_trigger_replaces_a_racing_stale_queued_run(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = _service_with_net_worth(store, now=now)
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
            execution_config={"enabled_tool_names": ["get_net_worth"]},
        )
        old_snapshot = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        updated = await service.update_automation(
            user_id=user_id,
            automation_id=automation.id,
            changes={"execution_config": {"enabled_tool_names": []}},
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
        runs = await store.list_runs(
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
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert len(runs) == 2
    assert {run.contributing_event_ids for run in runs} == {
        (str(first.id),),
        (str(second.id), str(third.id)),
    }


@pytest.mark.asyncio
async def test_tool_pages_only_hydrate_returned_runs(automation_db, monkeypatch):
    from contextlib import asynccontextmanager
    import asyncio
    from vestry.infrastructure.runtime_store.session_read_state import (
        PostgresSessionReadStateStore,
    )
    from vestry.orchestrator.runtime_context import set_runtime_identity
    from vestry.orchestrator.tools_automation import make_automation_tool_defs

    memory, store, owner = automation_db
    service = AutomationService(
        store=store, session_read_store=PostgresSessionReadStateStore(memory=memory)
    )
    query = make_automation_tool_defs(service=service, catalog_provider=lambda: ())[
        0
    ].custom_handler
    with (
        ledger_owner_scope(owner),
        set_runtime_identity(user_id=owner, session_id="audit"),
    ):
        async with memory._connection() as conn:
            aid = await conn.fetchval(
                """
                INSERT INTO memory.automations (user_id, name, instruction, triggers)
                VALUES ($1,'Weekly % review','Review finances','{}') RETURNING id
            """,
                owner,
            )
            await conn.execute(
                """
                INSERT INTO memory.automation_runs
                    (user_id, automation_id, trigger, status, occurrence_key, available_at, instruction_snapshot)
                SELECT $1, $2, 'manual', 'succeeded', n::text, now(), 'review' FROM generate_series(1,25) n
            """,
                owner,
                aid,
            )
            await conn.execute(
                """
                INSERT INTO memory.automation_run_attempts
                    (run_id, user_id, attempt_no, chat_run_id, session_id, status, lease_owner, lease_expires_at, heartbeat_at)
                SELECT id, user_id, 1, 'chat-' || id, 'session-' || id, 'succeeded', 'audit', now(), now()
                FROM memory.automation_runs WHERE user_id = $1 AND automation_id = $2
            """,
                owner,
                aid,
            )
        statements = []
        acquire = memory._transaction_connection

        @asynccontextmanager
        async def traced(**kw):
            async with acquire(**kw) as conn:
                with conn.query_logger(statements.append):
                    yield conn

        monkeypatch.setattr(memory, "_transaction_connection", traced)
        assert (await query({"action": "list", "query": "%", "limit": 1}))["total"] == 1
        args = {"action": "runs", "automation_id": str(aid), "limit": 10}
        pages = [await query(args)]
        while pages[-1]["has_more"]:
            pages.append(await query({**args, "cursor": pages[-1]["next_cursor"]}))
        await asyncio.sleep(0)
        ids = [item["id"] for page in pages for item in page["runs"]]
        assert all(
            len(item["attempts"]) == 1 for page in pages for item in page["runs"]
        )
        assert len(set(ids)) == len(ids) == 25
        assert [len(page["runs"]) for page in pages] == [10, 10, 5]
        assert all(page["total"] == 25 for page in pages)
        attempt_reads = [
            entry
            for entry in statements
            if "FROM memory.automation_run_attempts" in entry.query
        ]
        assert [[str(key) for key in entry.args[1]] for entry in attempt_reads] == [
            [item["id"] for item in page["runs"]] for page in pages
        ]
        bounded_reads = [
            entry
            for entry in statements
            if "SELECT * FROM memory.automation_runs" in entry.query
        ]
        assert len(bounded_reads) == 3
        assert all(
            "LIMIT $5" in entry.query and entry.args[-1] == 10
            for entry in bounded_reads
        )
