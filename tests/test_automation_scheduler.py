from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from vestry.attribution.contracts import AnswerDocument
from vestry.automation.capabilities import (
    AutomationCapability,
    AutomationCapabilityCatalog,
)
from vestry.automation.models import AutomationRunStatus, AutomationRunTrigger
from vestry.automation.output import build_automation_run_result
from vestry.automation.scheduler import AutomationDispatchRequest, AutomationScheduler
from vestry.automation.service import AutomationService
from vestry.automation.session_identity import automation_attempt_session_id
from vestry.automation.triggers import schedule_trigger
from vestry.ledger.tenancy import get_ledger_owner_user_id, ledger_owner_scope


@pytest.mark.asyncio
async def test_scheduler_loop_survives_a_transient_tick_failure() -> None:
    stop = asyncio.Event()

    class FlakyService:
        def __init__(self) -> None:
            self.calls = 0

        async def materialize_due_runs(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("database temporarily unavailable")
            stop.set()
            return []

        async def recover_expired_leases(self, **_kwargs):
            return []

        async def claim_next_run(self, **_kwargs):
            return None

    service = FlakyService()

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        return True

    scheduler = AutomationScheduler(
        service=service,  # type: ignore[arg-type]
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id="user-1",
        poll_interval_seconds=0.001,
    )

    await asyncio.wait_for(scheduler.run_forever(stop=stop), timeout=1)

    assert service.calls == 2


@pytest.mark.asyncio
async def test_pool_outage_backs_off_despite_wakes_and_resets_on_recovery(monkeypatch):
    from sqlalchemy.exc import TimeoutError as PoolTimeout

    from vestry.automation import scheduler as module
    from vestry.infrastructure import sentry_event_policy

    stop = asyncio.Event()
    scheduler = AutomationScheduler(
        service=Mock(),
        dispatcher=AsyncMock(),
        worker_id="worker",
        poll_interval_seconds=5,
        max_dispatches_per_cycle=1,
        dispatch_batch_delay_seconds=0,
    )
    ticks = iter([PoolTimeout] * 6 + [None, PoolTimeout, None, RuntimeError, None])
    delays = []

    async def run_once(**_):
        failure = next(ticks, StopIteration)
        if failure is StopIteration:
            stop.set()
        elif failure:
            scheduler.wake()
            raise failure("test")
        return object()

    async def wait_for_retry(waiter, *, timeout):
        waiter.close()
        delays.append(timeout)
        raise TimeoutError

    logs = Mock()
    recovered = Mock()
    monkeypatch.setattr(scheduler, "run_once", run_once)
    monkeypatch.setattr(module.asyncio, "wait_for", wait_for_retry)
    monkeypatch.setattr(module, "logger", logs)
    monkeypatch.setattr(sentry_event_policy, "recovered", recovered)
    await scheduler.run_forever(stop=stop)

    assert delays == [5, 10, 20, 40, 60, 60, 5, 5]
    assert logs.warning.call_count == 2
    assert logs.exception.call_count == 6
    assert recovered.call_count == 3
    recovered.assert_called_with("automation_scheduler_tick_failed")


@pytest.mark.asyncio
async def test_cancelling_idle_scheduler_joins_both_waiters(monkeypatch):
    scheduler = AutomationScheduler(
        service=AsyncMock(),
        dispatcher=AsyncMock(),
        worker_id="worker",
        poll_interval_seconds=60,
    )
    monkeypatch.setattr(scheduler, "run_once", AsyncMock(return_value=None))
    entered_idle_wait = asyncio.Event()
    children = []
    wait = asyncio.wait

    async def observe_wait(tasks, **kwargs):
        children.extend(tasks)
        entered_idle_wait.set()
        return await wait(tasks, **kwargs)

    monkeypatch.setattr(asyncio, "wait", observe_wait)
    task = asyncio.create_task(scheduler.run_forever(stop=asyncio.Event()))
    try:
        await asyncio.wait_for(entered_idle_wait.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(children) == 2
        assert all(child.cancelled() for child in children)
    finally:
        for pending in (task, *children):
            pending.cancel()
        await asyncio.gather(task, *children, return_exceptions=True)


@pytest.mark.asyncio
async def test_scheduler_wake_interrupts_the_idle_poll_wait() -> None:
    stop = asyncio.Event()

    class WakeableService:
        def __init__(self) -> None:
            self.calls = 0

        async def materialize_due_runs(self, **_kwargs):
            return []

        async def recover_expired_leases(self, **_kwargs):
            return []

        async def claim_next_run(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                return None
            stop.set()
            return None

    service = WakeableService()

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        raise AssertionError("no run should be dispatched")

    scheduler = AutomationScheduler(
        service=service,  # type: ignore[arg-type]
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id="user-1",
        poll_interval_seconds=60,
    )
    task = asyncio.create_task(scheduler.run_forever(stop=stop))
    await asyncio.sleep(0)

    scheduler.wake()

    await asyncio.wait_for(task, timeout=1)
    assert service.calls == 2


@pytest.mark.asyncio
async def test_scheduler_drains_ready_work_before_entering_idle_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = asyncio.Event()
    scheduler = AutomationScheduler(
        service=object(),  # type: ignore[arg-type]
        dispatcher=object(),  # type: ignore[arg-type]
        worker_id="worker-1",
        poll_interval_seconds=60,
    )
    calls = 0

    async def run_once(*, relay_events: bool = True):
        nonlocal calls
        assert relay_events is (calls == 0)
        calls += 1
        if calls <= 2:
            return object()
        stop.set()
        return None

    monkeypatch.setattr(scheduler, "run_once", run_once)

    await asyncio.wait_for(scheduler.run_forever(stop=stop), timeout=1)

    assert calls == 3


@pytest.mark.asyncio
async def test_scheduler_throttles_each_batch_when_recovering_a_backlog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = asyncio.Event()
    first_dispatch = asyncio.Event()
    scheduler = AutomationScheduler(
        service=object(),  # type: ignore[arg-type]
        dispatcher=object(),  # type: ignore[arg-type]
        worker_id="worker-1",
        poll_interval_seconds=60,
        max_dispatches_per_cycle=1,
        dispatch_batch_delay_seconds=0.05,
    )
    calls = 0

    async def run_once(*, relay_events: bool = True):
        nonlocal calls
        assert isinstance(relay_events, bool)
        calls += 1
        if calls == 1:
            first_dispatch.set()
            return object()
        stop.set()
        return None

    monkeypatch.setattr(scheduler, "run_once", run_once)

    task = asyncio.create_task(scheduler.run_forever(stop=stop))
    await asyncio.wait_for(first_dispatch.wait(), timeout=1)
    await asyncio.sleep(0.01)
    assert calls == 1

    await asyncio.wait_for(task, timeout=1)
    assert calls == 2


@pytest.mark.asyncio
async def test_calendar_insights_skip_chat_backlog_throttle(monkeypatch) -> None:
    stop = asyncio.Event()
    scheduler = AutomationScheduler(
        service=object(), dispatcher=object(), worker_id="insight-worker",
        max_dispatches_per_cycle=1, dispatch_batch_delay_seconds=60,
    )
    calls = 0
    request = AutomationDispatchRequest(
        automation_id=uuid4(), automation_run_id=uuid4(), attempt_id=uuid4(),
        chat_run_id="test", session_id="test", user_id="test", instruction="test",
        provider="deepseek", model="deepseek-flash", options={}, web_search=False,
        skill_ids=(), enabled_tool_names=(), grant_snapshot=(),
        trigger=AutomationRunTrigger.MANUAL, scheduled_for=None,
        automation_kind="system", input_scope={"kind": "daily_transactions"},
    )

    async def run_once(**_kwargs):
        nonlocal calls
        calls += 1
        if calls == 8:
            stop.set()
        return request

    monkeypatch.setattr(scheduler, "run_once", run_once)
    await asyncio.wait_for(scheduler.run_forever(stop=stop), timeout=1)
    assert calls == 8


@pytest.mark.asyncio
async def test_scheduler_relays_events_once_while_draining_ready_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = asyncio.Event()
    relay = AsyncMock(return_value=0)
    scheduler = AutomationScheduler(
        service=object(),  # type: ignore[arg-type]
        dispatcher=object(),  # type: ignore[arg-type]
        worker_id="worker-1",
        poll_interval_seconds=60,
        event_relay=relay,
    )
    dispatches = 0

    async def dispatch_once(*, relay_events: bool = True):
        nonlocal dispatches
        if relay_events:
            await relay()
        dispatches += 1
        if dispatches <= 2:
            return object()
        stop.set()
        return None

    monkeypatch.setattr(scheduler, "run_once", dispatch_once)

    await asyncio.wait_for(scheduler.run_forever(stop=stop), timeout=1)

    relay.assert_awaited_once()


@pytest.mark.asyncio
async def test_offline_scheduler_delivers_outbox_without_discovering_owners():
    service = AsyncMock()
    relay = AsyncMock()
    scheduler = AutomationScheduler(
        service=service,
        dispatcher=AsyncMock(),
        event_relay=relay,
        worker_id="worker",
        online_user_ids=tuple,
    )
    assert await scheduler.run_once() is None
    relay.assert_awaited_once()
    service.list_runnable_user_ids.assert_not_awaited()


@pytest.mark.asyncio
async def test_global_scheduler_discovers_owner_before_scoped_claims() -> None:
    calls: list[tuple[str, str | None]] = []

    class OwnerAwareService:
        async def list_runnable_user_ids(self, **_kwargs):
            calls.append(("discover", get_ledger_owner_user_id()))
            return ["owner-1"]

        async def recover_expired_leases(self, **_kwargs):
            calls.append(("recover", get_ledger_owner_user_id()))
            return []

        async def materialize_due_runs(self, **_kwargs):
            calls.append(("materialize", get_ledger_owner_user_id()))
            return []

        async def claim_next_run(self, **_kwargs):
            calls.append(("claim", get_ledger_owner_user_id()))
            return None

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        raise AssertionError("no run should be dispatched")

    scheduler = AutomationScheduler(
        service=OwnerAwareService(),  # type: ignore[arg-type]
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=None,
    )

    assert await scheduler.run_once() is None
    assert calls == [
        ("discover", None),
        ("recover", "owner-1"),
        ("materialize", "owner-1"),
        ("claim", "owner-1"),
    ]


@pytest.mark.asyncio
async def test_scheduler_expands_canonical_deepseek_low_without_glm_aliasing() -> None:
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    run_id = uuid4()
    automation_id = uuid4()
    attempt_id = uuid4()
    service = AsyncMock()
    service.recover_expired_leases.return_value = []
    service.materialize_due_runs.return_value = []
    service.claim_next_run.return_value = SimpleNamespace(
        automation_name="Low effort brief",
        automation_kind="user",
        run=SimpleNamespace(
            id=run_id,
            automation_id=automation_id,
            user_id="user-1",
            instruction_snapshot="Summarize recent activity.",
            config_snapshot={
                "provider": "deepseek",
                "model": "deepseek-v4-flash-vision-exp",
                "options": {
                    "mode": "deepseek-v4-flash-vision-exp-effort-low"
                },
            },
            grants_snapshot=(),
            trigger_evidence_snapshot=(),
            trigger=AutomationRunTrigger.MANUAL,
            scheduled_for=None,
        ),
        attempt=SimpleNamespace(
            id=attempt_id,
            attempt_no=1,
            started_at=now,
            chat_run_id="automation-attempt:low",
            session_id="automation-session:low",
        ),
    )
    dispatcher = AsyncMock(return_value=True)

    request = await AutomationScheduler(
        service=service,
        dispatcher=dispatcher,
        worker_id="worker-1",
        user_id="user-1",
        clock=lambda: now,
    ).run_once()

    assert request is not None
    assert request.provider == "deepseek"
    assert request.model == "deepseek-v4-flash-vision-exp"
    assert request.options == {
        "mode": "deepseek-v4-flash-vision-exp-effort-low",
        "thinking": True,
        "reasoning_effort": "low",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    (
        {},
        {"mode": "deepseek-v4-pro-effort-low"},
        {"mode": "deepseek-v4-flash-vision-exp-effort-medium"},
        {"mode": "not-a-mode"},
    ),
)
async def test_scheduler_durably_fails_invalid_canonical_model_config(
    options: dict[str, str],
) -> None:
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AsyncMock()
    service.recover_expired_leases.return_value = []
    service.materialize_due_runs.return_value = []
    service.claim_next_run.return_value = SimpleNamespace(
        automation_name="Invalid model config",
        run=SimpleNamespace(
            id=uuid4(),
            automation_id=uuid4(),
            user_id="user-1",
            instruction_snapshot="Summarize recent activity.",
            config_snapshot={
                "provider": "deepseek",
                "model": "deepseek-v4-flash-vision-exp",
                "options": options,
            },
            grants_snapshot=(),
            trigger_evidence_snapshot=(),
            trigger=AutomationRunTrigger.MANUAL,
            scheduled_for=None,
        ),
        attempt=SimpleNamespace(
            id=uuid4(),
            attempt_no=1,
            started_at=now,
            chat_run_id="automation-attempt:invalid-config",
            session_id="automation-session:invalid-config",
        ),
    )
    dispatcher = AsyncMock(return_value=True)

    request = await AutomationScheduler(
        service=service,
        dispatcher=dispatcher,
        worker_id="worker-1",
        user_id="user-1",
        clock=lambda: now,
    ).run_once()

    assert request is None
    dispatcher.assert_not_awaited()
    service.fail_attempt.assert_awaited_once()
    failure = service.fail_attempt.await_args.kwargs
    assert failure["chat_run_id"] == "automation-attempt:invalid-config"
    assert failure["retryable"] is False
    assert "Automation configuration error" in failure["error"]


@pytest.mark.asyncio
async def test_scheduler_claims_a_run_and_dispatches_its_frozen_chat_request(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (
                AutomationCapability(
                    name="get_net_worth",
                    is_read_only=False,
                ),
            )
        ),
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
            execution_config={
                "provider": "gemini",
                "model": "gemini-3.5-flash",
                "options": {"temperature": 0.2},
                "web_search": True,
                "skill_ids": ["financial-review"],
                "enabled_tool_names": ["get_net_worth"],
            },
        )
        queued = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )

    expected_session_id = automation_attempt_session_id(
        automation_id=automation.id,
        run_id=queued.id,
        attempt_no=1,
    )
    dispatched: list[AutomationDispatchRequest] = []

    async def dispatch(request: AutomationDispatchRequest) -> bool:
        dispatched.append(request)
        return True

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    )

    request = await scheduler.run_once()

    assert request is dispatched[0]
    assert request.automation_id == automation.id
    assert request.automation_name == "Daily review"
    assert request.automation_run_id == queued.id
    assert request.chat_run_id == f"automation-attempt:{request.attempt_id}"
    assert request.session_id == expected_session_id
    assert not hasattr(automation, "session_id")
    assert request.instruction == "Review my finances."
    assert request.provider == "gemini"
    assert request.model == "gemini-3.5-flash"
    assert request.options == {
        "mode": "gemini-thinking",
        "temperature": 0.2,
    }
    assert request.web_search is True
    assert request.skill_ids == ("financial-review",)
    assert request.enabled_tool_names == ("get_net_worth",)
    assert request.grant_snapshot[0]["tool_name"] == "get_net_worth"
    assert request.trigger == "manual"


