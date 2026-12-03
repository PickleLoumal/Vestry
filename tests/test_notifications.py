from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from vestry.notifications.monitor import publish_threshold, threshold_level
from vestry.notifications.store import NotificationEvent, NotificationStore


def event(key="payment:1", category="subscription"):
    return NotificationEvent(
        event_key=key,
        category=category,
        title="Payment posted",
        body="A payment",
        href="/transactions",
        occurred_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_unchanged_memory_cursor_does_not_rewrite_row(inbox, tmp_path):
    from vestry.notifications.monitor import sync_memory

    _, runtime, conn, owner = inbox
    memories = SimpleNamespace(home=lambda _: tmp_path)
    await sync_memory(runtime, owner, memories)
    before = await conn.fetchrow(
        "SELECT xmin::text,ctid::text,cursor FROM memory.notification_source_cursors "
        "WHERE user_id=$1 AND source='memory'",
        owner,
    )
    assert before is not None and before["cursor"] == "empty"
    await sync_memory(runtime, owner, memories)
    after = await conn.fetchrow(
        "SELECT xmin::text,ctid::text,cursor FROM memory.notification_source_cursors "
        "WHERE user_id=$1 AND source='memory'",
        owner,
    )
    assert before == after


@pytest.fixture
async def inbox():
    dsn = os.environ.get("NOTIFICATION_TEST_DSN")
    if not dsn:
        pytest.skip("Set NOTIFICATION_TEST_DSN to an isolated test PostgreSQL database")
    conn = await asyncpg.connect(dsn)
    await conn.execute("CREATE SCHEMA IF NOT EXISTS memory")
    await conn.execute("""CREATE TABLE IF NOT EXISTS memory.automations(
        id UUID PRIMARY KEY, name TEXT, user_id TEXT, kind TEXT NOT NULL DEFAULT 'user');
        CREATE TABLE IF NOT EXISTS memory.automation_runs(id UUID PRIMARY KEY,
        user_id TEXT, automation_id UUID, status TEXT, completed_at TIMESTAMPTZ,
        result JSONB, error TEXT);""")
    await conn.execute(Path("vestry/notifications/schema.sql").read_text())

    @asynccontextmanager
    async def connection():
        yield conn

    runtime = SimpleNamespace(_connection=connection)
    owner = str(uuid4())
    try:
        yield NotificationStore(runtime), runtime, conn, owner
    finally:
        await conn.execute("DELETE FROM memory.notifications WHERE user_id=$1", owner)
        await conn.execute(
            "DELETE FROM memory.notification_source_cursors WHERE user_id=$1", owner
        )
        await conn.execute("DELETE FROM memory.automation_runs WHERE user_id=$1", owner)
        await conn.close()


@pytest.mark.asyncio
async def test_delivery_is_idempotent_and_read_state_survives_retry(inbox):
    store, _, _, owner = inbox
    await store.publish(owner, event())
    first = (await store.list_page(owner)).items[0]
    assert await store.mark_read(owner, [first.id]) == 0
    await store.publish(owner, event())
    page = await store.list_page(owner)
    assert len(page.items) == 1
    assert page.unread_count == 0
    assert page.items[0].read_at is not None
    assert await store.mark_read(owner, [first.id], read=False) == 1
    assert (await store.list_page(owner)).unread_count == 1


@pytest.mark.asyncio
async def test_actor_isolation_and_snapshot_acknowledgement(inbox):
    store, _, _, owner = inbox
    await store.publish(owner, event())
    first = (await store.list_page(owner)).items[0]
    await store.mark_read("other-owner", [first.id])
    assert not (await store.list_page("other-owner")).items
    await store.publish(owner, event("payment:2", "installment"))
    assert (
        len(
            (
                await store.list_page(owner, category=["subscription", "installment"])
            ).items
        )
        == 2
    )
    assert not (await store.list_page(owner, category=["memory", "usage"])).items
    await store.mark_read(owner, [first.id])
    unread = await store.list_page(owner, unread=True)
    assert [item.event_key for item in unread.items] == ["payment:2"]
    assert unread.unread_count == 1
    assert len((await store.list_page(owner, category=["subscription"])).items) == 1


@pytest.mark.asyncio
async def test_pagination_does_not_skip_or_duplicate_after_arrival(inbox):
    store, _, _, owner = inbox
    for number in range(4):
        await store.publish(owner, event(f"payment:{number}"))
    page = await store.list_page(owner, limit=2)
    await store.publish(owner, event("payment:new"))
    older = await store.list_page(owner, limit=2, before=page.next_cursor)
    assert len({item.id for item in page.items + older.items}) == 4
    assert older.next_cursor is None


@pytest.mark.asyncio
async def test_automation_notice_commits_and_rolls_back_with_result(inbox):
    store, _, conn, owner = inbox
    task_id, run_id = uuid4(), uuid4()
    await conn.execute(
        "INSERT INTO memory.automations(id,name,user_id) VALUES ($1,$2,$3)",
        task_id,
        "Monthly review",
        owner,
    )
    await conn.execute(
        "INSERT INTO memory.automation_runs VALUES ($1,$2,$3,$4,NULL)",
        run_id,
        owner,
        task_id,
        "running",
    )
    tx = conn.transaction()
    await tx.start()
    await conn.execute(
        "UPDATE memory.automation_runs SET status='succeeded' WHERE id=$1", run_id
    )
    await tx.rollback()
    assert not (await store.list_page(owner)).items
    await conn.execute(
        "UPDATE memory.automation_runs SET status='succeeded' WHERE id=$1", run_id
    )
    await conn.execute(
        "UPDATE memory.automation_runs SET status='succeeded' WHERE id=$1", run_id
    )
    page = await store.list_page(owner)
    assert len(page.items) == 1
    assert page.items[0].body == "Monthly review"
    await conn.execute("DELETE FROM memory.automations WHERE id=$1", task_id)


@pytest.mark.asyncio
async def test_threshold_recovery_and_escalation_do_not_repeat(inbox):
    store, runtime, _, owner = inbox
    for level in [80, 80, 100, 80, 100]:
        await publish_threshold(
            runtime,
            owner,
            source="budget:2026-10",
            level=level,
            event=event(f"budget:2026-10:{level}", "budget"),
        )
    assert len((await store.list_page(owner)).items) == 2
    await publish_threshold(
        runtime,
        owner,
        source="budget:2026-11",
        level=80,
        event=event("budget:2026-11:80", "budget"),
    )
    assert len((await store.list_page(owner)).items) == 3


def test_threshold_handles_no_limit_and_skipped_levels():
    assert threshold_level(79, 100) == 0
    assert threshold_level(80, 100) == 80
    assert threshold_level(120, 100) == 100
    assert threshold_level(10, 0) == 0


@pytest.mark.asyncio
async def test_deleted_event_cannot_be_resurrected_by_retry(inbox):
    store, _, _, owner = inbox
    await store.publish(owner, event())
    item = (await store.list_page(owner)).items[0]
    await store.update_state(owner, [item.id], {"deleted_at": datetime.now(UTC)})
    await store.publish(owner, event())
    assert not (await store.list_page(owner)).items
    assert (await store.list_page(owner)).unread_count == 0


@pytest.mark.asyncio
async def test_snooze_visibility_expiry_favorites_and_actor_scope(inbox):
    from datetime import timedelta

    store, _, conn, owner = inbox
    await store.publish(owner, event())
    item = (await store.list_page(owner)).items[0]
    await store.update_state("other", [item.id], {"favorite": True})
    assert not (await store.list_page(owner, favorite=True)).items
    await store.mark_read(owner, [item.id])
    await store.update_state(
        owner,
        [item.id],
        {"favorite": True, "snoozed_until": datetime.now(UTC) + timedelta(hours=1)},
    )
    assert not (await store.list_page(owner)).items
    assert (await store.list_page(owner)).unread_count == 0
    snoozed = await store.list_page(owner, show_snoozed=True, favorite=True)
    assert len(snoozed.items) == 1
    assert snoozed.items[0].read_at is None
    await conn.execute(
        "UPDATE memory.notifications SET snoozed_until=NOW()-INTERVAL '1 second' "
        "WHERE id=$1",
        item.id,
    )
    assert (await store.list_page(owner)).unread_count == 1
    assert (await store.list_page(owner)).items[0].id == item.id


def test_memory_projection_recovers_every_published_commit(tmp_path):
    import subprocess

    from vestry.notifications.monitor import memory_batch

    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-C",
                str(tmp_path),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.test",
                *args,
            ]
        )

    git("init", "-q")
    git("commit", "--allow-empty", "-qm", "initial")
    baseline, events = memory_batch(tmp_path, None)
    assert events == []
    topic = tmp_path / "knowledge" / "preferences" / "currency.md"
    topic.parent.mkdir(parents=True)
    for value in ["HKD", "USD"]:
        from vestry.memories.wiki import WikiMetadata, encode_page

        topic.write_text(
            encode_page(
                WikiMetadata(
                    id="preferences/currency",
                    title=f"Currency {value}",
                    summary="Currency preference",
                ),
                value,
            )
        )
        git("add", "knowledge")
        git("commit", "-qm", "publish")
    cursor, events = memory_batch(tmp_path, baseline)
    assert len(events) == 2
    assert [event.title for event in events] == ["Currency HKD", "Currency USD"]
    assert len({entry.event_key for entry in events}) == 2
    assert all(entry.href == "/memory?topic=preferences%2Fcurrency" for entry in events)
    assert memory_batch(tmp_path, cursor)[1] == []
    _, historical = memory_batch(tmp_path, None, history=True)
    assert [event.event_key for event in historical] == [
        event.event_key for event in events
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("last_failure", ["none", "missing_fx", "storage"])
async def test_every_subscription_occurrence_enqueues_in_posting_transaction(
    monkeypatch,
    last_failure,
):
    from datetime import date
    from decimal import Decimal
    from unittest.mock import AsyncMock, Mock

    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    from vestry.domain.fx import MissingFxRatesError
    from vestry.ledger.models import AutomationEventOutboxModel
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

    ledger, subscription = uuid4(), uuid4()
    row = SimpleNamespace(
        id=subscription,
        name="Monthly",
        amount=Decimal("10"),
        currency="HKD",
        account_id=uuid4(),
    )
    added = []
    inside = False

    @asynccontextmanager
    async def nested():
        nonlocal inside
        inside = True
        try:
            yield
        finally:
            inside = False

    def add(value):
        assert inside, "Outbox must share the posting transaction"
        added.append(value)

    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [row])
            )
        ),
        get=AsyncMock(return_value=SimpleNamespace(ledger_id=ledger)),
        begin_nested=nested,
        add=add,
    )

    @asynccontextmanager
    async def scope():
        yield session

    module = "vestry.ledger.repositories.subscription"
    monkeypatch.setattr(f"{module}.session_scope", scope)
    monkeypatch.setattr(
        f"{module}.load_subscription_schedule_states",
        AsyncMock(return_value={subscription: ([], [], [])}),
    )
    monkeypatch.setattr(
        f"{module}.project_schedule",
        lambda **_: SimpleNamespace(
            outstanding=[SimpleNamespace(occurrence_key=str(n)) for n in (1, 2, 3)]
        ),
    )
    repo = LedgerSubscriptionRepository(
        owner_user_id="owner",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: None)
    monkeypatch.setattr(repo, "_get_fx_service", lambda: None)
    payments = [
        {
            "subscription_id": str(subscription),
            "transaction_id": str(uuid4()),
            "name": "Monthly",
            "currency": "HKD",
            "amount": "10",
            "posted_date": f"2026-0{n}-01",
        }
        for n in (1, 2, 3)
    ]
    log = Mock()
    monkeypatch.setattr(f"{module}.logger", log)
    outcomes = list(payments)
    if last_failure == "missing_fx":
        outcomes[-1] = MissingFxRatesError([{"from": "AUD", "to": "EUR"}])
    elif last_failure == "storage":
        outcomes[-1] = OSError("Ledger write failed")
    monkeypatch.setattr(repo, "_post_occurrence", AsyncMock(side_effect=outcomes))
    result = await repo.run_auto_post(as_of=date(2026, 3, 1))
    assert result["failure_count"] == int(last_failure != "none")
    assert log.exception.call_count == int(last_failure == "storage")
    assert (
        result["posted_count"] == len(added) == len(payments) - result["failure_count"]
    )
    assert all(isinstance(item, AutomationEventOutboxModel) for item in added)
    assert {item.source_ref for item in added} == {
        item["transaction_id"] for item in payments[: len(added)]
    }


