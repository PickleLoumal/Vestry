from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
    ProposalRefBlock,
)
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    AnswerPreviewDeltaEvent,
    AnswerPreviewResetEvent,
    AnswerPreviewRetractEvent,
    ReasoningDeltaEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
)
from vestry.runtime.durable_intent import (
    DurableIntentClaim,
    DurableIntentState,
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.permission_session import (
    DurableToolContinuationClaim,
    DurableToolContinuationState,
)
from vestry.runtime.run_latency import RunLatencyRegistry
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.session_actor import SessionActor, ToolPermissionOp, UserTurnOp


@pytest.mark.asyncio
async def test_aborted_turn_emits_usage_already_acknowledged_by_provider() -> None:
    run_id = "run-aborted-with-usage"
    store = _FakeStore()
    actor = SessionActor(
        "session-aborted-with-usage",
        owner_user_id="dev-token",
        coordinator=object(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    run_usage_registry.record(
        run_id,
        {
            "input_tokens": 120,
            "cached_input_tokens": 80,
            "output_tokens": 40,
            "reasoning_tokens": 10,
        },
        provider_model="glm-5.2",
    )

    try:
        await actor._emit_aborted(run_id, reason="interrupted")
        terminal = store.batches[-1][2][-1]
        assert isinstance(terminal, RunFailedEvent)
        assert terminal.usage is not None
        assert terminal.usage.cached_input_tokens == 80
        assert terminal.provider_model == "glm-5.2"
    finally:
        run_usage_registry.discard(run_id)
        await actor.close()


@pytest.fixture(autouse=True)
def _isolate_profile_timezone_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )


def _run_output(
    text: str,
    *,
    run_id: str,
    session_id: str,
    duration_ms: int = 10,
) -> RunOutput:
    document = AnswerDocument.create(
        document_id=f"doc-{run_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text=text,
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{run_id}",
        run_id=run_id,
        session_id=session_id,
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    return RunOutput(
        document=document,
        attribution=attribution,
        duration_ms=duration_ms,
    )


async def _run_admitted_turn(actor: SessionActor, op: UserTurnOp) -> None:
    if op.run_id is None:
        op = replace(op, run_id=str(uuid4()))
    runtime_metadata = await actor._admission_runtime_metadata(
        op,
        dict(op.runtime_metadata or {}),
    )
    await actor._run_turn(replace(op, runtime_metadata=runtime_metadata))


class _FakeStore:
    def __init__(self) -> None:
        self.batches: list[tuple[str, str, tuple[Any, ...]]] = []
        self.response_items: list[dict[str, Any]] = []
        self.completed_rollout_commits = 0
        self.write_order: list[str] = []
        self._global_seq = 0
        self.running_ids: list[str] = []

    async def append_batch(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None = None,
        events: list[Any],
    ) -> list[ChatRunEventRecord]:
        self.write_order.append(
            "events:" + ",".join(str(event.event) for event in events)
        )
        self.batches.append((run_id, session_id, tuple(events)))
        records: list[ChatRunEventRecord] = []
        for event in events:
            self._global_seq += 1
            records.append(
                ChatRunEventRecord(
                    global_seq=self._global_seq,
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user_id,
                    seq=int(event.sequence),
                    item_kind="emitted_event",
                    event=event.model_dump(mode="json", exclude_none=True),
                    created_at=datetime(2026, 5, 30, tzinfo=UTC),
                )
            )
        return records

    async def append_response_items(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None = None,
        items: list[Any],
    ) -> list[ChatRunEventRecord]:
        del run_id, session_id, user_id
        self.write_order.append("response_items")
        self.response_items.extend(
            item.model_dump(mode="json", exclude_none=True) for item in items
        )
        return []

    async def commit_terminal(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None = None,
        items: list[Any],
        terminal: RunCompletedEvent,
    ) -> list[ChatRunEventRecord]:
        self.completed_rollout_commits += 1
        await self.append_response_items(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            items=items,
        )
        return await self.append_batch(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            events=[terminal],
        )

    async def list_events(
        self,
        *,
        run_id: str,
        **_kwargs: Any,
    ) -> list[ChatRunEventRecord]:
        records: list[ChatRunEventRecord] = []
        global_seq = 0
        for stored_run_id, session_id, batch in self.batches:
            if stored_run_id != run_id:
                continue
            for event in batch:
                global_seq += 1
                records.append(
                    ChatRunEventRecord(
                        global_seq=global_seq,
                        run_id=run_id,
                        session_id=session_id,
                        user_id="dev-token",
                        seq=int(event.sequence),
                        item_kind="emitted_event",
                        event=event.model_dump(mode="json", exclude_none=True),
                        created_at=datetime(2026, 5, 30, tzinfo=UTC),
                    )
                )
        return records

    async def running_run_ids(self, *_args: Any, **_kwargs: Any) -> list[str]:
        return list(self.running_ids)


class _FakeCoordinator:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, **kwargs: Any):
        self.calls.append(kwargs)
        run_id = str(kwargs.get("_run_id") or "run-1")
        sequence = int(kwargs["_sequence_start"])
        query = str(kwargs["query"])
        yield RunStartedEvent(
            run_id=run_id,
            sequence=sequence,
            input=query,
            thread_id=str(kwargs["session_id"]),
        )
        output = _run_output(
            "六月预算先稳现金流。",
            run_id=run_id,
            session_id=str(kwargs["session_id"]),
        )
        yield AnswerDocumentEvent(
            run_id=run_id,
            sequence=sequence + 1,
            document=output.document,
            attribution=output.attribution,
        )
        yield RunCompletedEvent(
            run_id=run_id,
            sequence=sequence + 2,
            output=output,
        )

    async def stream_regenerate(self, **kwargs: Any):
        query = str(kwargs.pop("query"))
        async for event in self.stream(query=query, **kwargs):
            yield event


class _FakeContinuationCoordinator:
    def __init__(
        self,
        *,
        run_id: str = "run-permission-1",
        durable_states: tuple[DurableToolContinuationState, ...] = (),
    ) -> None:
        self.resolve_calls: list[dict[str, Any]] = []
        self.continuation_calls: list[dict[str, Any]] = []
        self.run_id = run_id
        self.durable_states = durable_states
        self.active_continuations = 0
        self.max_active_continuations = 0
        self.claim_leases: dict[str, str] = {}
        self.repair_calls: list[dict[str, Any]] = []

    async def list_tool_continuation_states(
        self,
        **_kwargs: Any,
    ) -> tuple[DurableToolContinuationState, ...]:
        if self.durable_states:
            return self.durable_states
        call_id = (
            str(self.resolve_calls[-1]["call_id"])
            if self.resolve_calls
            else "call-continue"
        )
        return (
            DurableToolContinuationState(
                call_id=call_id,
                run_id=self.run_id,
                status="resolved",
                recoverable=True,
            ),
        )

    async def resolve_tool_permission(self, **kwargs: Any) -> dict[str, str]:
        self.resolve_calls.append(kwargs)
        return {
            "status": "continuation_required",
            "session_id": str(kwargs["session_id"]),
            "call_id": str(kwargs["call_id"]),
        }

    async def claim_tool_permission_continuation(
        self, **kwargs: Any
    ) -> DurableToolContinuationClaim:
        call_id = str(kwargs["call_id"])
        lease_id = self.claim_leases.setdefault(call_id, str(uuid4()))
        return DurableToolContinuationClaim(
            user_id=str(kwargs.get("user_id") or kwargs["actor"]),
            session_id=str(kwargs["session_id"]),
            run_id=self.run_id,
            call_id=call_id,
            lease_id=lease_id,
        )

    async def release_tool_permission_continuation(self, **kwargs: Any) -> None:
        self.claim_leases.pop(str(kwargs["call_id"]), None)

    async def repair_completed_tool_permission_continuation(
        self, **kwargs: Any
    ) -> bool:
        self.repair_calls.append(kwargs)
        self.claim_leases.pop(str(kwargs["call_id"]), None)
        return True

    async def resolve_tool_permission_stream(self, **kwargs: Any):
        self.continuation_calls.append(kwargs)
        run_id = self.run_id
        sequence = int(kwargs["_sequence_start"])
        self.active_continuations += 1
        self.max_active_continuations = max(
            self.max_active_continuations,
            self.active_continuations,
        )
        try:
            output = _run_output(
                "已保存记忆。",
                run_id=run_id,
                session_id=str(kwargs["session_id"]),
            )
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence,
                document=output.document,
                attribution=output.attribution,
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 1,
                output=output,
            )
        finally:
            self.active_continuations -= 1


class _FakeContinuationIntentStore:
    def __init__(self) -> None:
        self.completed: list[tuple[str, str | None]] = []
        self.released: list[tuple[str, str]] = []
        self.abandoned: list[tuple[str, str | None]] = []

    async def claim_for_tool_continuation(self, **_kwargs: Any) -> object:
        return object()

    async def renew_for_tool_continuation(self, **_kwargs: Any) -> bool:
        return True

    async def exists_active(self, **_kwargs: Any) -> bool:
        return True

    async def complete(
        self, *, run_id: str, lease_id: str | None, **_kwargs: Any
    ) -> bool:
        self.completed.append((run_id, lease_id))
        return True

    async def release(
        self, *, run_id: str, lease_id: str, **_kwargs: Any
    ) -> bool:
        self.released.append((run_id, lease_id))
        return True

    async def abandon(
        self, *, run_id: str, lease_id: str | None, **_kwargs: Any
    ) -> bool:
        self.abandoned.append((run_id, lease_id))
        return True

    async def list_states(self, **_kwargs: Any) -> tuple[Any, ...]:
        return ()

    async def request_cancellation(self, **_kwargs: Any) -> str:
        return "active"

    async def cancellation_ready(self, **_kwargs: Any) -> bool:
        return True

    async def abandon_unclaimed_cancellation(
        self, *, run_id: str, **_kwargs: Any
    ) -> bool:
        self.abandoned.append((run_id, None))
        return True


class _PendingPermissionCoordinator:
    def __init__(self) -> None:
        self.permission_persisted = asyncio.Event()
        self._wait_forever = asyncio.Event()

    async def stream(self, **kwargs: Any):
        run_id = str(kwargs.get("_run_id") or "run-pending-permission")
        sequence = int(kwargs["_sequence_start"])
        yield RunStartedEvent(
            run_id=run_id,
            sequence=sequence,
            input=str(kwargs["query"]),
            thread_id=str(kwargs["session_id"]),
        )
        yield ToolPermissionRequestEvent(
            run_id=run_id,
            sequence=sequence + 1,
            call_id="call-dream-pending",
            tool_name="dream_profile_commit",
            arguments={},
            reason="Approval required.",
        )
        self.permission_persisted.set()
        await self._wait_forever.wait()


@pytest.mark.asyncio
async def test_interrupt_terminates_orphaned_permission_run() -> None:
    run_id = "run-orphaned-permission"
    call_id = "call-orphaned-permission"
    store = _FakeStore()
    store.running_ids = [run_id]
    await store.append_batch(
        run_id=run_id,
        session_id="session-orphaned-permission",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input="Help me allocate my budget.",
                thread_id="session-orphaned-permission",
            ),
            ToolPermissionRequestEvent(
                run_id=run_id,
                sequence=1,
                call_id=call_id,
                tool_name="ask_user_question",
                arguments={},
                reason="User input is required.",
            ),
        ],
    )
    coordinator = _FakeContinuationCoordinator(
        run_id=run_id,
        durable_states=(
            DurableToolContinuationState(
                call_id=call_id,
                run_id=run_id,
                status="pending",
                recoverable=False,
            ),
        ),
    )
    intent_store = _FakeContinuationIntentStore()
    actor = SessionActor(
        "session-orphaned-permission",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=intent_store,  # type: ignore[arg-type]
    )

    await actor._interrupt(run_id)

    terminal = store.batches[-1][2][-1]
    assert isinstance(terminal, RunFailedEvent)
    assert terminal.error.code == "TURN_ABORTED"
    assert terminal.error.details == {"reason": "interrupted"}
    assert intent_store.abandoned == [(run_id, None)]
    assert [call["call_id"] for call in coordinator.repair_calls] == [call_id]