@pytest.mark.asyncio
async def test_chat_run_completed_marks_attempt_and_run_succeeded(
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
        )
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        return True

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    )
    request = await scheduler.run_once()
    assert request is not None
    result = build_automation_run_result(
        AnswerDocument.create(
            document_id="automation-document-1",
            revision=1,
            visibility="user",
            blocks=(),
            plain_text=(
                "# Daily financial review\n\n"
                "Cash flow remains healthy, with one payment to monitor."
            ),
        )
    )

    with ledger_owner_scope(user_id):
        await service.handle_chat_runtime_event(
            chat_run_id=request.chat_run_id,
            event_type="run_completed",
            result=result,
            now=now,
        )
        replayed = await service.complete_attempt(
            chat_run_id=request.chat_run_id,
            result=result,
            now=now,
        )
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert len(runs) == 1
    assert runs[0].status == "succeeded"
    assert runs[0].completed_at == now
    assert runs[0].lease_owner is None
    assert runs[0].result == result
    assert replayed.result == result


@pytest.mark.asyncio
async def test_non_retryable_chat_failure_does_not_requeue_automation(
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
        )
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        return True

    request = await AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    ).run_once()
    assert request is not None

    with ledger_owner_scope(user_id):
        await service.handle_chat_runtime_event(
            chat_run_id=request.chat_run_id,
            event_type="run_failed",
            error="Answer finalization failed",
            retryable=False,
            now=now,
        )
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert runs[0].status == "failed"
    assert runs[0].attempts[0].status == "failed"
    assert runs[0].available_at == now
    assert runs[0].completed_at == now