@pytest.mark.asyncio
async def test_next_cycle_reads_current_schedule_in_account_timezone(monkeypatch):
    from unittest.mock import AsyncMock

    from vestry.application.services.profiles import ProfileService
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
    from vestry.presentation.routers import notifications as routes

    monkeypatch.setattr(routes, "get_runtime_store", lambda: None)
    monkeypatch.setattr(routes, "get_market_data_engine", lambda: None)
    monkeypatch.setattr(
        NotificationStore,
        "source",
        AsyncMock(return_value={"category": "subscription", "source_id": "schedule-1"}),
    )
    get = AsyncMock(return_value={"next_due_date": "2099-12-01"})
    monkeypatch.setattr(LedgerSubscriptionRepository, "get_by_id", get)
    monkeypatch.setattr(
        ProfileService, "get_timezone", AsyncMock(return_value="Asia/Hong_Kong")
    )
    result = await routes.notification_next_cycle(1, SimpleNamespace(actor="owner"))
    get.assert_awaited_once_with("schedule-1")
    assert result.at.isoformat() == "2099-12-01T09:00:00+08:00"
    get.return_value = {"next_due_date": None}
    assert (
        await routes.notification_next_cycle(1, SimpleNamespace(actor="owner"))
    ).at is None


@pytest.mark.asyncio
async def test_history_replay_preserves_states_and_event_chronology(inbox):
    from datetime import timedelta

    from vestry.notifications.monitor import sync_history

    store, runtime, conn, owner = inbox
    for source in ("recurring", "memory"):
        await conn.execute(
            "INSERT INTO memory.notification_source_cursors VALUES ($1,$2,'done')",
            owner,
            f"history-v2:{source}"
            if source in ("memory", "recurring")
            else f"history-v1:{source}",
        )
    task_id, run_id = uuid4(), uuid4()
    await conn.execute(
        "INSERT INTO memory.automations VALUES ($1,$2)", task_id, "History"
    )
    await conn.execute(
        "INSERT INTO memory.automation_runs VALUES ($1,$2,$3,$4,$5)",
        run_id,
        owner,
        task_id,
        "succeeded",
        datetime.now(UTC) - timedelta(days=30),
    )
    await store.publish(owner, event("live"))
    await sync_history(runtime, owner, None)
    page = await store.list_page(owner, limit=1)
    assert page.items[0].event_key == "live"
    assert page.unread_count == 1
    history = (await store.list_page(owner, before=page.next_cursor)).items
    assert len(history) == 1
    assert history[0].read_at is not None
    await store.mark_read(owner, [history[0].id], read=False)
    await conn.execute(
        "DELETE FROM memory.notification_source_cursors "
        "WHERE user_id=$1 AND source='history-v1:automation'",
        owner,
    )
    await sync_history(runtime, owner, None)
    page = await store.list_page(owner)
    assert len(page.items) == 2
    assert page.unread_count == 2
    await conn.execute("DELETE FROM memory.automations WHERE id=$1", task_id)


