from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from vestry.automation.capabilities import (
    AutomationCapability,
    AutomationCapabilityCatalog,
)
from vestry.automation.events import AutomationDomainEvent
from vestry.automation.insights import (
    INSIGHT_DEFINITIONS,
    bind_insight_scope,
    project_insight_feed,
)
from vestry.automation.models import (
    AutomationInsightResult,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunTrigger,
)
from vestry.automation.service import AutomationService
from vestry.ledger.tenancy import ledger_owner_scope

NOW = datetime(2026, 10, 21, 14, tzinfo=UTC)


def service(store, now=NOW):
    return AutomationService(
        store=store,
        clock=lambda: now,
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            tuple(
                AutomationCapability(name=name)
                for name in ("budget_analyze_execution", "ledger_transactions_query")
            )
        ),
    )


def run(
    *,
    owner="owner",
    kind="daily_transactions",
    day="2026-10-21",
    created=NOW,
    **updates,
):
    definition = next(d for d in INSIGHT_DEFINITIONS if d.key == kind)
    values = {
        "id": uuid4(),
        "automation_id": definition.automation_id(owner),
        "user_id": owner,
        "trigger": AutomationRunTrigger.MANUAL,
        "status": AutomationRunStatus.QUEUED,
        "occurrence_key": str(uuid4()),
        "scheduled_for": None,
        "available_at": created,
        "instruction_snapshot": definition.instruction,
        "created_at": created,
        "config_snapshot": {"insight_scope": {"date": day}},
    }
    values.update(updates)
    return bind_insight_scope(AutomationRun(**values), timezone="Asia/Hong_Kong")


def result(title):
    return AutomationInsightResult(
        title=title,
        text=f"{title}. Keep room for upcoming bills.",
    )


def test_delayed_scheduled_insight_keeps_its_original_local_calendar_day():
    occurrence = run(
        trigger=AutomationRunTrigger.SCHEDULED,
        scheduled_for=datetime(2026, 10, 20, 16, tzinfo=UTC),
        created=datetime(2026, 10, 21, 16, 5, tzinfo=UTC),
        config_snapshot={},
    )
    assert occurrence.config_snapshot["insight_scope"]["date"] == "2026-10-21"


@pytest.mark.asyncio
async def test_retry_keeps_other_days_and_bootstrap_repairs_cancelled_days(
    automation_db,
):
    memory, store, owner = automation_db
    sut = service(store)
    with ledger_owner_scope(owner):
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        # Reproduce the old retry cancellation without changing real ledger facts.
        daily_id = INSIGHT_DEFINITIONS[1].automation_id(owner)
        async with memory._connection() as conn:
            await conn.execute(
                """UPDATE memory.automation_runs SET status='cancelled',
                error='coalesced into retrying run', completed_at=$2
                WHERE automation_id=$1
                AND config_snapshot#>>'{insight_scope,date}'='2026-10-15'""",
                daily_id,
                NOW,
            )
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        rows = await store.list_runs(user_id=owner, automation_id=daily_id)
        assert len(rows) == 7
        assert all(r.status == AutomationRunStatus.QUEUED for r in rows)
        claimed = []
        while not any(c.run.automation_id == daily_id for c in claimed):
            claimed.append(
                await sut.claim_next_run(
                    worker_id="retry-test",
                    user_id=owner,
                    now=NOW,
                    lease_expires_at=NOW + timedelta(minutes=5),
                )
            )
        daily = next(c for c in claimed if c.run.automation_id == daily_id)
        await store.fail_attempt(
            chat_run_id=daily.attempt.chat_run_id, error="temporary", now=NOW
        )
        rows = await store.list_runs(user_id=owner, automation_id=daily_id)
        assert all(r.status == AutomationRunStatus.QUEUED for r in rows)


@pytest.mark.asyncio
async def test_independent_insight_days_can_run_together_but_same_day_stays_serial(
    automation_db,
):
    _memory, store, owner = automation_db
    sut = service(store)
    with ledger_owner_scope(owner):
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        claimed = []
        for _ in range(8):
            item = await sut.claim_next_run(
                worker_id="insight-test",
                user_id=owner,
                now=NOW,
                lease_expires_at=NOW + timedelta(minutes=5),
            )
            assert item is not None, "An unrelated calendar day must not block backfill"
            claimed.append(item)
        daily = [
            c
            for c in claimed
            if c.run.config_snapshot["insight_scope"]["kind"] == "daily_transactions"
        ]
        assert daily[0].run.config_snapshot["insight_scope"]["date"] == "2026-10-21"
        # A second occurrence for today's facts still waits for the active worker.
        today = next(
            c.run
            for c in daily
            if c.run.config_snapshot["insight_scope"]["date"] == "2026-10-21"
        )
        await store.enqueue_run(
            replace(
                today,
                id=uuid4(),
                occurrence_key="same-day-refresh",
                status=AutomationRunStatus.QUEUED,
                attempt_count=0,
                created_at=NOW + timedelta(seconds=1),
                available_at=NOW,
            )
        )
        assert (
            await sut.claim_next_run(
                worker_id="other-worker",
                user_id=owner,
                now=NOW,
                lease_expires_at=NOW + timedelta(minutes=5),
            )
            is None
        )