@pytest.mark.asyncio
async def test_retry_queue_does_not_mark_finished_attempt_chat_as_processing(
    automation_db,
) -> None:
    memory, store, user_id = automation_db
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
        )
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        return True

    request = await AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    ).run_once()
    assert request is not None

    await memory.register_session(
        request.session_id,
        user_id=user_id,
        title=automation.name,
        source_kind="automation",
        automation_id=str(request.automation_id),
        automation_name=automation.name,
        automation_run_id=str(request.automation_run_id),
        automation_attempt_id=str(request.attempt_id),
    )
    with ledger_owner_scope(user_id):
        queued = await service.handle_chat_runtime_event(
            chat_run_id=request.chat_run_id,
            event_type="run_failed",
            error="Temporary provider failure",
            retryable=True,
            now=now,
        )
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )
    summaries = await memory.get_session_summaries(user_id=user_id)
    summary = next(
        item for item in summaries if item["session_id"] == request.session_id
    )

    assert queued is not None
    assert queued.status == "queued"
    assert runs[0].attempts[0].status == "failed"
    assert summary["is_processing"] is False


@pytest.mark.asyncio
async def test_dispatch_rejection_requeues_first_retry_after_one_minute(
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
        )
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def reject(_request: AutomationDispatchRequest) -> bool:
        return False

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=reject,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    )
    await scheduler.run_once()

    with ledger_owner_scope(user_id):
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert runs[0].status == "queued"
    assert runs[0].attempt_count == 1
    assert runs[0].available_at == datetime(2026, 7, 10, 0, 1, tzinfo=timezone.utc)
    assert runs[0].error == "dispatcher rejected Automation run"