@pytest.mark.asyncio
async def test_memory_notification_diff_is_revision_pinned_and_owner_scoped(
    inbox, tmp_path, monkeypatch
):
    from fastapi import HTTPException

    from vestry.memories.publication import _git, published_revision_changes
    from vestry.memories.wiki import WikiMetadata, encode_page
    from vestry.presentation.dependencies import providers
    from vestry.presentation.routers import notifications

    store, runtime, _, owner = inbox
    root = tmp_path / "memories"
    root.mkdir()
    _git(root, "init", "-q")
    topic = root / "knowledge/preferences/currency.md"
    topic.parent.mkdir(parents=True)
    for value in ("HKD", "USD"):
        topic.write_text(
            encode_page(
                WikiMetadata(
                    id="preferences/currency", title="Currency", summary="Preference"
                ),
                value,
            )
        )
        _git(root, "add", ".")
        _git(root, "commit", "-qm", value)
        if value == "HKD":
            first = _git(root, "rev-parse", "HEAD").decode().strip()
    assert published_revision_changes(root, first)[0]["kind"] == "added"
    commit = _git(root, "rev-parse", "HEAD").decode().strip()
    await store.publish(owner, event(f"memory:{commit}", category="memory"))
    item = (await store.list_page(owner)).items[0]
    monkeypatch.setattr(notifications, "get_runtime_store", lambda: runtime)
    monkeypatch.setattr(
        providers, "get_memories", lambda: SimpleNamespace(home=lambda _uid: tmp_path)
    )
    changes = await notifications.notification_memory_changes(
        item.id, SimpleNamespace(actor=owner)
    )
    assert "-HKD" in changes[0]["diff"] and "+USD" in changes[0]["diff"]
    with pytest.raises(HTTPException) as denied:
        await notifications.notification_memory_changes(
            item.id, SimpleNamespace(actor="other")
        )
    assert denied.value.status_code == 404
    await store.mark_read(owner, [item.id])
    await store.publish(
        owner,
        event(f"memory:{commit}", category="memory").model_copy(
            update={"title": "Currency"}
        ),
    )
    updated = (await store.list_page(owner)).items[0]
    assert updated.title == "Currency" and updated.read_at is not None


