"""Open/online execution, interruption and ablation controls over canonical owners."""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from vestry.automation.scheduler import AutomationScheduler
from vestry.automation.updates import AutomationUpdateBus
from vestry.memories.config import MemoryConfig
from vestry.memories.service import Memories
from vestry.memories.store import PHASE2, STAGE1, MemoryStore


@pytest.mark.asyncio
async def test_offline_scheduler_does_not_claim_and_ablation_exposes_it():
    service = AsyncMock()
    service.claim_next_run.return_value = None
    online = []
    scheduler = AutomationScheduler(
        service=service,
        dispatcher=AsyncMock(),
        worker_id="worker",
        user_id="actor",
        online_user_ids=lambda: tuple(online),
    )
    for _ in range(3):
        assert await scheduler.run_once() is None
    service.claim_next_run.assert_not_awaited()
    service.recover_expired_leases.assert_not_awaited()
    service.materialize_due_runs.assert_not_awaited()
    online.append("actor")
    await scheduler.run_once()
    service.claim_next_run.assert_awaited_once()
    online.clear()
    # Negative control: removing the availability boundary claims offline work.
    scheduler._online_user_ids = None
    await scheduler.run_once()
    assert service.claim_next_run.await_count == 2


@pytest.mark.asyncio
async def test_presence_is_shared_and_one_disconnect_keeps_other_window_online():
    @asynccontextmanager
    async def connection():
        yield None

    bus = AutomationUpdateBus(connection_factory=connection)
    bus._ensure_listener = AsyncMock()
    listener = AsyncMock()
    bus.set_presence_listener(listener)
    assert bus.authenticated_user_ids() == ()
    async with bus.subscribe(user_id="actor") as first:
        assert bus.authenticated_user_ids() == ("actor",)
        assert bus.online_user_ids() == ()
        await bus.set_online(first, user_id="actor", online=True)
        async with bus.subscribe(user_id="actor") as second:
            await bus.set_online(second, user_id="actor", online=True)
            await bus.set_online(first, user_id="actor", online=False)
            assert bus.online_user_ids() == ("actor",)
            listener.assert_awaited_once_with("actor", True)
        assert bus.online_user_ids() == ()
        assert bus.authenticated_user_ids() == ("actor",)
        assert listener.await_args.args == ("actor", False)
    assert bus.authenticated_user_ids() == ()
    assert listener.await_count == 2


def test_job_interruption_releases_the_lease_without_error_or_retry_cost(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite", clock=lambda: 1000)
    claim = store.claim_stage1("thread", "old-worker", 900, max_running_jobs=1)
    # Ablation baseline: an unexpired abandoned lease prevents an immediate restart.
    assert (
        store.claim_stage1("thread", "next", 900, max_running_jobs=1).status
        == "skipped_running"
    )
    assert store.release_job(STAGE1, "thread", claim.ownership_token)
    pending = store.status()["jobs"][0]
    assert pending["status"] == "pending"
    assert pending["retry_remaining"] == 3
    assert pending["last_error"] is None
    replacement = store.claim_stage1("thread", "next", 900, max_running_jobs=1)
    assert replacement.status == "claimed"
    assert not store.release_job(STAGE1, "thread", claim.ownership_token)
    assert store.finish_stage1(
        "thread", replacement.ownership_token, 900, summary="Fact", slug="fact"
    )
    phase2 = store.claim_phase2("phase2")
    assert store.release_job(PHASE2, "global", phase2.ownership_token)
    assert store.claim_phase2("next-phase2").status == "claimed"


def test_new_input_runs_immediately_and_unchanged_input_does_not_repeat(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite", clock=lambda: 1000)
    first = store.claim_phase2("first")
    assert store.finish_phase2(first.ownership_token, 0, [])
    for _ in range(3):
        assert store.claim_phase2("unchanged").status == "skipped_up_to_date"
    store.enqueue_consolidation(1001)
    assert store.claim_phase2("new-input").status == "claimed"


def test_crash_recovery_does_not_steal_a_live_process_lease(tmp_path, monkeypatch):
    store = MemoryStore(tmp_path / "memory.sqlite", clock=lambda: 1000)

    # Deterministically model liveness instead of relying on an arbitrary PID.
    def live(_pid, _signal):
        return None

    monkeypatch.setattr(os, "kill", live)
    store.claim_stage1("thread", "43210:maintenance", 900, max_running_jobs=1)
    store.recover_abandoned_jobs()
    assert store.status()["jobs"][0]["status"] == "running"

    def dead(_pid, _signal):
        raise ProcessLookupError

    monkeypatch.setattr(os, "kill", dead)
    store.recover_abandoned_jobs()
    assert store.status()["jobs"][0]["status"] == "pending"
    assert (
        store.claim_stage1("thread", "next", 900, max_running_jobs=1).status
        == "claimed"
    )


@pytest.mark.asyncio
async def test_memory_restarts_same_thread_and_deduplicates_concurrent_starts(tmp_path):
    online = ["actor"]
    service = Memories(
        root=tmp_path,
        runtime=None,
        control=None,
        providers=None,
        config=MemoryConfig(),
        online_user_ids=lambda: tuple(online),
    )
    started = asyncio.Event()

    async def maintenance(*_args):
        started.set()
        await asyncio.Event().wait()

    service.run_startup = AsyncMock(side_effect=maintenance)
    service.start("actor", "thread")
    await started.wait()
    service.start("actor", "another-thread")
    assert service.run_startup.await_count == 1
    online.clear()
    await service.set_online("actor", False)
    service.start("actor", "thread")
    assert service.run_startup.await_count == 1
    started.clear()
    online.append("actor")
    service.start("actor", "thread")
    await started.wait()
    assert service.run_startup.await_count == 2
    await service.close()


@pytest.mark.asyncio
async def test_due_schedules_wait_offline_then_merge_missed_occurrences(automation_db):
    from vestry.automation.service import AutomationService
    from vestry.automation.triggers import schedule_trigger
    from vestry.ledger.tenancy import ledger_owner_scope

    _memory, store, owner = automation_db
    current = [datetime(2026, 10, 1, tzinfo=UTC)]
    service = AutomationService(store=store, clock=lambda: current[0])
    with ledger_owner_scope(owner):
        automation = await service.create_automation(
            user_id=owner,
            name="Catch up",
            instruction="Review only.",
            triggers=schedule_trigger(
                {"kind": "cron", "expression": "0 9 * * *", "timezone": "UTC"}
            ),
        )
    online = []
    dispatch = AsyncMock(return_value=True)
    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker",
        user_id=owner,
        clock=lambda: current[0],
        online_user_ids=lambda: tuple(online),
    )
    current[0] = datetime(2026, 10, 5, 10, tzinfo=UTC)
    assert await scheduler.run_once() is None
    with ledger_owner_scope(owner):
        assert await store.list_runs(user_id=owner, automation_id=automation.id) == []
    online.append(owner)
    request = await scheduler.run_once()
    assert request is not None
    for _ in range(3):
        assert await scheduler.run_once() is None
    with ledger_owner_scope(owner):
        runs = await store.list_runs(user_id=owner, automation_id=automation.id)
    assert len(runs) == 1
    assert runs[0].attempt_count == 1
    assert runs[0].error is None
    dispatch.assert_awaited_once()