@pytest.mark.asyncio
async def test_busy_session_rejects_the_second_ws_turn_without_leaking_latency_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.presentation.routers.agents import _submit_ws_op
    from vestry.presentation.schemas.ws import UserTurnOpModel

    store = _FakeStore()
    coordinator = _PendingPermissionCoordinator()
    actor = SessionActor(
        "session-busy",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")
    registry = RunLatencyRegistry(clock_ns=lambda: 1_000_000_000)
    monkeypatch.setattr(
        "vestry.runtime.run_latency.run_latency_registry",
        registry,
    )
    monkeypatch.setattr(
        "vestry.runtime.session_actor.run_latency_registry",
        registry,
    )
    run_ids = iter(("run-active", "run-rejected"))
    monkeypatch.setattr(
        "vestry.presentation.routers.agents.uuid.uuid4",
        lambda: next(run_ids),
    )

    await actor.ensure_started()
    _submit_ws_op(
        actor,
        UserTurnOpModel(
            query="Start the active turn",
            model_profile_id="glm-5.2-effort-high",
            client_turn_id="client-active",
        ),
        actor="dev-token",
    )
    await asyncio.wait_for(coordinator.permission_persisted.wait(), timeout=1)

    _submit_ws_op(
        actor,
        UserTurnOpModel(
            query="Reject this overlapping turn",
            model_profile_id="glm-5.2-effort-high",
            client_turn_id="client-rejected",
        ),
        actor="dev-token",
    )

    rejected = None
    for _ in range(10):
        message = await asyncio.wait_for(subscriber.queue.get(), timeout=1)
        event = message.get("data") if message.get("type") == "event" else None
        if isinstance(event, dict) and event.get("run_id") == "run-rejected":
            rejected = event
            break

    assert rejected is not None
    assert rejected["event"] == "run_failed"
    assert rejected["error"] == {
        "code": "SESSION_TURN_BUSY",
        "message": "Another turn is already running for this session.",
        "retryable": True,
        "details": {"reason": "active_turn"},
    }
    with pytest.raises(KeyError):
        registry.snapshot("run-rejected")

    await actor.close()


@pytest.mark.asyncio
async def test_turn_setup_failure_emits_a_terminal_and_closes_its_latency_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-setup-failure",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")
    registry = RunLatencyRegistry(clock_ns=lambda: 2_000_000_000)
    monkeypatch.setattr(
        "vestry.runtime.session_actor.run_latency_registry",
        registry,
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(side_effect=RuntimeError("timezone unavailable")),
    )

    await actor.ensure_started()
    actor.submit(
        UserTurnOp(
            kind="user_turn",
            query="Start a turn",
            actor="dev-token",
            user_id="dev-token",
            provider="glm",
            provider_model="glm-5.2",
            run_id="run-setup-failure",
            received_at_ns=1_900_000_000,
        )
    )

    terminal = None
    for _ in range(5):
        message = await asyncio.wait_for(subscriber.queue.get(), timeout=1)
        event = message.get("data") if message.get("type") == "event" else None
        if isinstance(event, dict) and event.get("event") == "run_failed":
            terminal = event
            break

    assert terminal is not None
    assert terminal["run_id"] == "run-setup-failure"
    assert terminal["error"]["code"] == "SESSION_TURN_FAILED"
    assert terminal["error"]["message"] == "timezone unavailable"
    with pytest.raises(KeyError):
        registry.snapshot("run-setup-failure")

    await actor.close()


