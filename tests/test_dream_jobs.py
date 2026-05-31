from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from vestry.application.services.dream_models import DreamRunSummary
from vestry.config import get_settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream import DreamResult
from vestry.infrastructure.rag.memory import MemoryService
from vestry.orchestrator.langgraph.types import ProviderName


async def _rag_connect_or_skip() -> str:
    dsn = get_settings().rag_dsn
    try:
        conn = await asyncpg.connect(dsn, timeout=3.0)
        await conn.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    return dsn


@pytest.fixture
async def dream_jobs_env() -> AsyncIterator[tuple[Any, MemoryService, str]]:
    dsn = await _rag_connect_or_skip()
    from vestry.runtime.dream_jobs import DreamJobService

    memory = MemoryService(
        dsn=dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        use_curated_memory=True,
    )
    await memory.initialize()
    service = DreamJobService(
        memory=memory,
        curated=CuratedMemoryService(memory_service=memory),
    )
    user_id = f"dream-job-{uuid.uuid4().hex[:12]}"

    try:
        yield service, memory, user_id
    finally:
        async with memory._connection() as conn:
            await conn.execute(
                "DELETE FROM rag_memory_dream_runs WHERE user_id = $1",
                user_id,
            )
        await memory.close()


@pytest.mark.asyncio
async def test_build_runner_for_user_resolves_chat_model_mode_preference() -> None:
    from vestry.runtime.dream_jobs import DreamJobService

    captured: dict[str, object] = {}
    runner = MagicMock()
    memory = MagicMock()
    memory.get_user_dream_preferences = AsyncMock(
        return_value={"mode": "gemini-thinking"}
    )

    service = DreamJobService(
        memory=memory,
        curated=MagicMock(),
        runner_factory=lambda **kwargs: captured.update(kwargs) or runner,
    )

    built = await service.build_runner_for_user(user_id="u-1")

    assert built is runner
    assert captured["provider"] is ProviderName.GEMINI
    assert captured["provider_model"] == "gemini-3.5-flash"


@pytest.mark.asyncio
async def test_create_run_stores_queued_run(dream_jobs_env) -> None:
    service, memory, user_id = dream_jobs_env

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )

    assert run.user_id == user_id
    assert run.trigger == "manual"
    assert run.force is False
    assert run.status == "queued"
    assert run.current_phase == "queued"

    async with memory._connection() as conn:
        row = await conn.fetchrow(
            """
            SELECT user_id, trigger, force, status, current_phase
            FROM rag_memory_dream_runs
            WHERE id = $1
            """,
            run.id,
        )
    assert row is not None
    assert dict(row) == {
        "user_id": user_id,
        "trigger": "manual",
        "force": False,
        "status": "queued",
        "current_phase": "queued",
    }


@pytest.mark.asyncio
async def test_second_create_for_active_user_returns_existing_run(
    dream_jobs_env,
) -> None:
    service, _memory, user_id = dream_jobs_env

    first = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )
    second = await service.create_run(
        user_id=user_id,
        force=True,
        trigger="manual",
    )
    events = await service.list_events(first.id)

    assert second.id == first.id
    assert second.force is False
    assert second.status == "queued"
    assert [event.event for event in events] == ["attached_existing_run"]
    assert events[0].payload["requested_force"] is True


@pytest.mark.asyncio
async def test_concurrent_create_run_calls_reuse_one_active_run(
    dream_jobs_env,
) -> None:
    service, memory, user_id = dream_jobs_env

    runs = await asyncio.gather(
        *(
            service.create_run(
                user_id=user_id,
                force=index % 2 == 0,
                trigger="manual",
            )
            for index in range(8)
        )
    )

    run_ids = {run.id for run in runs}
    assert len(run_ids) == 1

    async with memory._connection() as conn:
        rows = await conn.fetch(
            """
            SELECT id, status
            FROM rag_memory_dream_runs
            WHERE user_id = $1 AND status IN ('queued', 'running')
            """,
            user_id,
        )
    assert len(rows) == 1
    assert rows[0]["id"] == runs[0].id
    assert rows[0]["status"] == "queued"