@pytest.mark.asyncio
async def test_run_fails_after_three_backoff_retries(automation_db) -> None:
    _memory, store, user_id = automation_db
    current = {"value": datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)}
    service = AutomationService(store=store, clock=lambda: current["value"])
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
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def reject(_request: AutomationDispatchRequest) -> bool:
        return False

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=reject,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: current["value"],
    )
    for minute in (0, 1, 6, 21):
        current["value"] = datetime(2026, 7, 10, 0, minute, tzinfo=timezone.utc)
        await scheduler.run_once()

    with ledger_owner_scope(user_id):
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert runs[0].status == "failed"
    assert runs[0].attempt_count == 4
    assert runs[0].completed_at == current["value"]


@pytest.mark.asyncio
async def test_tool_permission_request_pauses_the_automation_for_review(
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
        )
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        return True

    request = await AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    ).run_once()
    assert request is not None

    with ledger_owner_scope(user_id):
        await service.handle_chat_runtime_event(
            chat_run_id=request.chat_run_id,
            event_type="tool_permission_request",
            error="ledger write requires approval",
            now=now,
        )
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )
        paused = await service.get_automation(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert runs[0].status == "needs_approval"
    assert runs[0].error == "ledger write requires approval"
    assert paused.status == "paused"
    assert paused.pause_reason == "needs_approval"
    assert paused.next_run_at is None


@pytest.mark.asyncio
async def test_expired_worker_lease_is_recovered_into_retry_queue(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    current = {"value": datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)}
    service = AutomationService(store=store, clock=lambda: current["value"])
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
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        return True

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: current["value"],
    )
    assert await scheduler.run_once() is not None
    current["value"] = datetime(2026, 7, 10, 0, 6, tzinfo=timezone.utc)

    assert await scheduler.run_once() is None

    with ledger_owner_scope(user_id):
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )
    assert runs[0].status == "queued"
    assert runs[0].available_at == datetime(2026, 7, 10, 0, 7, tzinfo=timezone.utc)
    assert runs[0].error == "Automation lease expired"