@pytest.mark.asyncio
async def test_payment_snapshot_backfill_preserves_read_state_and_historical_price(
    inbox,
):
    from datetime import date

    store, _, _, owner = inbox
    await store.publish(owner, event())
    original = (await store.list_page(owner)).items[0]
    await store.mark_read(owner, [original.id])
    snapshot = event().model_copy(
        update={
            "title": "ChatGPT",
            "payment_amount": 200.0,
            "payment_currency": "USD",
            "payment_date": date(2026, 10, 20),
        }
    )
    await store.publish(owner, snapshot)
    await store.publish(owner, snapshot.model_copy(update={"payment_amount": 250.0}))
    page = await store.list_page(owner)
    assert len(page.items) == 1
    assert page.items[0].payment_amount == 200
    assert page.items[0].payment_date == date(2026, 10, 20)
    assert page.items[0].read_at is not None


@pytest.mark.asyncio
async def test_notification_mutations_return_authoritative_unread_count(monkeypatch):
    from unittest.mock import AsyncMock

    from vestry.presentation.routers import notifications as routes

    monkeypatch.setattr(routes, "get_runtime_store", lambda: None)
    mark = AsyncMock(return_value=0)
    state = AsyncMock(return_value=2)
    monkeypatch.setattr(NotificationStore, "mark_read", mark)
    monkeypatch.setattr(NotificationStore, "update_state", state)
    user = SimpleNamespace(actor="owner")
    result = await routes.mark_notifications_read(
        routes.NotificationReadUpdate(ids=[1]), user
    )
    assert result.unread_count == 0
    mark.assert_awaited_once_with("owner", [1], read=True)
    result = await routes.update_notifications(
        routes.NotificationStateUpdate(ids=[2], delete=True), user
    )
    assert result.unread_count == 2
    assert state.await_args.args[:2] == ("owner", [2])


@pytest.mark.asyncio
async def test_budget_notification_waits_for_fx_and_surfaces_storage_defects(
    monkeypatch,
):
    from unittest.mock import AsyncMock

    from vestry.domain.fx import MissingFxRatesError
    from vestry.notifications import monitor

    get_plan = AsyncMock(
        side_effect=[
            MissingFxRatesError([{"from": "AUD", "to": "EUR"}]),
            RuntimeError("storage unavailable"),
        ]
    )
    monkeypatch.setattr(monitor.BudgetPlanService, "get_plan", get_plan)
    publish = AsyncMock()
    monkeypatch.setattr(monitor, "publish_threshold", publish)
    await monitor.sync_budget(None, "owner", object())
    with pytest.raises(RuntimeError, match="storage unavailable"):
        await monitor.sync_budget(None, "owner", object())
    publish.assert_not_awaited()