@pytest.mark.asyncio
async def test_append_events_increments_seq(dream_jobs_env) -> None:
    service, _memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )

    first = await service.append_event(
        run.id,
        DreamProgressEvent(
            event="gate_checked",
            phase="gate",
            message="Gate checked",
        ),
    )
    second = await service.append_event(
        run.id,
        DreamProgressEvent(
            event="inventory_loaded",
            phase="inventory",
            message="Inventory loaded",
        ),
    )

    assert first.seq == 1
    assert second.seq == 2
    assert first.run_id == run.id
    assert second.run_id == run.id


@pytest.mark.asyncio
async def test_concurrent_append_event_calls_produce_contiguous_sequences(
    dream_jobs_env,
) -> None:
    service, _memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )

    appended = await asyncio.gather(
        *(
            service.append_event(
                run.id,
                DreamProgressEvent(
                    event=f"phase_{index}",
                    phase="test",
                    message=f"Phase {index}",
                ),
            )
            for index in range(12)
        )
    )
    stored = await service.list_events(run.id)

    assert sorted(event.seq for event in appended) == list(range(1, 13))
    assert [event.seq for event in stored] == list(range(1, 13))
    assert len({event.seq for event in stored}) == 12


@pytest.mark.asyncio
async def test_stream_events_replays_after_seq_and_completes_on_terminal_status(
    dream_jobs_env,
) -> None:
    service, memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )
    await service.append_event(
        run.id,
        DreamProgressEvent(event="gate_checked", phase="gate", message="Gate checked"),
    )
    await service.append_event(
        run.id,
        DreamProgressEvent(
            event="inventory_loaded",
            phase="inventory",
            message="Inventory loaded",
        ),
    )
    async with memory._connection() as conn:
        await conn.execute(
            """
            UPDATE rag_memory_dream_runs
            SET status = 'no_op', completed_at = NOW(), updated_at = NOW()
            WHERE id = $1
            """,
            run.id,
        )

    replayed = [
        event
        async for event in service.stream_events(
            run.id,
            after_seq=1,
        )
    ]

    assert [event.seq for event in replayed] == [2]
    assert [event.event for event in replayed] == ["inventory_loaded"]


@pytest.mark.asyncio
async def test_stream_events_waits_for_live_terminal_event(dream_jobs_env) -> None:
    service, _memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )

    async def finish_run() -> None:
        await asyncio.sleep(0)
        await service.mark_terminal(
            run.id,
            status="no_op",
            progress=DreamProgressEvent(
                event="no_op",
                phase="complete",
                message="No ops",
                payload={"ops_applied": 0},
            ),
            current_phase="complete",
            ops_proposed=0,
            ops_applied=0,
        )

    task = asyncio.create_task(finish_run())
    streamed = [
        event
        async for event in service.stream_events(
            run.id,
            after_seq=0,
        )
    ]
    await task

    assert [event.event for event in streamed] == ["no_op"]
    assert streamed[0].seq == 1


@pytest.mark.asyncio
async def test_mark_terminal_updates_run_and_streams_terminal_event(
    dream_jobs_env,
) -> None:
    service, _memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )

    async def finish_run() -> None:
        await asyncio.sleep(0)
        await service.mark_terminal(
            run.id,
            status="applied",
            progress=DreamProgressEvent(
                event="run_completed",
                phase="complete",
                message="Dream run applied changes",
                payload={"ops_applied": 2},
            ),
            current_phase="complete",
            ops_proposed=2,
            ops_applied=2,
        )

    task = asyncio.create_task(finish_run())
    streamed = await _collect_stream(service, run.id, after_seq=0)
    await task
    refreshed = await service.read_run(run.id)

    assert refreshed is not None
    assert refreshed.status == "applied"
    assert refreshed.current_phase == "complete"
    assert refreshed.ops_proposed == 2
    assert refreshed.ops_applied == 2
    assert refreshed.completed_at is not None
    assert [event.event for event in streamed] == ["run_completed"]
    assert streamed[0].payload["ops_applied"] == 2