@pytest.mark.asyncio
async def test_persisted_activity_extends_attempt_lease_before_recovery(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    current = {"value": datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)}
    service = AutomationService(store=store, clock=lambda: current["value"])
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
        await service.run_now(user_id=user_id, automation_id=automation.id)

    async def dispatch(_request: AutomationDispatchRequest) -> bool:
        return True

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: current["value"],
    )
    request = await scheduler.run_once()
    assert request is not None
    with ledger_owner_scope(user_id):
        running_before_heartbeat = (
            await store.list_runs(
                user_id=user_id,
                automation_id=automation.id,
            )
        )[0]
    current["value"] = datetime(2026, 7, 10, 0, 4, tzinfo=timezone.utc)
    with ledger_owner_scope(user_id):
        renewed = await service.touch_attempt(
            chat_run_id=request.chat_run_id,
            now=current["value"],
            lease_expires_at=datetime(2026, 7, 10, 0, 10, tzinfo=timezone.utc),
        )
    current["value"] = datetime(2026, 7, 10, 0, 6, tzinfo=timezone.utc)

    assert renewed is True
    assert await scheduler.run_once() is None
    with ledger_owner_scope(user_id):
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )
    assert runs[0].status == "running"
    assert runs[0].updated_at == running_before_heartbeat.updated_at
    assert (
        runs[0].attempts[0].updated_at
        == running_before_heartbeat.attempts[0].updated_at
    )