@pytest.mark.asyncio
async def test_durable_admission_pins_business_date_before_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _IntentStore:
        def __init__(self) -> None:
            self.admitted: list[IntentFrontierCheckpoint] = []

        async def admit(
            self,
            checkpoint: IntentFrontierCheckpoint,
            **_kwargs: Any,
        ) -> bool:
            self.admitted.append(checkpoint)
            return True

        async def renew(self, **_kwargs: Any) -> bool:
            return True

        async def complete(self, **_kwargs: Any) -> bool:
            return True

        async def abandon(self, **_kwargs: Any) -> bool:
            return True

    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="Asia/Shanghai"),
    )
    monkeypatch.setattr(
        "vestry.runtime.loop.context.ledger_business_date",
        lambda **_kwargs: date(2026, 8, 5),
    )
    intent_store = _IntentStore()
    coordinator = _FakeCoordinator()
    actor = SessionActor(
        "session-admission-date",
        owner_user_id="tenant-1",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
        intent_checkpoint_store=intent_store,  # type: ignore[arg-type]
    )

    await actor._start_turn(
        UserTurnOp(
            kind="user_turn",
            query="Review the last 90 days",
            actor="tenant-1",
            user_id="tenant-1",
            provider="glm",
            provider_model="glm-5.2",
            run_id="run-admission-date",
        )
    )

    assert len(intent_store.admitted) == 1
    metadata = dict(intent_store.admitted[0].runtime_metadata)
    assert metadata["turn_resume_schema_version"] == 2
    assert metadata["timezone"] == "Asia/Shanghai"
    assert metadata["business_date"] == "2026-08-05"
    task = actor._active_turn
    assert task is not None
    await asyncio.wait_for(task, timeout=1)
    assert coordinator.calls[0]["_actor_timezone"] == "Asia/Shanghai"
    assert coordinator.calls[0]["_business_date"] == "2026-08-05"
    await actor.close()


@pytest.mark.asyncio
async def test_admission_metadata_requires_a_stable_run_identity() -> None:
    actor = SessionActor(
        "session-missing-run-id",
        owner_user_id="tenant-1",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
    )

    with pytest.raises(ValueError, match="stable run identity"):
        await actor._admission_runtime_metadata(
            UserTurnOp(
                kind="user_turn",
                query="Review the last 90 days",
                actor="tenant-1",
                user_id="tenant-1",
                provider="glm",
                provider_model="glm-5.2",
            ),
            {},
        )

    await actor.close()


@pytest.mark.asyncio
async def test_loop_failure_retires_the_durable_intent_checkpoint() -> None:
    run_id = "run-loop-failure"
    lease_id = "7f0cbf04-fddb-4dd5-a02e-c315369effeb"

    class _FailedCoordinator:
        async def stream(self, **kwargs: Any):
            yield RunFailedEvent(
                run_id=run_id,
                sequence=int(kwargs["_sequence_start"]),
                error=RunError(
                    code="SYNTHESIS_FAILED",
                    message="contract rejected",
                    retryable=False,
                ),
            )

    class _IntentStore:
        def __init__(self) -> None:
            self.abandoned: list[tuple[str, str | None]] = []

        async def renew(self, **_kwargs: Any) -> bool:
            return True

        async def abandon(
            self, *, run_id: str, lease_id: str | None, **_kwargs: Any
        ) -> bool:
            self.abandoned.append((run_id, lease_id))
            return True

    intent_store = _IntentStore()
    actor = SessionActor(
        "session-loop-failure",
        owner_user_id="dev-token",
        coordinator=_FailedCoordinator(),  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
        intent_checkpoint_store=intent_store,  # type: ignore[arg-type]
    )

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="分析收支",
            actor="dev-token",
            user_id="dev-token",
            provider="glm",
            provider_model="glm-5.2",
            run_id=run_id,
            runtime_metadata={"intent_lease_id": lease_id},
        )
    )

    assert intent_store.abandoned == [(run_id, lease_id)]
    await actor.close()


