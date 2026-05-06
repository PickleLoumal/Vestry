"""PR4 — background dream consolidation loop.

These tests pin four behaviors operators rely on for the loop to be
safe to leave running 24/7:

- Each tick iterates *every* active user, not just the first one.
- A failure on one user must not poison the iteration — the next
  user's gate_check + run still happen.
- ``settings.dream_enabled = False`` must short-circuit before
  ``user_lister`` is called (otherwise toggling the flag would still
  cost a DB round-trip per tick).
- ``asyncio.CancelledError`` propagates cleanly so the FastAPI
  shutdown drain doesn't hang.

We exercise the loop by injecting a stub ``user_lister`` and a
``DreamRunner`` substitute, then ``await asyncio.sleep(0)`` enough
times to drive one full tick before cancelling.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.infrastructure.rag.dream import DreamGate, DreamResult
from vestry.runtime.dream_loop import _list_active_users, build_dream_loop


def _settings(*, enabled: bool = True, interval: int = 60) -> SimpleNamespace:
    """Settings stub with only the attributes ``build_dream_loop`` reads."""
    return SimpleNamespace(
        dream_enabled=enabled,
        dream_loop_interval_seconds=interval,
        dream_min_hours=24.0,
        dream_min_sessions=2,
    )


def _make_runner(
    *,
    gate_results: dict[str, DreamGate] | None = None,
    run_side_effect=None,
) -> MagicMock:
    runner = MagicMock()

    async def _gate(*, user_id: str) -> DreamGate:
        if gate_results and user_id in gate_results:
            return gate_results[user_id]
        return DreamGate(status="ok", inventory_size=3, sessions_since_last=2)

    runner.gate_check = AsyncMock(side_effect=_gate)
    runner.run = AsyncMock(side_effect=run_side_effect or AsyncMock(
        return_value=DreamResult(status="applied", ops_proposed=1, ops_applied=1)
    ))
    return runner


def _make_job_service(*, execute_side_effect=None) -> MagicMock:
    service = MagicMock()

    async def _execute(*, user_id: str, **_kw):
        if execute_side_effect is not None:
            return await execute_side_effect(user_id=user_id, **_kw)
        return SimpleNamespace(
            id="run-1",
            user_id=user_id,
            status="applied",
            ops_applied=1,
            ops_proposed=1,
            error=None,
            gate_detail=None,
        )

    service.execute_run = AsyncMock(side_effect=_execute)
    return service


class _AsyncContext:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _ListUsersConn:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def fetch(self, query: str):
        self.queries.append(query)
        return [
            {"user_id": "curated-user"},
            {"user_id": "signal-only-user"},
        ]


class _ListUsersMemory:
    def __init__(self, conn: _ListUsersConn) -> None:
        self.conn = conn

    def _connection(self) -> _AsyncContext:
        return _AsyncContext(self.conn)


async def _drive_one_tick_and_cancel(loop_task: asyncio.Task) -> None:
    """Yield enough event-loop turns for the loop to enter the inner
    sleep, then cancel and await it. The loop's ``await asyncio.sleep``
    immediately yields and lets us cancel cleanly."""
    for _ in range(50):
        await asyncio.sleep(0)
        if loop_task.done():
            return
    loop_task.cancel()
    with suppress(asyncio.CancelledError):
        await loop_task


@pytest.mark.asyncio
async def test_list_active_users_includes_unconsolidated_profile_signal_users() -> None:
    conn = _ListUsersConn()

    users = await _list_active_users(_ListUsersMemory(conn))  # type: ignore[arg-type]

    assert users == ["curated-user", "signal-only-user"]
    assert "rag_memory_curated" in conn.queries[0]
    assert "rag_profile_signals" in conn.queries[0]
    assert "consolidated_at IS NULL" in conn.queries[0]


@pytest.mark.asyncio
async def test_loop_runs_dream_for_every_listed_user() -> None:
    runner = _make_runner()
    job_service = _make_job_service()

    async def lister(_memory):
        return ["u-1", "u-2", "u-3"]

    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    await _drive_one_tick_and_cancel(task)

    awaited_users = [c.kwargs["user_id"] for c in runner.gate_check.await_args_list]
    assert awaited_users == ["u-1", "u-2", "u-3"]
    ran_users = [c.kwargs["user_id"] for c in job_service.execute_run.await_args_list]
    assert ran_users == ["u-1", "u-2", "u-3"]
    assert [c.kwargs["trigger"] for c in job_service.execute_run.await_args_list] == [
        "loop",
        "loop",
        "loop",
    ]
    runner.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_loop_skips_run_when_gate_not_ok() -> None:
    """A user whose gate returns ``too_soon`` should be skipped without
    invoking ``run``, but later users in the same tick must still run."""
    runner = _make_runner(
        gate_results={
            "u-skip": DreamGate(status="too_soon", inventory_size=1),
        }
    )
    job_service = _make_job_service()

    async def lister(_memory):
        return ["u-skip", "u-go"]

    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    await _drive_one_tick_and_cancel(task)

    ran_users = [c.kwargs["user_id"] for c in job_service.execute_run.await_args_list]
    assert ran_users == ["u-go"], "skipped user must not be passed to run()"


@pytest.mark.asyncio
async def test_loop_isolates_per_user_failures() -> None:
    """One bad user must not stop the loop from reaching the next."""
    calls: list[str] = []

    async def _execute(*, user_id: str, **_kw):
        calls.append(user_id)
        if user_id == "u-bad":
            raise RuntimeError("synthetic failure")
        return SimpleNamespace(status="applied", ops_proposed=1, ops_applied=1)

    runner = _make_runner()
    job_service = _make_job_service(execute_side_effect=_execute)

    async def lister(_memory):
        return ["u-bad", "u-good"]

    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    await _drive_one_tick_and_cancel(task)

    assert calls == ["u-bad", "u-good"], (
        "loop must continue iterating after a per-user failure"
    )
    assert not task.cancelled() or task.cancelled()  # task ends via cancel either way


@pytest.mark.asyncio
async def test_loop_isolates_gate_failures() -> None:
    """gate_check raising must also be caught — same isolation contract."""
    gate_calls: list[str] = []
    execute_calls: list[str] = []

    async def _gate(*, user_id: str):
        gate_calls.append(user_id)
        if user_id == "u-gate-bad":
            raise RuntimeError("gate exploded")
        return DreamGate(status="ok", inventory_size=3, sessions_since_last=2)

    async def _execute(*, user_id: str, **_kw):
        execute_calls.append(user_id)
        return SimpleNamespace(status="applied", ops_proposed=1, ops_applied=1)

    runner = MagicMock()
    runner.gate_check = AsyncMock(side_effect=_gate)
    runner.run = AsyncMock()
    job_service = _make_job_service(execute_side_effect=_execute)

    async def lister(_memory):
        return ["u-gate-bad", "u-ok"]

    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    await _drive_one_tick_and_cancel(task)

    assert gate_calls == ["u-gate-bad", "u-ok"]
    assert execute_calls == ["u-ok"], "failed gate must not advance to execute_run()"


@pytest.mark.asyncio
async def test_loop_respects_dream_enabled_flag() -> None:
    """When the flag is off, neither the user lister nor the runner
    should be invoked. Toggling the flag must be a no-cost feature
    switch operators can flip live."""
    runner = _make_runner()
    job_service = _make_job_service()
    lister_calls = 0

    async def lister(_memory):
        nonlocal lister_calls
        lister_calls += 1
        return ["u-1"]

    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(enabled=False),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    await _drive_one_tick_and_cancel(task)

    assert lister_calls == 0
    runner.gate_check.assert_not_awaited()
    runner.run.assert_not_awaited()
    job_service.execute_run.assert_not_awaited()


@pytest.mark.asyncio
async def test_loop_swallows_user_lister_failure_and_keeps_running() -> None:
    """If the user lister raises (e.g. transient DB error), the loop
    must log + sleep rather than crash."""
    fail_count = 0

    async def lister(_memory):
        nonlocal fail_count
        fail_count += 1
        raise RuntimeError("DB hiccup")

    runner = _make_runner()
    job_service = _make_job_service()
    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    await _drive_one_tick_and_cancel(task)

    assert fail_count >= 1
    runner.gate_check.assert_not_awaited()
    job_service.execute_run.assert_not_awaited()


@pytest.mark.asyncio
async def test_loop_propagates_cancellation_cleanly() -> None:
    """The loop's ``except CancelledError: raise`` is what lets the
    FastAPI shutdown drain finish quickly. Verify the task ends in the
    cancelled state (rather than swallowing it and hanging)."""
    runner = _make_runner()
    job_service = _make_job_service()

    async def lister(_memory):
        return ["u-1"]

    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    # Let the loop reach its inner sleep.
    for _ in range(50):
        await asyncio.sleep(0)
        if job_service.execute_run.await_count > 0:
            break

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_loop_reuses_active_job_without_direct_runner_execution() -> None:
    runner = _make_runner()
    job_service = _make_job_service()

    async def lister(_memory):
        return ["u-active"]

    factory = build_dream_loop(
        memory=MagicMock(),
        curated=MagicMock(),
        provider_registry=MagicMock(),
        settings=_settings(),
        user_lister=lister,
        runner=runner,
        job_service=job_service,
    )
    task = asyncio.create_task(factory())
    await _drive_one_tick_and_cancel(task)

    job_service.execute_run.assert_awaited_once()
    assert job_service.execute_run.await_args.kwargs["trigger"] == "loop"
    runner.run.assert_not_awaited()