@pytest.mark.asyncio
async def test_claim_cancels_a_racing_stale_definition_snapshot(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    service = AutomationService(
        store=store,
        clock=lambda: now,
        capability_catalog_provider=lambda: AutomationCapabilityCatalog(
            (
                AutomationCapability(
                    name="get_net_worth",
                    is_read_only=False,
                ),
            )
        ),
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
            execution_config={"enabled_tool_names": ["get_net_worth"]},
        )
        old_snapshot = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        await service.update_automation(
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

    dispatched: list[AutomationDispatchRequest] = []

    async def dispatch(request: AutomationDispatchRequest) -> bool:
        dispatched.append(request)
        return True

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    )
    assert await scheduler.run_once() is None
    with ledger_owner_scope(user_id):
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    stale = next(run for run in runs if run.id == stale_id)
    assert dispatched == []
    assert stale.status == "cancelled"
    assert stale.error == "definition changed before dispatch"


@pytest.mark.asyncio
async def test_scheduler_does_not_claim_scheduled_work_while_paused(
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
        )
        manual = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )
        paused = await service.pause_automation(
            user_id=user_id,
            automation_id=automation.id,
        )
        scheduled_id = uuid4()
        await store.enqueue_run(
            replace(
                manual,
                id=scheduled_id,
                trigger=AutomationRunTrigger.SCHEDULED,
                occurrence_key=f"scheduled:{scheduled_id}",
                scheduled_for=now,
                definition_version=paused.version,
                status=AutomationRunStatus.QUEUED,
                completed_at=None,
                error=None,
            )
        )

    dispatched: list[AutomationDispatchRequest] = []

    async def dispatch(request: AutomationDispatchRequest) -> bool:
        dispatched.append(request)
        return True

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    )
    assert await scheduler.run_once() is None
    with ledger_owner_scope(user_id):
        runs = await store.list_runs(
            user_id=user_id,
            automation_id=automation.id,
        )

    scheduled = next(run for run in runs if run.id == scheduled_id)
    assert dispatched == []
    assert scheduled.status == "queued"


@pytest.mark.asyncio
async def test_scheduler_allows_manual_run_while_automation_is_paused(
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
        )
        await service.pause_automation(
            user_id=user_id,
            automation_id=automation.id,
        )
        manual = await service.run_now(
            user_id=user_id,
            automation_id=automation.id,
        )

    dispatched: list[AutomationDispatchRequest] = []

    async def dispatch(request: AutomationDispatchRequest) -> bool:
        dispatched.append(request)
        return True

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=dispatch,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: now,
    )
    request = await scheduler.run_once()

    assert request is not None
    assert request.automation_run_id == manual.id
    assert dispatched == [request]


@pytest.mark.asyncio
async def test_failed_one_time_occurrence_pauses_instead_of_staying_inert_active(
    automation_db,
) -> None:
    _memory, store, user_id = automation_db
    current = {"value": datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)}
    service = AutomationService(store=store, clock=lambda: current["value"])
    with ledger_owner_scope(user_id):
        automation = await service.create_automation(
            user_id=user_id,
            name="One-time review",
            instruction="Review my finances once.",
            triggers=schedule_trigger(
                {
                    "kind": "once",
                    "run_at": "2026-07-10T00:01:00+00:00",
                    "timezone": "UTC",
                }
            ),
        )

    async def reject(_request: AutomationDispatchRequest) -> bool:
        return False

    scheduler = AutomationScheduler(
        service=service,
        dispatcher=reject,
        worker_id="worker-1",
        user_id=user_id,
        clock=lambda: current["value"],
    )
    for minute in (1, 2, 7, 22):
        current["value"] = datetime(2026, 7, 10, 0, minute, tzinfo=timezone.utc)
        await scheduler.run_once()

    with ledger_owner_scope(user_id):
        failed = await service.get_automation(
            user_id=user_id,
            automation_id=automation.id,
        )

    assert failed.status == "paused"
    assert failed.pause_reason == "one_time_failed"
    assert failed.next_run_at is None