@pytest.mark.asyncio
async def test_sequence_collision_fails_the_run_without_actor_restamping() -> None:
    run_id = "run-sequence-collision"

    class _SequenceCollisionCoordinator:
        async def stream(self, **kwargs: Any):
            sequence = int(kwargs["_sequence_start"])
            yield RunStartedEvent(
                run_id=run_id,
                sequence=sequence,
                input=str(kwargs["query"]),
                thread_id=str(kwargs["session_id"]),
            )
            output = _run_output(
                "This envelope must not be rewritten.",
                run_id=run_id,
                session_id=str(kwargs["session_id"]),
            )
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence,
                document=output.document,
                attribution=output.attribution,
            )

    store = _FakeStore()
    actor = SessionActor(
        "session-sequence-collision",
        owner_user_id="dev-token",
        coordinator=_SequenceCollisionCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="Trigger a collision",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            run_id=run_id,
        )
    )

    persisted = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert [event.event for event in persisted] == ["run_started", "run_failed"]
    assert [event.sequence for event in persisted] == [0, 1]
    terminal = persisted[-1]
    assert isinstance(terminal, RunFailedEvent)
    assert terminal.error.code == "SESSION_TURN_FAILED"
    assert "expected 1, received 0" in terminal.error.message


@pytest.mark.asyncio
async def test_turn_cleanup_abandons_latency_when_terminal_persistence_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _UnavailableStore(_FakeStore):
        async def append_batch(self, **_kwargs: Any) -> list[ChatRunEventRecord]:
            raise RuntimeError("event store unavailable")

    registry = RunLatencyRegistry(clock_ns=lambda: 3_000_000_000)
    monkeypatch.setattr(
        "vestry.runtime.session_actor.run_latency_registry",
        registry,
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(side_effect=RuntimeError("timezone unavailable")),
    )
    actor = SessionActor(
        "session-terminal-failure",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=_UnavailableStore(),  # type: ignore[arg-type]
    )

    with pytest.raises(RuntimeError, match="event store unavailable"):
        await actor._start_turn(
            UserTurnOp(
                kind="user_turn",
                query="Start a turn",
                actor="dev-token",
                user_id="dev-token",
                provider="glm",
                provider_model="glm-5.2",
                run_id="run-terminal-failure",
                received_at_ns=2_900_000_000,
            )
        )

    with pytest.raises(KeyError):
        registry.snapshot("run-terminal-failure")


@pytest.mark.asyncio
async def test_session_actor_persists_response_items_after_successful_turn() -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="结合我的真实历史开支 给我六月预算",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            run_id="run-1",
        )
    )

    assert store.response_items == [
        {
            "type": "message",
            "role": "user",
            "content": "结合我的真实历史开支 给我六月预算",
            "run_id": "run-1",
        },
        {
            "type": "message",
            "role": "assistant",
            "content": "六月预算先稳现金流。",
            "run_id": "run-1",
            "phase": "final_answer",
        },
    ]
    assert store.completed_rollout_commits == 1
    assert store.write_order == [
        "events:run_started",
        "events:answer_document",
        "response_items",
        "events:run_completed",
    ]


@pytest.mark.asyncio
async def test_session_actor_persists_structured_only_turn_for_model_replay() -> None:
    class _ProposalOnlyCoordinator(_FakeCoordinator):
        async def stream(self, **kwargs: Any):
            self.calls.append(kwargs)
            run_id = str(kwargs.get("_run_id") or "run-proposal-only")
            session_id = str(kwargs["session_id"])
            sequence = int(kwargs["_sequence_start"])
            query = str(kwargs["query"])
            yield RunStartedEvent(
                run_id=run_id,
                sequence=sequence,
                input=query,
                thread_id=session_id,
            )
            document = AnswerDocument.create(
                document_id=f"doc-{run_id}",
                revision=1,
                visibility="user",
                blocks=(
                    ProposalRefBlock(
                        block_id=f"{run_id}:proposal:1",
                        group_id="grp-bookkeeping",
                    ),
                ),
                plain_text="",
            )
            attribution = AttributionGraphSnapshot.create(
                graph_id=f"graph-{run_id}",
                run_id=run_id,
                session_id=session_id,
                document_id=document.document_id,
                revision=document.revision,
                sources=(),
                evidence=(),
                evidence_spans=(),
                claims=(),
                answer_spans=(),
                edges=(),
                assessments=(),
                formulas=(),
                issues=(),
                metrics=(),
            )
            output = RunOutput(document=document, attribution=attribution)
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence + 1,
                document=document,
                attribution=attribution,
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 2,
                output=output,
            )

    store = _FakeStore()
    actor = SessionActor(
        "session-proposal-only",
        owner_user_id="dev-token",
        coordinator=_ProposalOnlyCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="消费记账, 打车 66.8",
            actor="dev-token",
            user_id="dev-token",
            provider="deepseek",
            provider_model="deepseek-test",
        )
    )

    assert [item.get("role") for item in store.response_items] == [
        "user",
        "assistant",
    ]
    assert store.response_items[0]["content"] == "消费记账, 打车 66.8"
    assert store.response_items[1]["phase"] == "final_answer"
    assert "proposal_ref" in store.response_items[1]["content"]
    assert "grp-bookkeeping" in store.response_items[1]["content"]