def test_calendar_scope_is_pinned_and_late_old_workers_do_not_replace_newer_results():
    old = run(
        created=NOW - timedelta(hours=1),
        status=AutomationRunStatus.SUCCEEDED,
        result=result("Older insight"),
        completed_at=NOW + timedelta(minutes=1),
    )
    new = run(
        status=AutomationRunStatus.SUCCEEDED,
        result=result("Current insight"),
        completed_at=NOW,
    )
    foreign = run(
        owner="another-owner",
        result=result("Foreign data"),
        status=AutomationRunStatus.SUCCEEDED,
    )
    feed = project_insight_feed(
        user_id="owner",
        kind="daily_transactions",
        runs=[old, new, foreign],
        timezone="Asia/Hong_Kong",
        now=NOW,
        automation_status="active",
    )
    assert len(feed.items) == 7
    assert feed.items[0].title == "Current insight"
    assert feed.items[0].status == "ready"
    assert "2026-10-21" in new.instruction_snapshot
    assert new.config_snapshot["insight_scope"]["timezone"] == "Asia/Hong_Kong"
    newer = run(created=NOW + timedelta(minutes=2), status=AutomationRunStatus.FAILED)
    feed = project_insight_feed(
        user_id="owner",
        kind="daily_transactions",
        runs=[old, new, newer],
        timezone="Asia/Hong_Kong",
        now=NOW,
        automation_status="active",
    )
    assert feed.items[0].title == "Current insight"
    assert feed.items[0].stale and feed.items[0].status == "failed"


@pytest.mark.asyncio
async def test_week_backfill_is_durable_idempotent_scoped_and_hidden_from_user_lists(
    automation_db,
):
    memory, store, owner = automation_db
    sut = service(store)
    with ledger_owner_scope(owner):
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        definitions = await store.list_automations(user_id=owner)
        assert len(definitions) == 2 and all(d.kind == "system" for d in definitions)
        assert await sut.list_automations(user_id=owner) == []
        rows = await store.list_recent_runs(
            user_id=owner,
            automation_ids=[d.id for d in definitions],
            since=NOW - timedelta(days=8),
        )
        assert len(rows) == 8
        daily_id = INSIGHT_DEFINITIONS[1].automation_id(owner)
        daily = [r for r in rows if r.automation_id == daily_id]
        assert {r.config_snapshot["insight_scope"]["date"] for r in daily} == {
            f"2026-10-{day:02d}" for day in range(15, 22)
        }
        assert all(
            r.config_snapshot["options"]["mode"] == "deepseek-flash-effort-low"
            for r in rows
        )
        assert all(
            r.definition_version
            == next(a.version for a in definitions if a.id == r.automation_id)
            for r in rows
        )
        # Public run unread counts never include internal sessions.
        assert await store.list_run_sessions(user_id=owner) == []
        with ledger_owner_scope("another-owner"):
            assert (
                await store.list_recent_runs(
                    user_id="another-owner",
                    automation_ids=[d.id for d in definitions],
                    since=NOW - timedelta(days=8),
                )
                == []
            )
        # Fixture cleanup is explicitly inside the owner scope.
        async with memory._connection() as conn:
            await conn.execute("DELETE FROM memory.automations WHERE user_id=$1", owner)


@pytest.mark.asyncio
async def test_transaction_event_delivery_is_idempotent_and_coalesces_refreshes(
    automation_db,
):
    memory, store, owner = automation_db
    sut = service(store)
    with ledger_owner_scope(owner):
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        event = AutomationDomainEvent(
            id=uuid4(),
            user_id=owner,
            event_type="ledger.transaction.created",
            source_ref="transaction:sample",
            occurred_at=NOW,
            payload={
                "transaction_type": "expense",
                "date": "2026-10-21",
                "amount": "10",
                "currency": "HKD",
                "reporting_amount": "10",
            },
        )
        first = await sut.ingest_event(event)
        assert len(first) == 2
        assert await sut.ingest_event(event) == []
        repeated = await sut.ingest_event(
            replace(event, id=uuid4(), occurred_at=NOW + timedelta(seconds=1))
        )
        assert {r.id for r in first} == {r.id for r in repeated}
        assert all(r.coalesced_count == 1 for r in repeated)
        assert all(r.available_at == NOW + timedelta(seconds=30) for r in repeated)
        assert all(
            r.config_snapshot["insight_scope"]["date"] == "2026-10-21" for r in repeated
        )
        backdated = await sut.ingest_event(
            replace(
                event,
                id=uuid4(),
                occurred_at=NOW + timedelta(seconds=2),
                payload={**event.payload, "date": "2026-10-18"},
            )
        )
        daily = next(
            r
            for r in backdated
            if r.config_snapshot["insight_scope"]["kind"] == "daily_transactions"
        )
        budget = next(
            r
            for r in backdated
            if r.config_snapshot["insight_scope"]["kind"] == "budget"
        )
        assert daily.config_snapshot["insight_scope"]["date"] == "2026-10-18"
        assert daily.id not in {r.id for r in first}
        assert budget.config_snapshot["insight_scope"]["date"] == "2026-10-21"
        async with memory._connection() as conn:
            await conn.execute("DELETE FROM memory.automations WHERE user_id=$1", owner)
            await conn.execute(
                "DELETE FROM memory.automation_events WHERE user_id=$1", owner
            )
