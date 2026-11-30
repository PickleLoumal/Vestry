"""Exercise admission through the real worker pipeline, without provider I/O."""

import asyncio
import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from vestry.automation import insight_worker as module
from vestry.automation.models import AutomationRunStatus


@pytest.fixture
async def worker(monkeypatch):
    gate = asyncio.Event()
    started = []

    async def snapshot(request, *_):
        started.append(request.chat_run_id)
        await gate.wait()
        return {}

    monkeypatch.setattr(module, "load_actor_provider_credentials", AsyncMock())
    monkeypatch.setattr(module, "provider_credentials_scope", lambda _: nullcontext())
    monkeypatch.setattr(module, "read_insight_snapshot", snapshot)
    monkeypatch.setattr(module, "generate_insight", AsyncMock(return_value="result"))
    service = SimpleNamespace(complete_insight=AsyncMock(), fail_attempt=AsyncMock())
    instance = module.AutomationInsightWorker(
        service=service, market_data=None, memories=None, on_finished=Mock()
    )
    try:
        yield instance, gate, started
    finally:
        await instance.close()


def request(index):
    return SimpleNamespace(
        user_id="admission-test",
        automation_run_id=str(index),
        chat_run_id=str(index),
        input_scope={"timezone": "UTC", "kind": "daily", "date": "2026-10-22"},
    )


async def fill(instance):
    for index in range(8):
        assert await instance.dispatch(request(index))
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_ninth_run_waits_before_execution_or_timeout(worker, monkeypatch):
    instance, gate, started = worker
    timeout = Mock(wraps=asyncio.timeout)
    monkeypatch.setattr(module.asyncio, "timeout", timeout)
    await fill(instance)
    waiting = asyncio.create_task(instance.dispatch(request(8)))
    await asyncio.sleep(0)
    assert not waiting.done()
    assert len(instance.tasks) == len(started) == timeout.call_count == 8
    gate.set()
    assert await asyncio.wait_for(waiting, 1)
    await asyncio.gather(*instance.tasks)
    assert len(started) == timeout.call_count == 9
    assert instance.service.complete_insight.await_count == 9
    instance.service.fail_attempt.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancelled_waiter_does_not_consume_capacity(worker):
    instance, gate, _ = worker
    await fill(instance)
    waiting = asyncio.create_task(instance.dispatch(request(8)))
    await asyncio.sleep(0)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    gate.set()
    await asyncio.gather(*instance.tasks)
    # Each new dispatch can be accepted synchronously before its coroutine runs.
    for index in range(8):
        assert await instance.dispatch(request(index + 10))
    assert len(instance.tasks) == 8


@pytest.mark.asyncio
async def test_close_rejects_waiting_and_future_dispatch(worker):
    instance, _, started = worker
    await fill(instance)
    waiting = asyncio.create_task(instance.dispatch(request(8)))
    await asyncio.sleep(0)
    await instance.close()
    assert await asyncio.wait_for(waiting, 1) is False
    assert await instance.dispatch(request(9)) is False
    assert len(started) == 8
    assert not instance.tasks
    assert instance.on_finished.call_count == 8


@pytest.mark.asyncio
async def test_cancel_before_coroutine_start_releases_capacity(worker):
    instance, _, started = worker
    for index in range(8):
        assert await instance.dispatch(request(index))
    tasks = tuple(instance.tasks)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert not started
    assert not instance.tasks
    assert instance.on_finished.call_count == 8
    for index in range(8):
        assert await instance.dispatch(request(index + 10))


@pytest.mark.asyncio
async def test_provider_failure_releases_capacity_and_reports_attempt(
    worker, monkeypatch
):
    instance, gate, _ = worker
    monkeypatch.setattr(
        module, "generate_insight", AsyncMock(side_effect=ValueError("provider"))
    )
    gate.set()
    await fill(instance)
    await asyncio.gather(*instance.tasks)
    await asyncio.sleep(0)  # Already-finished tasks still deliver done callbacks.
    assert not instance.tasks
    assert instance.service.fail_attempt.await_count == 8
    instance.service.complete_insight.assert_not_awaited()
    for index in range(8):
        assert await instance.dispatch(request(index + 10))


@pytest.mark.asyncio
async def test_insight_reports_original_error_only_after_retries_exhausted(
    worker, monkeypatch
):
    instance, gate, _ = worker
    failure = ValueError("provider")
    monkeypatch.setattr(module, "generate_insight", AsyncMock(side_effect=failure))
    instance.service.fail_attempt.side_effect = [
        SimpleNamespace(status=status)
        for status in [AutomationRunStatus.QUEUED] * 3 + [AutomationRunStatus.FAILED]
    ]
    captured = []

    def capture(event, **_):
        captured.append((event, sys.exception()))

    monkeypatch.setattr(module.logger, "exception", capture)
    gate.set()
    for index in range(4):
        await instance._execute(request(index))
    assert instance.service.fail_attempt.await_count == 4
    assert captured == [("automation_insight_failed", failure)]