@pytest.mark.asyncio
async def test_session_actor_broadcasts_answer_preview_without_persisting_it() -> None:
    class _PreviewCoordinator(_FakeCoordinator):
        async def stream(self, **kwargs: Any):
            self.calls.append(kwargs)
            run_id = str(kwargs.get("_run_id") or "run-1")
            sequence = int(kwargs["_sequence_start"])
            query = str(kwargs["query"])
            yield RunStartedEvent(
                run_id=run_id,
                sequence=sequence,
                input=query,
                thread_id=str(kwargs["session_id"]),
            )
            yield AnswerPreviewDeltaEvent(
                run_id=run_id,
                sequence=sequence + 1,
                node="synthesis",
                delta="六月",
            )
            yield AnswerPreviewRetractEvent(
                run_id=run_id,
                sequence=sequence + 2,
                node="synthesis",
                chars=1,
            )
            yield AnswerPreviewResetEvent(
                run_id=run_id,
                sequence=sequence + 3,
                node="synthesis",
            )
            output = _run_output(
                "六月预算先稳现金流。",
                run_id=run_id,
                session_id=str(kwargs["session_id"]),
            )
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence + 4,
                document=output.document,
                attribution=output.attribution,
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 5,
                output=output,
            )

    store = _FakeStore()
    actor = SessionActor(
        "session-preview",
        owner_user_id="dev-token",
        coordinator=_PreviewCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="给我六月预算",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
        )
    )

    persisted_events = [
        event.event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    messages = []
    while not subscriber.queue.empty():
        messages.append(subscriber.queue.get_nowait())

    assert not {
        "answer_preview_delta",
        "answer_preview_retract",
        "answer_preview_reset",
    }.intersection(persisted_events)
    assert [
        message["data"]["event"]
        for message in messages
        if message.get("type") == "transient_event"
    ] == [
        "answer_preview_delta",
        "answer_preview_retract",
        "answer_preview_reset",
    ]
    assert [
        event.sequence
        for _run_id, _session_id, batch in store.batches
        for event in batch
    ] == [0, 4, 5]


@pytest.mark.asyncio
async def test_session_actor_reasoning_is_live_before_timed_persistence() -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-reasoning-live-first",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")
    event = ReasoningDeltaEvent(
        run_id="run-reasoning",
        sequence=0,
        window_id="run-reasoning:reasoning:0",
        provider_turn=0,
        chunk_seq=0,
        delta="smooth",
        elapsed_ms=25,
    )

    await actor._enqueue_event(event)

    live = subscriber.queue.get_nowait()
    assert live["type"] == "transient_event"
    assert live["data"]["delta"] == "smooth"
    assert store.batches == []

    await asyncio.sleep(0.06)
    assert [item.event for item in store.batches[0][2]] == ["reasoning_delta"]
    await actor.close()


@pytest.mark.asyncio
async def test_session_actor_does_not_publish_completed_when_rollout_commit_fails() -> (
    None
):
    class _FailingCompletedRolloutStore(_FakeStore):
        async def commit_terminal(self, **kwargs: Any) -> list[Any]:
            if isinstance(kwargs["terminal"], RunCompletedEvent):
                raise RuntimeError("rollout commit unavailable")
            return await super().commit_terminal(**kwargs)

    store = _FailingCompletedRolloutStore()
    actor = SessionActor(
        "session-failed-commit",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="晚餐 128",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
        )
    )

    persisted_events = [
        event.event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert persisted_events == ["run_started", "answer_document", "run_failed"]
    delivered_events: list[str] = []
    while not subscriber.queue.empty():
        message = subscriber.queue.get_nowait()
        if message.get("type") == "event":
            delivered_events.append(str(message["data"]["event"]))
    assert delivered_events == ["run_started", "answer_document", "run_failed"]


@pytest.mark.asyncio
async def test_permission_continuation_uses_the_same_completion_barrier() -> None:
    class _FailingCompletedRolloutStore(_FakeStore):
        async def commit_terminal(self, **kwargs: Any) -> list[Any]:
            if isinstance(kwargs["terminal"], RunCompletedEvent):
                raise RuntimeError("continuation rollout commit unavailable")
            return await super().commit_terminal(**kwargs)

    store = _FailingCompletedRolloutStore()
    await store.append_batch(
        run_id="run-permission-1",
        session_id="session-failed-continuation",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id="run-permission-1",
                sequence=0,
                input="Approved tool permission for remember.",
                thread_id="session-failed-continuation",
            )
        ],
    )
    actor = SessionActor(
        "session-failed-continuation",
        owner_user_id="dev-token",
        coordinator=_FakeContinuationCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=_FakeContinuationIntentStore(),  # type: ignore[arg-type]
    )

    await actor._run_tool_permission_continuation(
        ToolPermissionOp(
            kind="tool_permission",
            call_id="call-continue",
            approved=True,
            actor="dev-token",
            user_id="dev-token",
        )
    )

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert [event.event for event in persisted_events] == [
        "run_started",
        "answer_document",
        "run_failed",
    ]
    # The coordinator-issued completed event at sequence 2 failed its atomic
    # rollout commit. The actor's synthetic terminal therefore starts at the
    # next owned sequence instead of rewriting the failed event envelope.
    assert [event.sequence for event in persisted_events] == [0, 1, 3]


@pytest.mark.asyncio
async def test_session_actor_builds_typed_rollout_before_verified_final() -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-typed",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    completed = RunCompletedEvent(
        run_id="run-typed",
        sequence=2,
        output=_run_output(
            "已完成。",
            run_id="run-typed",
            session_id="session-typed",
        ),
        rollout_response_items=(
            {
                "type": "function_call",
                "call_id": "call-1",
                "wire_tool_name": "transaction_match",
                "effective_tool_name": "transaction_match",
                "tool_ref": "transaction_match@1",
                "arguments": "{}",
                "run_id": "run-typed",
                "response_id": "resp-tools",
                "item_id": "fc-1",
                "output_index": 0,
                "provider_turn": 0,
            },
            {
                "type": "function_call_output",
                "call_id": "call-1",
                "output": '{"matched":true}',
                "run_id": "run-typed",
                "response_id": "resp-tools",
                "item_id": "fc-1:output",
                "output_index": 0,
                "provider_turn": 0,
            },
        ),
        final_response_identity={
            "response_id": "resp-final",
            "item_id": "msg-final",
            "output_index": 0,
            "provider_turn": 1,
        },
    )

    items = actor._completed_response_items(
        run_id="run-typed",
        query="晚餐 128",
        events=[
            RunStartedEvent(
                run_id="run-typed",
                sequence=0,
                input="晚餐 128",
                thread_id="session-typed",
            ),
            completed,
        ],
    )
    store.response_items.extend(
        item.model_dump(mode="json", exclude_none=True) for item in items
    )

    assert [item["type"] for item in store.response_items] == [
        "message",
        "function_call",
        "function_call_output",
        "message",
    ]
    assert store.response_items[-1] == {
        "type": "message",
        "role": "assistant",
        "content": "已完成。",
        "run_id": "run-typed",
        "response_id": "resp-final",
        "phase": "final_answer",
        "item_id": "msg-final",
        "output_index": 0,
        "provider_turn": 1,
    }
    # Internal rollout data remains absent from the public terminal payload.
    assert "rollout_response_items" not in completed.model_dump(mode="json")


@pytest.mark.asyncio
async def test_session_actor_persists_provider_visible_run_started_input() -> None:
    store = _FakeStore()
    coordinator = _FakeCoordinator()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    mention = {
        "type": "account",
        "id": "acc-pluse",
        "label_snapshot": "Pluse HKD",
    }

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="Original question",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            mode="regenerate",
            interaction_id="turn-1",
            mentions=(mention,),
            run_id="run-1",
            received_at_ns=123_456_789,
        )
    )

    assert store.response_items[0]["content"] == "Original question"
    assert coordinator.calls[0]["mentions"] == [mention]
    assert coordinator.calls[0]["_preparation_started_at_ns"] == 123_456_789
    assert coordinator.calls[0]["_actor_timezone"] == "UTC"