@pytest.mark.asyncio
async def test_stream_events_exits_when_status_turns_terminal_without_event(
    dream_jobs_env,
) -> None:
    service, memory, user_id = dream_jobs_env

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )

    async def mark_terminal_without_notification() -> None:
        await asyncio.sleep(0.05)
        async with memory._connection() as conn:
            await conn.execute(
                """
                UPDATE rag_memory_dream_runs
                SET status = 'cancelled', completed_at = NOW(), updated_at = NOW()
                WHERE id = $1
                """,
                run.id,
            )

    task = asyncio.create_task(mark_terminal_without_notification())
    streamed = await asyncio.wait_for(
        _collect_stream(service, run.id, after_seq=0),
        timeout=1.0,
    )
    await task

    assert streamed == []


@pytest.mark.asyncio
async def test_stream_events_final_drains_late_terminal_event_after_terminal_status(
    dream_jobs_env,
) -> None:
    service, memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )
    async with memory._connection() as conn:
        await conn.execute(
            """
            UPDATE rag_memory_dream_runs
            SET status = 'cancelled', completed_at = NOW(), updated_at = NOW()
            WHERE id = $1
            """,
            run.id,
        )

    async def append_late_terminal_event() -> None:
        await asyncio.sleep(0.01)
        await service.append_event(
            run.id,
            DreamProgressEvent(
                event="run_cancelled",
                phase="cancel",
                message="Dream run cancelled",
            ),
        )

    task = asyncio.create_task(append_late_terminal_event())
    streamed = await asyncio.wait_for(
        _collect_stream(service, run.id, after_seq=0),
        timeout=1.0,
    )
    await task

    assert [event.event for event in streamed] == ["run_cancelled"]


@pytest.mark.asyncio
async def test_request_cancel_records_cancellation_and_event(dream_jobs_env) -> None:
    service, _memory, user_id = dream_jobs_env

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )

    cancelled = await service.request_cancel(run.id, reason="operator changed mind")
    checker = service.cancel_checker(run.id)
    events = await service.list_events(run.id)

    assert cancelled.status == "cancelled"
    assert cancelled.completed_at is not None
    assert cancelled.cancel_requested_at is not None
    assert cancelled.cancel_reason == "operator changed mind"
    assert await checker() is True
    assert [event.event for event in events] == ["run_cancelled"]
    assert events[0].message == "Dream run cancelled"


@pytest.mark.asyncio
async def test_request_cancel_running_run_records_request_only(
    dream_jobs_env,
) -> None:
    service, _memory, user_id = dream_jobs_env

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )
    assert await service._claim_for_execution(run.id) is True

    cancelled = await service.request_cancel(run.id, reason="operator changed mind")
    events = await service.list_events(run.id)

    assert cancelled.status == "running"
    assert cancelled.cancel_requested_at is not None
    assert cancelled.cancel_reason == "operator changed mind"
    assert [event.event for event in events] == ["cancel_requested"]


@pytest.mark.asyncio
async def test_request_cancel_terminal_run_is_noop(dream_jobs_env) -> None:
    service, _memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )
    completed, _event = await service.mark_terminal(
        run.id,
        status="no_op",
        progress=DreamProgressEvent(
            event="run_completed",
            phase="complete",
            message="Dream run completed",
        ),
        current_phase="complete",
        ops_proposed=0,
        ops_applied=0,
    )

    after_cancel = await service.request_cancel(run.id, reason="too late")
    events = await service.list_events(run.id)

    assert after_cancel.status == "no_op"
    assert after_cancel.cancel_requested_at is None
    assert after_cancel.completed_at == completed.completed_at
    assert [event.event for event in events] == ["run_completed"]


@pytest.mark.asyncio
async def test_mark_terminal_is_idempotent(dream_jobs_env) -> None:
    service, _memory, user_id = dream_jobs_env
    from vestry.runtime.dream_jobs import DreamProgressEvent

    run = await service.create_run(
        user_id=user_id,
        force=False,
        trigger="manual",
    )
    first, _event = await service.mark_terminal(
        run.id,
        status="no_op",
        progress=DreamProgressEvent(
            event="run_completed",
            phase="complete",
            message="Dream run completed",
        ),
        current_phase="complete",
        ops_proposed=0,
        ops_applied=0,
    )
    second, duplicate_event = await service.mark_terminal(
        run.id,
        status="error",
        progress=DreamProgressEvent(
            event="run_failed",
            phase="complete",
            message="Dream run failed",
        ),
        current_phase="complete",
        error="late failure",
    )
    events = await service.list_events(run.id)

    assert first.status == "no_op"
    assert second.status == "no_op"
    assert duplicate_event is None
    assert second.error is None
    assert [event.event for event in events] == ["run_completed"]