@pytest.mark.asyncio
async def test_session_actor_forwards_glm_provider_options_to_coordinator() -> None:
    store = _FakeStore()
    coordinator = _FakeCoordinator()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="use glm",
            actor="dev-token",
            user_id="dev-token",
            provider="glm",
            provider_model="glm-5.2",
            provider_options={"thinking": True},
        )
    )

    assert coordinator.calls[0]["provider"] == "glm"
    assert coordinator.calls[0]["provider_model"] == "glm-5.2"
    assert coordinator.calls[0]["provider_options"] == {"thinking": True}


@pytest.mark.asyncio
async def test_session_actor_forwards_automation_identity_and_runtime_metadata() -> (
    None
):
    store = _FakeStore()
    coordinator = _FakeCoordinator()
    actor = SessionActor(
        "automation-session-1",
        owner_user_id="tenant-1",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await _run_admitted_turn(
        actor,
        UserTurnOp(
            kind="user_turn",
            query="Run the Dream consolidation.",
            actor="tenant-1",
            user_id="tenant-1",
            provider="gemini",
            provider_model="gemini-test",
            run_id="automation-attempt-1",
            surface="automation.scheduled",
            runtime_metadata={
                "automation_id": "automation-1",
                "automation_run_id": "occurrence-1",
                "automation_enabled_tool_names": ["dream_profile_commit"],
                "automation_grants": [
                    {"tool_name": "dream_profile_commit", "resource_scope": {}}
                ],
            },
        )
    )

    assert coordinator.calls[0]["_run_id"] == "automation-attempt-1"
    assert coordinator.calls[0]["_surface"] == "automation.scheduled"
    runtime_metadata = coordinator.calls[0]["_runtime_metadata"]
    assert {
        key: runtime_metadata[key]
        for key in (
            "automation_id",
            "automation_run_id",
            "automation_enabled_tool_names",
            "automation_grants",
        )
    } == {
        "automation_id": "automation-1",
        "automation_run_id": "occurrence-1",
        "automation_enabled_tool_names": ["dream_profile_commit"],
        "automation_grants": [
            {"tool_name": "dream_profile_commit", "resource_scope": {}}
        ],
    }
    assert runtime_metadata["turn_resume_schema_version"] == 2
    assert runtime_metadata["timezone"] == "UTC"
    date.fromisoformat(runtime_metadata["business_date"])


@pytest.mark.asyncio
async def test_session_actor_runs_detached_tool_permission_continuation() -> None:
    store = _FakeStore()
    await store.append_batch(
        run_id="run-permission-1",
        session_id="session-1",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id="run-permission-1",
                sequence=0,
                input="Approved tool permission for remember.",
                thread_id="session-1",
            )
        ],
    )
    coordinator = _FakeContinuationCoordinator()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=_FakeContinuationIntentStore(),  # type: ignore[arg-type]
    )

    await actor._resolve_tool_permission(
        ToolPermissionOp(
            kind="tool_permission",
            call_id="call_remember_1",
            approved=True,
            actor="dev-token",
            user_id="dev-token",
        )
    )
    if actor._active_turn is not None:
        await asyncio.wait_for(actor._active_turn, timeout=1)

    assert coordinator.resolve_calls[0]["call_id"] == "call_remember_1"
    assert coordinator.continuation_calls == [
        {
            "session_id": "session-1",
            "call_id": "call_remember_1",
            "approved": True,
            "actor": "dev-token",
            "user_id": "dev-token",
            "answers": None,
            "_intent_lease_id": coordinator.claim_leases["call_remember_1"],
            "_sequence_start": 1,
        }
    ]
    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert [event.event for event in persisted_events] == [
        "run_started",
        "answer_document",
        "run_completed",
    ]
    assert store.response_items == [
        {
            "type": "message",
            "role": "user",
            "content": "Approved tool permission for remember.",
            "run_id": "run-permission-1",
        },
        {
            "type": "message",
            "role": "assistant",
            "content": "已保存记忆。",
            "run_id": "run-permission-1",
            "phase": "final_answer",
        },
    ]


@pytest.mark.asyncio
async def test_live_turn_permission_race_does_not_queue_duplicate_continuation() -> (
    None
):
    store = _FakeStore()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=_FakeContinuationCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    live_turn_gate = asyncio.Event()
    actor._active_turn = asyncio.create_task(live_turn_gate.wait())

    actor._start_tool_permission_continuation(
        ToolPermissionOp(
            kind="tool_permission",
            call_id="call-live-race",
            approved=True,
            actor="dev-token",
            user_id="dev-token",
        )
    )

    assert list(actor._deferred_permission_continuations) == []
    actor._active_turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await actor._active_turn


@pytest.mark.asyncio
async def test_reconcile_preserves_run_with_unresolved_tool_permission() -> None:
    store = _FakeStore()
    run_id = "automation-attempt:pending-1"
    store.running_ids = [run_id]
    await store.append_batch(
        run_id=run_id,
        session_id="automation:automation-1",
        user_id="tenant-1",
        events=[
            RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input="Run Dream.",
                thread_id="automation:automation-1",
            ),
            ToolPermissionRequestEvent(
                run_id=run_id,
                sequence=1,
                call_id="call-dream-1",
                tool_name="dream_profile_commit",
                arguments={},
                reason="Approval required.",
            ),
        ],
    )
    actor = SessionActor(
        "automation:automation-1",
        owner_user_id="tenant-1",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert not any(event.event == "run_failed" for event in persisted_events)


@pytest.mark.asyncio
async def test_reconcile_aborts_run_after_permission_was_resolved() -> None:
    store = _FakeStore()
    run_id = "run-resolved-before-restart"
    store.running_ids = [run_id]
    await store.append_batch(
        run_id=run_id,
        session_id="session-1",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input="Remember this.",
                thread_id="session-1",
            ),
            ToolPermissionRequestEvent(
                run_id=run_id,
                sequence=1,
                call_id="call-remember-1",
                tool_name="remember",
                arguments={},
                reason="Approval required.",
            ),
            ToolPermissionResolvedEvent(
                run_id=run_id,
                sequence=2,
                call_id="call-remember-1",
                tool_name="remember",
                decision="allow",
            ),
        ],
    )
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert persisted_events[-1].event == "run_failed"


@pytest.mark.asyncio
async def test_reconcile_resumes_a_committed_intent_frontier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = "run-intent-recovery"
    session_id = "session-intent-recovery"
    lease_id = "d65d171b-fda6-4146-8cb5-f0f7b19e4dd1"
    resume_metadata = TurnContextSnapshot.from_chat_stream(
        run_id=run_id,
        session_id=session_id,
        query="继续完成本月异常支出分析",
        provider="glm",
        provider_model="glm-5.2",
        provider_options={"routing": {"regions": ["HK", "SG"]}},
        actor="dev-token",
        user_id="dev-token",
        timezone="Asia/Shanghai",
        business_date="2026-08-05",
        mentions=[
            {
                "type": "account",
                "id": "account-hsbc-one",
                "label_snapshot": "HSBC One",
            }
        ],
    ).to_resume_snapshot()
    checkpoint = IntentFrontierCheckpoint(
        run_id=run_id,
        session_id=session_id,
        user_id="dev-token",
        actor="dev-token",
        query="继续完成本月异常支出分析",
        provider="glm",
        provider_model="glm-5.2",
        provider_options={"routing": {"regions": ["HK", "SG"]}},
        runtime_metadata=resume_metadata,
        frontier_index=1,
        previous_response_id="resp-before-restart",
        continuation_state={"conversation_id": "conv-1"},
        loop_state=ResponsesLoopState.create(),
        next_input=[
            {
                "type": "function_call_output",
                "call_id": "call-ledger",
                "output": '{"ok":true}',
            }
        ],
        attribution_snapshot={},
        contract_snapshot=IntentContractSnapshot.create(
            system_prompt="system",
            active_user_request="继续完成本月异常支出分析",
            tool_schema_sha256="sha256:" + "1" * 64,
            provider="glm",
            provider_model="glm-5.2",
        ),
    )

    class _IntentStore:
        def __init__(self) -> None:
            self.completed: list[tuple[str, str | None]] = []

        async def list_states(self, **_kwargs: Any):
            return (
                DurableIntentState(
                    run_id=run_id,
                    status="active",
                    recoverable=True,
                    retry_after_seconds=None,
                ),
            )

        async def claim(self, **_kwargs: Any):
            return DurableIntentClaim(checkpoint=checkpoint, lease_id=lease_id)

        async def complete(self, *, run_id: str, lease_id: str | None, **_kwargs: Any):
            assert coordinator.persisted_after_terminal
            self.completed.append((run_id, lease_id))
            return True

        async def renew(self, **_kwargs: Any) -> bool:
            return True

        async def abandon(self, **_kwargs: Any) -> bool:
            return True

        async def release(self, **_kwargs: Any) -> bool:
            return True

        async def exists_active(self, **_kwargs: Any) -> bool:
            return True

    class _IntentResumeCoordinator:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.persisted_after_terminal = False

        async def stream(self, **kwargs: Any):
            self.calls.append(kwargs)
            sequence = int(kwargs["_sequence_start"])
            output = _run_output(
                "恢复后完成。",
                run_id=run_id,
                session_id=session_id,
            )
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence,
                document=output.document,
                attribution=output.attribution,
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 1,
                output=output,
            )
            self.persisted_after_terminal = True

    store = _FakeStore()
    store.running_ids = [run_id]
    await store.append_batch(
        run_id=run_id,
        session_id=session_id,
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input=checkpoint.query,
                thread_id=session_id,
            )
        ],
    )
    intent_store = _IntentStore()
    coordinator = _IntentResumeCoordinator()
    actor = SessionActor(
        session_id,
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=intent_store,  # type: ignore[arg-type]
    )
    timezone_lookup = AsyncMock(side_effect=AssertionError("must not reload timezone"))
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        timezone_lookup,
    )

    await actor._reconcile_running_turns()
    recovery = actor._active_turn
    assert recovery is not None
    await asyncio.wait_for(recovery, timeout=1)

    assert coordinator.calls[0]["_intent_resume"]["prepared_outputs"] == [
        {
            "type": "function_call_output",
            "call_id": "call-ledger",
            "output": '{"ok":true}',
        }
    ]
    assert coordinator.calls[0]["mentions"] == [
        {
            "type": "account",
            "id": "account-hsbc-one",
            "label_snapshot": "HSBC One",
        }
    ]
    assert coordinator.calls[0]["provider_options"] == {
        "routing": {"regions": ["HK", "SG"]}
    }
    assert coordinator.calls[0]["_sequence_start"] == 1
    assert coordinator.calls[0]["_actor_timezone"] == "Asia/Shanghai"
    assert coordinator.calls[0]["_business_date"] == "2026-08-05"
    timezone_lookup.assert_not_awaited()
    assert intent_store.completed == [(run_id, lease_id)]
    assert not any(
        event.event == "run_failed"
        for _stored_run_id, _session_id, batch in store.batches
        for event in batch
    )
    await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["resolved", "claimed"])
async def test_reconcile_auto_recovers_a_durable_resolved_or_expired_claim(
    status: str,
) -> None:
    store = _FakeStore()
    run_id = f"run-recover-{status}"
    call_id = f"call-recover-{status}"
    store.running_ids = [run_id]
    await store.append_batch(
        run_id=run_id,
        session_id="session-1",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input="Remember this.",
                thread_id="session-1",
            ),
            ToolPermissionRequestEvent(
                run_id=run_id,
                sequence=1,
                call_id=call_id,
                tool_name="remember",
                arguments={},
                reason="Approval required.",
            ),
            ToolPermissionResolvedEvent(
                run_id=run_id,
                sequence=2,
                call_id=call_id,
                tool_name="remember",
                decision="allow",
            ),
        ],
    )
    coordinator = _FakeContinuationCoordinator(
        run_id=run_id,
        durable_states=(
            DurableToolContinuationState(
                call_id=call_id,
                run_id=run_id,
                status=status,
                recoverable=True,
            ),
        ),
    )
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=_FakeContinuationIntentStore(),  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()
    recovery = actor._active_turn
    assert recovery is not None
    await asyncio.wait_for(recovery, timeout=1)

    assert [call["call_id"] for call in coordinator.continuation_calls] == [call_id]
    assert coordinator.continuation_calls[0]["_sequence_start"] == 3
    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert not any(
        event.event == "run_failed"
        and event.error.details == {"reason": "server_restart"}
        for event in persisted_events
    )