async def _collect_stream(
    service: Any,
    run_id: uuid.UUID,
    *,
    after_seq: int,
) -> list[Any]:
    return [
        event
        async for event in service.stream_events(
            run_id,
            after_seq=after_seq,
        )
    ]


def _summary(
    *,
    run_id: uuid.UUID | None = None,
    user_id: str = "u-1",
    trigger: str = "manual",
    status: str = "queued",
    current_phase: str = "queued",
) -> DreamRunSummary:
    now = datetime.now(timezone.utc)
    return DreamRunSummary(
        id=run_id or uuid.uuid4(),
        user_id=user_id,
        trigger=trigger,
        force=False,
        retry_of_run_id=None,
        status=status,
        current_phase=current_phase,
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_execute_run_claims_run_persists_progress_and_marks_terminal() -> None:
    from vestry.runtime.dream_jobs import DreamJobService

    runner = MagicMock()

    async def _run(*, progress, **_kwargs):
        await progress(
            {
                "event": "gate_checked",
                "phase": "gate",
                "message": "Dream gate checked",
                "payload": {
                    "status": "ok",
                    "sessions_since_last": 4,
                    "inventory_size": 7,
                    "profile_candidate_count": 1,
                },
            }
        )
        await progress(
            {
                "event": "validated_ops",
                "phase": "validation",
                "message": "Dream operations validated",
                "payload": {"ops": [{"op": "rewrite"}], "ops_count": 1},
            }
        )
        await progress(
            {
                "event": "llm_completed",
                "phase": "llm",
                "message": "Dream LLM call completed",
                "payload": {"usage": {"input_tokens": 12}},
            }
        )
        return DreamResult(status="applied", ops_proposed=2, ops_applied=1)

    runner.run = AsyncMock(side_effect=_run)
    service = DreamJobService(
        memory=MagicMock(),
        curated=MagicMock(),
        runner_factory=lambda **_kwargs: runner,
    )
    run = _summary(trigger="cli")
    appended: list[Any] = []
    terminal_calls: list[dict[str, Any]] = []

    service.create_run = AsyncMock(return_value=run)  # type: ignore[method-assign]
    service._claim_for_execution = AsyncMock(return_value=True)  # type: ignore[attr-defined]
    service.append_event = AsyncMock(  # type: ignore[method-assign]
        side_effect=lambda _run_id, event: appended.append(event)
    )
    service.mark_terminal = AsyncMock(  # type: ignore[method-assign]
        side_effect=lambda _run_id, **kwargs: terminal_calls.append(kwargs)
        or (_summary(run_id=run.id, status=kwargs["status"]), MagicMock())
    )

    completed = await service.execute_run(user_id="u-1", force=False, trigger="cli")

    assert completed.status == "applied"
    assert service.create_run.await_args.kwargs["trigger"] == "cli"
    runner.run.assert_awaited_once()
    assert [event.event for event in appended] == [
        "gate_checked",
        "validated_ops",
        "llm_completed",
    ]
    assert terminal_calls[0]["status"] == "applied"
    assert terminal_calls[0]["current_phase"] == "complete"
    assert terminal_calls[0]["sessions_since_last"] == 4
    assert terminal_calls[0]["inventory_size"] == 7
    assert terminal_calls[0]["profile_candidate_count"] == 1
    assert terminal_calls[0]["validated_ops"] == [{"op": "rewrite"}]
    assert terminal_calls[0]["usage"] == {"input_tokens": 12}


@pytest.mark.asyncio
async def test_execute_run_filters_runner_terminal_progress() -> None:
    from vestry.runtime.dream_jobs import DreamJobService

    runner = MagicMock()

    async def _run(*, progress, **_kwargs):
        await progress(
            {
                "event": "run_completed",
                "phase": "complete",
                "message": "Dream run applied changes",
                "payload": {"status": "applied", "ops_applied": 1},
            }
        )
        return DreamResult(status="applied", ops_proposed=1, ops_applied=1)

    runner.run = AsyncMock(side_effect=_run)
    service = DreamJobService(
        memory=MagicMock(),
        curated=MagicMock(),
        runner_factory=lambda **_kwargs: runner,
    )
    run = _summary(trigger="cli")
    appended: list[Any] = []
    terminal_calls: list[dict[str, Any]] = []

    service.create_run = AsyncMock(return_value=run)  # type: ignore[method-assign]
    service._claim_for_execution = AsyncMock(return_value=True)  # type: ignore[attr-defined]
    service.append_event = AsyncMock(  # type: ignore[method-assign]
        side_effect=lambda _run_id, event: appended.append(event)
    )
    service.mark_terminal = AsyncMock(  # type: ignore[method-assign]
        side_effect=lambda _run_id, **kwargs: terminal_calls.append(kwargs)
        or (_summary(run_id=run.id, status=kwargs["status"]), MagicMock())
    )

    await service.execute_run(user_id="u-1", force=False, trigger="cli")

    assert appended == []
    assert len(terminal_calls) == 1
    assert terminal_calls[0]["progress"].event == "run_completed"


@pytest.mark.asyncio
async def test_execute_run_cancellation_marks_cancelled_once_and_reraises() -> None:
    from vestry.runtime.dream_jobs import DreamJobService

    runner = MagicMock()
    runner.run = AsyncMock(side_effect=asyncio.CancelledError())
    service = DreamJobService(
        memory=MagicMock(),
        curated=MagicMock(),
        runner_factory=lambda **_kwargs: runner,
    )
    run = _summary(trigger="loop")
    terminal_calls: list[dict[str, Any]] = []

    service.create_run = AsyncMock(return_value=run)  # type: ignore[method-assign]
    service._claim_for_execution = AsyncMock(return_value=True)  # type: ignore[attr-defined]
    service.mark_terminal = AsyncMock(  # type: ignore[method-assign]
        side_effect=lambda _run_id, **kwargs: terminal_calls.append(kwargs)
        or (_summary(run_id=run.id, status=kwargs["status"]), MagicMock())
    )

    with pytest.raises(asyncio.CancelledError):
        await service.execute_run(user_id="u-1", force=False, trigger="loop")

    assert len(terminal_calls) == 1
    assert terminal_calls[0]["status"] == "cancelled"
    assert terminal_calls[0]["progress"].event == "run_cancelled"


@pytest.mark.asyncio
async def test_execute_run_runner_factory_failure_marks_error_not_active(
    dream_jobs_env,
) -> None:
    service, _memory, user_id = dream_jobs_env

    def _raise_factory(**_kwargs):
        raise RuntimeError("runner misconfigured")

    service._runner_factory = _raise_factory

    run = await service.execute_run(
        user_id=user_id,
        force=False,
        trigger="cli",
    )
    active_runs = [
        *await service.list_runs(user_id=user_id, status="queued"),
        *await service.list_runs(user_id=user_id, status="running"),
    ]
    events = await service.list_events(run.id)

    assert run.status == "error"
    assert run.error == "runner misconfigured"
    assert active_runs == []
    assert [event.event for event in events] == ["run_failed"]


@pytest.mark.asyncio
async def test_execute_run_reuses_active_run_without_duplicate_execution() -> None:
    from vestry.runtime.dream_jobs import DreamJobService

    runner = MagicMock()
    runner.run = AsyncMock(return_value=DreamResult(status="no_op"))
    service = DreamJobService(
        memory=MagicMock(),
        curated=MagicMock(),
        runner_factory=lambda **_kwargs: runner,
    )
    active = _summary(status="running", current_phase="llm")
    service.create_run = AsyncMock(return_value=active)  # type: ignore[method-assign]
    service._claim_for_execution = AsyncMock(return_value=False)  # type: ignore[attr-defined]
    service.read_run = AsyncMock(return_value=active)  # type: ignore[method-assign]

    completed = await service.execute_run(user_id="u-1", force=False, trigger="loop")

    assert completed == active
    runner.run.assert_not_awaited()