@pytest.mark.asyncio
async def test_reconcile_preserves_valid_claim_without_duplicate_execution() -> None:
    store = _FakeStore()
    run_id = "run-valid-claim"
    store.running_ids = [run_id]
    coordinator = _FakeContinuationCoordinator(
        run_id=run_id,
        durable_states=(
            DurableToolContinuationState(
                call_id="call-valid-claim",
                run_id=run_id,
                status="claimed",
                recoverable=False,
            ),
        ),
    )
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()

    assert actor._active_turn is None
    assert coordinator.continuation_calls == []
    assert store.batches == []


@pytest.mark.asyncio
async def test_reconcile_retires_terminal_permission_without_reopening_stream() -> None:
    run_id = "run-terminal-permission"
    call_id = "call-terminal-permission"
    store = _FakeStore()
    output = _run_output(
        "已完成。",
        run_id=run_id,
        session_id="session-terminal-permission",
    )
    await store.append_batch(
        run_id=run_id,
        session_id="session-terminal-permission",
        user_id="dev-token",
        events=[RunCompletedEvent(run_id=run_id, sequence=0, output=output)],
    )
    coordinator = _FakeContinuationCoordinator(
        run_id=run_id,
        durable_states=(
            DurableToolContinuationState(
                call_id=call_id,
                run_id=run_id,
                status="resolved",
                recoverable=True,
            ),
        ),
    )
    actor = SessionActor(
        "session-terminal-permission",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=_FakeContinuationIntentStore(),  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()

    assert actor._active_turn is None
    assert coordinator.continuation_calls == []
    assert coordinator.repair_calls == [
        {
            "session_id": "session-terminal-permission",
            "call_id": call_id,
            "actor": "dev-token",
            "user_id": "dev-token",
        }
    ]


@pytest.mark.asyncio
async def test_permission_frontier_preempts_overlapping_intent_recovery() -> None:
    run_id = "run-overlapping-frontiers"
    call_id = "call-overlapping-frontiers"

    class _OverlappingIntentStore(_FakeContinuationIntentStore):
        def __init__(self) -> None:
            super().__init__()
            self.ordinary_claims = 0
            self.continuation_claims = 0

        async def list_states(self, **_kwargs: Any) -> tuple[DurableIntentState, ...]:
            return (
                DurableIntentState(
                    run_id=run_id,
                    status="active",
                    recoverable=True,
                    retry_after_seconds=None,
                ),
            )

        async def claim(self, **_kwargs: Any) -> None:
            self.ordinary_claims += 1
            return None

        async def claim_for_tool_continuation(self, **_kwargs: Any) -> object:
            self.continuation_claims += 1
            return object()

    store = _FakeStore()
    coordinator = _FakeContinuationCoordinator(
        run_id=run_id,
        durable_states=(
            DurableToolContinuationState(
                call_id=call_id,
                run_id=run_id,
                status="resolved",
                recoverable=True,
            ),
        ),
    )
    intent_store = _OverlappingIntentStore()
    actor = SessionActor(
        "session-overlapping-frontiers",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=intent_store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()
    recovery = actor._active_turn
    assert recovery is not None
    await asyncio.wait_for(recovery, timeout=1)

    assert intent_store.ordinary_claims == 0
    assert intent_store.continuation_claims == 1
    assert [call["call_id"] for call in coordinator.continuation_calls] == [
        call_id
    ]


@pytest.mark.asyncio
async def test_valid_claim_wakes_once_at_lease_expiry_then_recovers() -> None:
    class _LeaseAwareCoordinator(_FakeContinuationCoordinator):
        def __init__(self) -> None:
            super().__init__(run_id="run-lease-expiry")
            self.list_calls = 0

        async def list_tool_continuation_states(
            self,
            **_kwargs: Any,
        ) -> tuple[DurableToolContinuationState, ...]:
            self.list_calls += 1
            return (
                DurableToolContinuationState(
                    call_id="call-lease-expiry",
                    run_id="run-lease-expiry",
                    status="claimed",
                    recoverable=self.list_calls > 1,
                    retry_after_seconds=(0.01 if self.list_calls == 1 else None),
                ),
            )

    store = _FakeStore()
    coordinator = _LeaseAwareCoordinator()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=_FakeContinuationIntentStore(),  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()
    assert coordinator.continuation_calls == []
    assert actor._continuation_recovery_task is not None

    for _ in range(20):
        if coordinator.continuation_calls and not actor.has_active_turn:
            break
        await asyncio.sleep(0.01)

    assert coordinator.list_calls == 2
    assert [call["call_id"] for call in coordinator.continuation_calls] == [
        "call-lease-expiry"
    ]


@pytest.mark.asyncio
async def test_reconcile_serializes_multiple_recoverable_continuations() -> None:
    store = _FakeStore()
    coordinator = _FakeContinuationCoordinator(
        run_id="run-multiple-recovery",
        durable_states=(
            DurableToolContinuationState(
                call_id="call-recovery-1",
                run_id="run-multiple-recovery",
                status="resolved",
                recoverable=True,
            ),
            DurableToolContinuationState(
                call_id="call-recovery-2",
                run_id="run-multiple-recovery",
                status="claimed",
                recoverable=True,
            ),
        ),
    )
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=_FakeContinuationIntentStore(),  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()
    first = actor._active_turn
    assert first is not None
    await asyncio.wait_for(first, timeout=1)
    for _ in range(10):
        if len(coordinator.continuation_calls) == 2 and not actor.has_active_turn:
            break
        await asyncio.sleep(0)

    assert [call["call_id"] for call in coordinator.continuation_calls] == [
        "call-recovery-1",
        "call-recovery-2",
    ]
    assert coordinator.max_active_continuations == 1


@pytest.mark.asyncio
async def test_shutdown_preserves_an_unresolved_permission_turn() -> None:
    store = _FakeStore()
    coordinator = _PendingPermissionCoordinator()
    actor = SessionActor(
        "automation:automation-1",
        owner_user_id="tenant-1",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    op = UserTurnOp(
        kind="user_turn",
        query="Run Dream.",
        actor="tenant-1",
        user_id="tenant-1",
        provider="xai",
        provider_model="grok-test",
        run_id="automation-attempt:pending-shutdown",
        surface="automation.scheduled",
    )
    task = asyncio.create_task(_run_admitted_turn(actor, op))
    actor._active_turn = task
    await asyncio.wait_for(coordinator.permission_persisted.wait(), timeout=1)

    await actor.close()
    with pytest.raises(asyncio.CancelledError):
        await task

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert [event.event for event in persisted_events] == [
        "run_started",
        "tool_permission_request",
    ]
