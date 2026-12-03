from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
    ProposalRefBlock,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    tool_pool_request_payload,
)
from vestry.runtime.chat_run_events import TERMINAL_RUNTIME_EVENTS, ChatRunEventRecord
from vestry.runtime.chat_turn_control import (
    ChatProtocolRecordWrite,
    ChatTurnControlError,
    InMemoryChatTurnControl,
)
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    AssistantMessageDeltaEvent,
    AssistantMessageEvent,
    AssistantMessageStartedEvent,
    ReasoningDeltaEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunInterruptedEvent,
    RunOutput,
    RunStartedEvent,
    StreamErrorEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
    WorkActivityEvent,
)
from vestry.runtime.durable_intent import (
    DurableIntentClaim,
    DurableIntentState,
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
    NullDurableIntentCheckpointStore,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.permission_session import (
    DurableToolContinuationClaim,
    DurableToolContinuationState,
)
from vestry.runtime.run_latency import RunLatencyRegistry
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.session_actor import (
    SessionActor,
    ThreadForkOp,
    ToolPermissionOp,
    TurnStartOp,
)


class _AttachmentWorkspace:
    def __init__(self) -> None:
        self.committed: list[frozenset[str]] = []
        self.rolled_back: list[frozenset[str]] = []
        self.cloned: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.cancelled: list[tuple[str, str]] = []

    async def cancel_session(self, *, owner_id: str, session_id: str) -> None:
        self.cancelled.append((owner_id, session_id))

    async def commit_staged_session_data_files(self, **kwargs: Any) -> tuple[str, ...]:
        source_ids = kwargs["source_ids"]
        self.committed.append(source_ids)
        return tuple(source_ids)

    async def rollback_session_data_files(self, **kwargs: Any) -> None:
        self.rolled_back.append(kwargs["source_ids"])

    async def clone_session_data_files(self, **kwargs: Any) -> tuple[Any, ...]:
        self.cloned.append((kwargs["source_session_id"], kwargs["target_session_id"]))
        return ()

    async def delete_session_data(self, **kwargs: Any) -> None:
        self.deleted.append(kwargs["session_id"])


class _FailingForkTurnControl:
    async def fork_thread(self, **kwargs: Any) -> None:
        await kwargs["prepare_inputs"](())
        raise RuntimeError("db failed")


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
    await _admit_control_turn(actor, run_id=run_id, query="Original question")

    try:
        await actor._emit_aborted(run_id, reason="interrupted")
        terminal = store.batches[-1][2][-1]
        assert isinstance(terminal, RunInterruptedEvent)
        assert terminal.reason == "interrupted"
        assert terminal.usage is not None
        assert terminal.usage.cached_input_tokens == 80
        assert terminal.provider_model == "glm-5.2"
        assert store.response_items == [
            {
                "type": "message",
                "role": "user",
                "content": "Original question",
                "run_id": run_id,
            },
            {
                "type": "message",
                "role": "user",
                "content": (
                    "<turn_aborted>\n"
                    "The user interrupted the previous turn on purpose. Any "
                    "running unified exec processes may still be running in the "
                    "background. If any tools/commands were aborted, they may "
                    "have partially executed.\n"
                    "</turn_aborted>"
                ),
                "run_id": run_id,
            },
        ]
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


@pytest.mark.asyncio
async def test_turn_admission_commits_referenced_staged_attachments() -> None:
    workspace = _AttachmentWorkspace()
    actor = SessionActor(
        "session-attachments",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=_FakeStore(),  # type: ignore[arg-type]
        attachment_workspace=workspace,
    )
    op = TurnStartOp(
        kind="turn/start",
        query="Analyze the file",
        actor="dev-token",
        user_id="dev-token",
        provider="glm",
        provider_model="glm-5.2",
        run_id=str(uuid4()),
        input_items=(
            {"type": "text", "text": "Analyze the file"},
            {
                "type": "file",
                "sourceId": "attachment:statement",
                "name": "statement.csv",
            },
        ),
    )
    try:
        assert (await actor._admit_turn_start(op)).turn.id == op.run_id
        assert actor._active_turn is not None
        await actor._active_turn
        assert workspace.committed == [frozenset({"attachment:statement"})]
        assert workspace.rolled_back == []
    finally:
        await actor.close()


@pytest.mark.asyncio
async def test_fork_compensates_prepared_attachment_data_when_database_fork_fails() -> (
    None
):
    workspace = _AttachmentWorkspace()
    actor = SessionActor(
        "source-thread",
        owner_user_id="dev-token",
        coordinator=object(),  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
        attachment_workspace=workspace,
        turn_control=_FailingForkTurnControl(),  # type: ignore[arg-type]
    )
    with pytest.raises(RuntimeError, match="db failed"):
        await actor._dispatch(
            ThreadForkOp(
                kind="thread/fork",
                actor="dev-token",
                new_thread_id="target-thread",
                metadata={},
            )
        )
    assert workspace.cloned == [("source-thread", "target-thread")]
    assert workspace.deleted == ["target-thread"]


def _final_response_identity(
    run_id: str,
    *,
    item_id: str | None = None,
    response_id: str | None = None,
    output_index: int = 0,
    provider_turn: int = 0,
) -> dict[str, object]:
    return {
        "response_id": response_id,
        "item_id": item_id or f"{run_id}:assistant",
        "output_index": output_index,
        "provider_turn": provider_turn,
        "phase": "final_answer",
    }


async def _run_admitted_turn(actor: SessionActor, op: TurnStartOp) -> None:
    if op.run_id is None:
        op = replace(op, run_id=str(uuid4()))
    await _admit_control_turn(actor, run_id=op.run_id, query=op.query)
    runtime_metadata = await actor._admission_runtime_metadata(
        op,
        dict(op.runtime_metadata or {}),
    )
    await actor._run_turn(replace(op, runtime_metadata=runtime_metadata))


class _ControlIntentFence(NullDurableIntentCheckpointStore):
    async def admit(self, *_args: Any, **_kwargs: Any) -> bool:
        return True


async def _admit_control_turn(
    actor: SessionActor,
    *,
    run_id: str,
    query: str,
) -> None:
    if isinstance(actor._turn_control, InMemoryChatTurnControl):
        actor._turn_control.intent_store = _ControlIntentFence()
    await actor._turn_control.admit_start(
        checkpoint=IntentFrontierCheckpoint(
            phase="admitted",
            run_id=run_id,
            session_id=actor.session_id,
            user_id=actor.owner_user_id,
            actor=actor.owner_user_id,
            query=query,
            provider="glm",
            provider_model="glm-5.2",
            runtime_metadata={},
            frontier_index=0,
        ),
        lease_id="00000000-0000-4000-8000-000000000001",
        kind="regular",
        client_user_message_id=None,
        input_items=({"type": "text", "text": query},),
    )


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

    async def append_thread_items(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str,
        items: tuple[dict[str, Any], ...],
        seqs: tuple[int, ...],
    ) -> list[ChatRunEventRecord]:
        records: list[ChatRunEventRecord] = []
        for item, seq in zip(items, seqs, strict=True):
            self._global_seq += 1
            records.append(
                ChatRunEventRecord(
                    global_seq=self._global_seq,
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user_id,
                    seq=seq,
                    item_kind="thread_item",
                    event=item,
                    created_at=datetime(2026, 5, 30, tzinfo=UTC),
                )
            )
        return records

    async def commit_terminal(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None = None,
        items: list[Any],
        terminal: RunCompletedEvent,
        preceding_events=(),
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
            events=[*preceding_events, terminal],
        )

    async def next_event_sequence(self, *, run_id, user_id):
        records = await self.list_events(run_id=run_id, user_id=user_id)
        return max((row.seq for row in records), default=-1) + 1

    async def terminal_event_name(self, *, run_id, user_id):
        records = await self.list_events(
            run_id=run_id, user_id=user_id, event_names=TERMINAL_RUNTIME_EVENTS
        )
        return records[-1].event["event"] if records else None

    async def has_permission_resolution(self, *, run_id, session_id, user_id, call_id):
        records = await self.list_events(
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            event_names=("tool_permission_resolved",),
        )
        return any(row.event["call_id"] == call_id for row in records)

    async def list_events(
        self,
        *,
        run_id: str | None = None,
        session_id: str | None = None,
        event_names=None,
        **_kwargs: Any,
    ) -> list[ChatRunEventRecord]:
        records: list[ChatRunEventRecord] = []
        global_seq = 0
        for stored_run_id, stored_session_id, batch in self.batches:
            for event in batch:
                global_seq += 1
                if (
                    (run_id is not None and stored_run_id != run_id)
                    or (session_id is not None and stored_session_id != session_id)
                    or (event_names is not None and event.event not in event_names)
                ):
                    continue
                records.append(
                    ChatRunEventRecord(
                        global_seq=global_seq,
                        run_id=stored_run_id,
                        session_id=stored_session_id,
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


@pytest.mark.asyncio
async def test_custom_execution_does_not_inherit_default_profile_label() -> None:
    actor = SessionActor(
        "session-custom-runtime-config",
        owner_user_id="dev-token",
        coordinator=object(),  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
    )

    config = await actor._prepare_thread_runtime_config(
        TurnStartOp(
            kind="turn/start",
            query="custom provider turn",
            actor="dev-token",
            user_id="dev-token",
            provider="custom",
            provider_model="custom-model",
            provider_options={"reasoning_effort": "medium"},
        )
    )

    assert config["model"] == "custom-model"
    assert config["modelProvider"] == "custom"
    assert config["reasoningEffort"] == "medium"
    assert "modelProfileId" not in config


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
            final_response_identity=_final_response_identity(run_id),
        )
        yield RunCompletedEvent(
            run_id=run_id,
            sequence=sequence + 2,
            output=output,
            final_response_identity=_final_response_identity(run_id),
        )


class _FinalizingTailCoordinator:
    def __init__(self) -> None:
        self.calls = 0
        self.tail_entered = asyncio.Event()
        self.release_tail = asyncio.Event()

    async def stream(self, **kwargs: Any):
        self.calls += 1
        call_number = self.calls
        run_id = str(kwargs["_run_id"])
        sequence = int(kwargs["_sequence_start"])
        session_id = str(kwargs["session_id"])
        yield RunStartedEvent(
            run_id=run_id,
            sequence=sequence,
            input=str(kwargs["query"]),
            thread_id=session_id,
        )
        output = _run_output(
            f"completed-{call_number}",
            run_id=run_id,
            session_id=session_id,
        )
        yield AnswerDocumentEvent(
            run_id=run_id,
            sequence=sequence + 1,
            document=output.document,
            attribution=output.attribution,
            final_response_identity=_final_response_identity(run_id),
        )
        yield RunCompletedEvent(
            run_id=run_id,
            sequence=sequence + 2,
            output=output,
            final_response_identity=_final_response_identity(run_id),
        )
        if call_number == 1:
            self.tail_entered.set()
            await self.release_tail.wait()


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
            if not kwargs.get("_resolution_already_published", False):
                yield ToolPermissionResolvedEvent(
                    run_id=run_id,
                    sequence=sequence,
                    call_id=str(kwargs["call_id"]),
                    tool_name="remember",
                    decision="allow" if kwargs["approved"] else "deny",
                    answers=kwargs.get("answers"),
                )
                sequence += 1
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence,
                document=output.document,
                attribution=output.attribution,
                final_response_identity=_final_response_identity(run_id),
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 1,
                output=output,
                final_response_identity=_final_response_identity(run_id),
            )
        finally:
            self.active_continuations -= 1


class _FakeContinuationIntentStore(NullDurableIntentCheckpointStore):
    def __init__(self) -> None:
        self.completed: list[tuple[str, str | None]] = []
        self.released: list[tuple[str, str]] = []
        self.abandoned: list[tuple[str, str | None]] = []

    async def admit(self, *_args: Any, **_kwargs: Any) -> bool:
        return True

    async def claim_for_tool_continuation(self, **_kwargs: Any) -> object:
        return SimpleNamespace(checkpoint=SimpleNamespace(frontier_index=7))

    async def renew_for_tool_continuation(self, **_kwargs: Any) -> bool:
        return True

    async def exists_active(self, **_kwargs: Any) -> bool:
        return True

    async def complete(
        self, *, run_id: str, lease_id: str | None, **_kwargs: Any
    ) -> bool:
        self.completed.append((run_id, lease_id))
        return True

    async def release(self, *, run_id: str, lease_id: str, **_kwargs: Any) -> bool:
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

    async def cancellation_requested(self, **_kwargs: Any) -> bool:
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
    await _admit_control_turn(
        actor,
        run_id=run_id,
        query="Help me allocate my budget.",
    )
    subscriber = actor.attach(actor="dev-token")
    subscriber.register_interrupt(run_id, "interrupt-1")
    subscriber.register_interrupt(run_id, "interrupt-2")

    await actor._request_interrupt(run_id)

    from vestry.presentation.routers.agents import _ws_response_send_loop, _ws_send_loop

    class _WireClosed(Exception):
        pass

    class _WebSocket:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self.limit = 2

        async def send_json(self, message: dict[str, Any]) -> None:
            self.sent.append(message)
            if len(self.sent) == self.limit:
                raise _WireClosed

    websocket = _WebSocket()
    with pytest.raises(_WireClosed):
        await _ws_response_send_loop(websocket, subscriber)
    websocket.limit = 3
    with pytest.raises(_WireClosed):
        await _ws_send_loop(websocket, subscriber, after_seq=-1)  # type: ignore[arg-type]

    wire = websocket.sent
    interrupt_indexes = [
        index
        for index, message in enumerate(wire)
        if message.get("id") in {"interrupt-1", "interrupt-2"}
    ]
    terminal_index = next(
        index
        for index, message in enumerate(wire)
        if message.get("method") == "turn/completed"
    )
    assert len(interrupt_indexes) == 2
    assert max(interrupt_indexes) < terminal_index

    terminal = store.batches[-1][2][-1]
    assert isinstance(terminal, RunInterruptedEvent)
    assert terminal.reason == "interrupted"
    assert intent_store.abandoned == [(run_id, None)]
    assert [call["call_id"] for call in coordinator.repair_calls] == [call_id]


@pytest.mark.asyncio
async def test_overlapping_turn_start_atomically_steers_the_active_turn() -> None:
    from vestry.presentation.routers.agents import _execute_ws_request
    from vestry.presentation.schemas.ws import TurnStartRequestModel

    store = _FakeStore()
    coordinator = _PendingPermissionCoordinator()
    thread_id = "00000000-0000-4000-8000-000000000001"
    actor = SessionActor(
        thread_id,
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    await actor.ensure_started()
    first = await _execute_ws_request(
        actor,
        TurnStartRequestModel.model_validate(
            {
                "id": "request-1",
                "method": "turn/start",
                "params": {
                    "threadId": thread_id,
                    "clientUserMessageId": "message-1",
                    "input": [{"type": "text", "text": "Start the active turn"}],
                    "model": "glm-5.2",
                    "effort": "high",
                },
            }
        ),
        actor="dev-token",
        thread_id=thread_id,
    )
    await asyncio.wait_for(coordinator.permission_persisted.wait(), timeout=1)

    second = await _execute_ws_request(
        actor,
        TurnStartRequestModel.model_validate(
            {
                "id": "request-2",
                "method": "turn/start",
                "params": {
                    "threadId": thread_id,
                    "clientUserMessageId": "message-2",
                    "input": [
                        {"type": "text", "text": "Steer the active turn instead"}
                    ],
                    "model": "glm-5.2",
                    "effort": "high",
                },
            }
        ),
        actor="dev-token",
        thread_id=thread_id,
    )

    assert first.result is not None and second.result is not None
    assert second.result["turn"]["id"] == first.result["turn"]["id"]
    assert second.result["turn"]["status"] == "inProgress"
    assert second.result["turn"]["items"] == []
    assert second.result["turn"]["itemsView"] == "notLoaded"
    pending = await actor._turn_control.drain_pending_inputs(
        user_id="dev-token",
        thread_id=thread_id,
        turn_id=first.result["turn"]["id"],
    )
    assert [item.client_user_message_id for item in pending.inputs] == ["message-2"]

    await actor.close()


@pytest.mark.asyncio
async def test_turn_start_waits_for_terminal_tail_then_starts_a_real_turn() -> None:
    from vestry.presentation.routers.agents import _execute_ws_request
    from vestry.presentation.schemas.ws import TurnStartRequestModel

    store = _FakeStore()
    coordinator = _FinalizingTailCoordinator()
    thread_id = "00000000-0000-4000-8000-000000000002"
    actor = SessionActor(
        thread_id,
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    await actor.ensure_started()

    def request(request_id: str, message_id: str, text: str) -> TurnStartRequestModel:
        return TurnStartRequestModel.model_validate(
            {
                "id": request_id,
                "method": "turn/start",
                "params": {
                    "threadId": thread_id,
                    "clientUserMessageId": message_id,
                    "input": [{"type": "text", "text": text}],
                    "model": "glm-5.2",
                    "effort": "high",
                },
            }
        )

    first = await _execute_ws_request(
        actor,
        request("request-1", "message-1", "hi"),
        actor="dev-token",
        thread_id=thread_id,
    )
    await asyncio.wait_for(coordinator.tail_entered.wait(), timeout=1)
    second_task = asyncio.create_task(
        _execute_ws_request(
            actor,
            request("request-2", "message-2", "create a goal"),
            actor="dev-token",
            thread_id=thread_id,
        )
    )
    await asyncio.sleep(0)

    assert not second_task.done()
    coordinator.release_tail.set()
    second = await asyncio.wait_for(second_task, timeout=1)

    assert first.result is not None and second.result is not None
    assert second.result["turn"]["id"] != first.result["turn"]["id"]
    assert await actor._turn_control.thread_turn_ids(
        user_id="dev-token",
        thread_id=thread_id,
    ) == (first.result["turn"]["id"], second.result["turn"]["id"])

    await actor.close()


@pytest.mark.asyncio
async def test_turn_setup_failure_is_a_request_error_without_a_phantom_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-setup-failure",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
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
    submission = actor.submit(
        TurnStartOp(
            kind="turn/start",
            query="Start a turn",
            actor="dev-token",
            user_id="dev-token",
            provider="glm",
            provider_model="glm-5.2",
            run_id="run-setup-failure",
            received_at_ns=1_900_000_000,
        )
    )

    result = await asyncio.wait_for(submission, timeout=1)

    assert result.error is not None
    assert result.error.code == "TURN_START_FAILED"
    assert str(result.error) == "timezone unavailable"
    assert store.batches == []
    with pytest.raises(KeyError):
        registry.snapshot("run-setup-failure")

    await actor.close()


@pytest.mark.asyncio
async def test_durable_admission_pins_business_date_before_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _IntentStore(NullDurableIntentCheckpointStore):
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
        TurnStartOp(
            kind="turn/start",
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
            TurnStartOp(
                kind="turn/start",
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

    class _IntentStore(NullDurableIntentCheckpointStore):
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
        TurnStartOp(
            kind="turn/start",
            query="分析收支",
            actor="dev-token",
            user_id="dev-token",
            provider="glm",
            provider_model="glm-5.2",
            run_id=run_id,
            runtime_metadata={"intent_lease_id": lease_id},
        ),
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
                final_response_identity=_final_response_identity(run_id),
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
        TurnStartOp(
            kind="turn/start",
            query="Trigger a collision",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            run_id=run_id,
        ),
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
    actor = SessionActor(
        "session-terminal-failure",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=_UnavailableStore(),  # type: ignore[arg-type]
    )

    actor._schedule_continuation_recovery = lambda _delay: None
    await _run_admitted_turn(
        actor,
        TurnStartOp(
            kind="turn/start",
            query="Start a turn",
            actor="dev-token",
            user_id="dev-token",
            provider="glm",
            provider_model="glm-5.2",
            run_id="run-terminal-failure",
            received_at_ns=2_900_000_000,
        ),
    )

    assert len(actor._pending) == 1

    with pytest.raises(KeyError):
        registry.snapshot("run-terminal-failure")


@pytest.mark.asyncio
async def test_completed_actor_turn_accepts_its_browser_paint_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.presentation.routers.agents import _execute_ws_request
    from vestry.presentation.schemas.ws import LatencyObservationRequestModel

    registry = RunLatencyRegistry(clock_ns=lambda: 3_000_000_000)
    monkeypatch.setattr("vestry.runtime.session_actor.run_latency_registry", registry)
    monkeypatch.setattr("vestry.runtime.run_latency.run_latency_registry", registry)
    actor = SessionActor(
        "session-paint",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
    )
    await _run_admitted_turn(
        actor,
        TurnStartOp(
            kind="turn/start",
            query="Hello",
            actor="dev-token",
            user_id="dev-token",
            provider="glm",
            provider_model="glm-5.2",
            run_id="run-paint",
            client_user_message_id="message-paint",
            received_at_ns=2_900_000_000,
        ),
    )
    await _execute_ws_request(
        actor,
        LatencyObservationRequestModel(
            id="paint",
            params={
                "runId": "run-paint",
                "clientTurnId": "message-paint",
                "milestone": "browser_first_agent_message_paint",
                "elapsedMs": 125.0,
            },
        ),
        actor="dev-token",
        thread_id="session-paint",
    )
    assert registry.percentiles()["browser_first_agent_message_paint"] == {
        "count": 1,
        "p50_ms": 125.0,
        "p90_ms": 125.0,
    }
    await actor.close()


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
        TurnStartOp(
            kind="turn/start",
            query="结合我的真实历史开支 给我六月预算",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            run_id="run-1",
        ),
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
            "item_id": "run-1:assistant",
            "output_index": 0,
            "provider_turn": 0,
        },
    ]
    assert store.completed_rollout_commits == 1
    assert store.write_order == [
        "events:run_started",
        "response_items",
        "events:answer_document,run_completed",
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
            yield ToolResultEvent(
                run_id=run_id,
                sequence=sequence + 1,
                call_id="call-bookkeeping",
                tool_name="propose_transaction",
                status="success",
                outcome={
                    "schema_version": 2,
                    "kind": "succeeded",
                    "execution_state": "completed",
                    "side_effect_state": "none",
                    "response_action": "continue",
                    "error_code": None,
                },
                summary="Prepared transaction proposal",
                output={
                    "summary": "Prepared transaction proposal",
                    "proposal_group": {
                        "group_id": "grp-bookkeeping",
                        "kind": "transaction_batch",
                        "status": "pending",
                        "title": "1 transaction ready",
                        "summary": "",
                        "version": 1,
                        "items": [],
                    },
                    "answer_part": {
                        "type": "proposal_ref",
                        "group_id": "grp-bookkeeping",
                    },
                    "answer_token": "[proposal:grp-bookkeeping]",
                    "render_contract": "proposal_anchor_v1",
                },
                display={
                    "schema_version": 2,
                    "user_facing_name": "Propose transaction",
                    "group": "proposal",
                    "capability_kind": "action",
                    "interaction_kind": "proposal",
                    "activity_surface": "work",
                    "result_surface": "answer_body",
                    "result_kind": "approval",
                    "state": "success",
                },
            )
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence + 2,
                document=document,
                attribution=attribution,
                final_response_identity=_final_response_identity(run_id),
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 3,
                output=output,
                final_response_identity=_final_response_identity(run_id),
            )

    store = _FakeStore()
    actor = SessionActor(
        "session-proposal-only",
        owner_user_id="dev-token",
        coordinator=_ProposalOnlyCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")

    await _run_admitted_turn(
        actor,
        TurnStartOp(
            kind="turn/start",
            query="消费记账, 打车 66.8",
            actor="dev-token",
            user_id="dev-token",
            provider="deepseek",
            provider_model="deepseek-test",
        ),
    )

    assert [item.get("role") for item in store.response_items] == [
        "user",
        "assistant",
    ]
    assert store.response_items[0]["content"] == "消费记账, 打车 66.8"
    assert store.response_items[1]["phase"] == "final_answer"
    assert store.response_items[1]["content"] == "[proposal:grp-bookkeeping]"
    notifications = []
    while not subscriber.queue.empty():
        message = subscriber.queue.get_nowait()
        if message.get("type") == "protocol_record":
            notifications.append(message["data"])
    tool_result_index = next(
        index
        for index, notification in enumerate(notifications)
        if notification["method"] == "item/completed"
        and notification["params"].get("item", {}).get("type") == "dynamicToolCall"
    )
    tool_result = notifications[tool_result_index]["params"]["item"]
    assert tool_result["success"] is True
    assert tool_result["output"]["proposal_group"]["group_id"] == "grp-bookkeeping"
    answer_index = next(
        index
        for index, notification in enumerate(notifications)
        if notification["method"] == "vestry/answer/document"
    )
    assert tool_result_index < answer_index


@pytest.mark.asyncio
async def test_session_actor_reasoning_streams_without_database_writes() -> None:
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
    await _admit_control_turn(actor, run_id=event.run_id, query="reasoning")

    await actor._enqueue_event(event)

    assert store.batches == []
    transient = subscriber.queue.get_nowait()
    assert transient == {
        "method": "item/reasoning/textDelta",
        "params": {
            "threadId": actor.session_id,
            "turnId": event.run_id,
            "itemId": event.window_id,
            "delta": "smooth",
            "textOffset": 0,
            "contentIndex": 0,
        },
    }
    assert actor.transient_notifications() == (transient,)
    await actor._enqueue_event(
        StreamErrorEvent(
            run_id=event.run_id,
            sequence=1,
            error=RunError(
                code="PROVIDER_STREAM_ERROR",
                message="connection reset by peer",
                retryable=True,
            ),
            attempt=1,
            retry_after_ms=0,
        )
    )
    retryable_error = subscriber.queue.get_nowait()
    assert retryable_error["data"] == {
        "method": "error",
        "seq": retryable_error["seq"],
        "params": {
            "error": {
                "message": "connection reset by peer",
                "codexErrorInfo": "other",
                "additionalDetails": None,
            },
            "willRetry": True,
            "threadId": actor.session_id,
            "turnId": event.run_id,
        },
    }
    await actor.close()


@pytest.mark.asyncio
async def test_session_actor_persists_assistant_items_not_token_deltas() -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-assistant-batching",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    run_id = "run-assistant-batching"
    item_id = "assistant-batching-item"
    await _admit_control_turn(actor, run_id=run_id, query="stream smoothly")

    await actor._enqueue_event(
        AssistantMessageStartedEvent(
            run_id=run_id,
            sequence=0,
            item_id=item_id,
            phase="commentary",
            output_index=0,
        )
    )
    assert [event.event for event in store.batches[0][2]] == [
        "assistant_message_started"
    ]

    await actor._enqueue_event(
        AssistantMessageDeltaEvent(
            run_id=run_id,
            sequence=1,
            item_id=item_id,
            phase="commentary",
            output_index=0,
            delta="first",
        )
    )
    assert [event.event for event in store.batches[0][2]] == [
        "assistant_message_started",
    ]

    await actor._enqueue_event(
        AssistantMessageDeltaEvent(
            run_id=run_id,
            sequence=2,
            item_id=item_id,
            phase="commentary",
            output_index=0,
            delta=" tail",
        )
    )
    await actor._enqueue_event(
        AssistantMessageEvent(
            run_id=run_id,
            sequence=3,
            item_id=item_id,
            phase="commentary",
            status="completed",
            output_index=0,
            text="first tail",
        )
    )
    assert len(store.batches) == 2
    assert actor.transient_notifications() == ()
    assert [event.event for event in store.batches[1][2]] == [
        "assistant_message",
    ]
    await actor.close()


@pytest.mark.asyncio
async def test_verified_final_agent_item_completes_once_with_authoritative_text() -> (
    None
):
    class _VerifiedStreamingCoordinator(_FakeCoordinator):
        async def stream(self, **kwargs: Any):
            run_id = str(kwargs.get("_run_id") or "run-verified-stream")
            sequence = int(kwargs["_sequence_start"])
            item_id = "assistant-verified"
            yield RunStartedEvent(
                run_id=run_id,
                sequence=sequence,
                input=str(kwargs["query"]),
                thread_id=str(kwargs["session_id"]),
            )
            yield AssistantMessageStartedEvent(
                run_id=run_id,
                sequence=sequence + 1,
                item_id=item_id,
                phase="final_answer",
                output_index=0,
            )
            yield AssistantMessageDeltaEvent(
                run_id=run_id,
                sequence=sequence + 2,
                item_id=item_id,
                phase="final_answer",
                output_index=0,
                delta="draft answer",
            )
            yield AssistantMessageEvent(
                run_id=run_id,
                sequence=sequence + 3,
                item_id=item_id,
                phase="final_answer",
                output_index=0,
                text="draft answer",
            )
            output = _run_output(
                "verified answer",
                run_id=run_id,
                session_id=str(kwargs["session_id"]),
            )
            identity = {
                "response_id": None,
                "item_id": item_id,
                "phase": "final_answer",
                "output_index": 0,
                "provider_turn": 0,
            }
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence + 4,
                document=output.document,
                attribution=output.attribution,
                final_response_identity=identity,
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 5,
                output=output,
                final_response_identity=identity,
            )

    store = _FakeStore()
    actor = SessionActor(
        "session-verified-stream",
        owner_user_id="dev-token",
        coordinator=_VerifiedStreamingCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")

    await _run_admitted_turn(
        actor,
        TurnStartOp(
            kind="turn/start",
            query="verify this answer",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            run_id="run-verified-stream",
        ),
    )

    notifications: list[dict[str, Any]] = []
    while not subscriber.queue.empty():
        message = subscriber.queue.get_nowait()
        if message.get("type") == "protocol_record":
            notifications.append(message["data"])
    completions = [
        notification
        for notification in notifications
        if notification.get("method") == "item/completed"
        and notification.get("params", {}).get("item", {}).get("id")
        == "assistant-verified"
    ]
    assert len(completions) == 1
    assert completions[0]["params"]["item"]["text"] == "verified answer"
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
        TurnStartOp(
            kind="turn/start",
            query="晚餐 128",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
        ),
    )

    persisted_events = [
        event.event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert persisted_events == ["run_started", "run_failed"]
    delivered: list[dict[str, Any]] = []
    while not subscriber.queue.empty():
        message = subscriber.queue.get_nowait()
        if message.get("type") == "protocol_record":
            delivered.append(message["data"])
    assert [str(notification["method"]) for notification in delivered] == [
        "turn/started",
        "item/started",
        "item/completed",
        "error",
        "turn/completed",
    ]
    error_notification = next(
        notification for notification in delivered if notification["method"] == "error"
    )
    failed_turn = next(
        notification
        for notification in delivered
        if notification["method"] == "turn/completed"
    )
    assert (
        error_notification["params"]["error"]
        == (failed_turn["params"]["turn"]["error"])
    )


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
    await _admit_control_turn(
        actor,
        run_id="run-permission-1",
        query="Approved tool permission for remember.",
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
        "tool_permission_resolved",
        "run_failed",
    ]
    # The coordinator-issued completed event at sequence 3 failed its atomic
    # rollout commit. The actor's synthetic terminal therefore starts at the
    # next owned sequence instead of rewriting the failed event envelope.
    assert [event.sequence for event in persisted_events] == [0, 1, 4]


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
            "phase": "final_answer",
        },
    )

    items = actor._completed_response_items(
        completed=completed,
        provider_visible_query="晚餐 128",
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
        TurnStartOp(
            kind="turn/start",
            query="Original question",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            mentions=(mention,),
            run_id="run-1",
            received_at_ns=123_456_789,
        ),
    )

    assert store.response_items[0]["content"] == "Original question"
    assert coordinator.calls[0]["mentions"] == [mention]
    assert coordinator.calls[0]["_preparation_started_at_ns"] == 123_456_789
    assert coordinator.calls[0]["_actor_timezone"] == "UTC"


@pytest.mark.asyncio
async def test_financial_mission_forwards_exact_turn_model_to_coordinator() -> None:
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
        TurnStartOp(
            kind="turn/start",
            query="analyse my monthly spending",
            actor="dev-token",
            user_id="dev-token",
            provider="deepseek",
            provider_model="deepseek-v4-flash-vision-exp",
            provider_options={"thinking": True, "reasoning_effort": "high"},
            runtime_metadata={
                "financial_mission_mode": "required",
                "financial_mission_source_id": "fastest-rising-categories",
                "model_profile_id": ("deepseek-v4-flash-vision-exp-effort-high"),
            },
        ),
    )

    assert coordinator.calls[0]["provider"] == "deepseek"
    assert coordinator.calls[0]["provider_model"] == ("deepseek-v4-flash-vision-exp")
    assert coordinator.calls[0]["provider_options"] == {
        "thinking": True,
        "reasoning_effort": "high",
    }
    assert coordinator.calls[0]["_runtime_metadata"]["financial_mission_mode"] == (
        "required"
    )
    assert (
        coordinator.calls[0]["_runtime_metadata"]["financial_mission_source_id"]
        == "fastest-rising-categories"
    )
    assert (
        "financial_mission_expected_nodes"
        not in coordinator.calls[0]["_runtime_metadata"]
    )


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
        TurnStartOp(
            kind="turn/start",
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
        ),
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
    await _admit_control_turn(
        actor,
        run_id="run-permission-1",
        query="Approved tool permission for remember.",
    )

    ack = await actor._dispatch(
        ToolPermissionOp(
            kind="tool_permission",
            call_id="call_remember_1",
            approved=True,
            actor="dev-token",
            user_id="dev-token",
        )
    )
    assert ack == {}
    events_at_ack = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert any(event.event == "tool_permission_resolved" for event in events_at_ack)
    if actor._active_turn is not None:
        await asyncio.wait_for(actor._active_turn, timeout=1)

    assert coordinator.resolve_calls[0]["call_id"] == "call_remember_1"
    continuation = coordinator.continuation_calls[0]
    assert callable(continuation["_pending_input_source"])
    assert callable(continuation["_prepare_input_resume"])
    assert coordinator.continuation_calls == [
        {
            "session_id": "session-1",
            "call_id": "call_remember_1",
            "approved": True,
            "actor": "dev-token",
            "user_id": "dev-token",
            "answers": None,
            "_intent_lease_id": coordinator.claim_leases["call_remember_1"],
            "_intent_frontier_index": 7,
            "_sequence_start": 1,
            "_persistence_receipt": coordinator.continuation_calls[0][
                "_persistence_receipt"
            ],
            "_resolution_already_published": False,
            "_pending_input_source": continuation["_pending_input_source"],
            "_prepare_input_resume": continuation["_prepare_input_resume"],
        }
    ]
    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert [event.event for event in persisted_events] == [
        "run_started",
        "tool_permission_resolved",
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
            "item_id": "run-permission-1:assistant",
            "output_index": 0,
            "provider_turn": 0,
        },
    ]


@pytest.mark.asyncio
async def test_permission_recovery_failure_uses_next_persisted_sequence() -> None:
    run_id = "run-corrupt-permission-recovery"
    call_id = "call-corrupt-permission-recovery"

    class CorruptIntentStore(_FakeContinuationIntentStore):
        async def claim_for_tool_continuation(self, **_kwargs: Any) -> object:
            raise RuntimeError("Stored durable intent checkpoint schema is invalid")

    store = _FakeStore()
    await store.append_batch(
        run_id=run_id,
        session_id="session-corrupt-permission-recovery",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input="Ask a question.",
                thread_id="session-corrupt-permission-recovery",
            ),
            ToolPermissionRequestEvent(
                run_id=run_id,
                sequence=1,
                call_id=call_id,
                tool_name="ask_user_question",
                arguments={},
                reason="User input required.",
            ),
        ],
    )
    coordinator = _FakeContinuationCoordinator(run_id=run_id)
    actor = SessionActor(
        "session-corrupt-permission-recovery",
        owner_user_id="dev-token",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=CorruptIntentStore(),  # type: ignore[arg-type]
    )
    await _admit_control_turn(
        actor,
        run_id=run_id,
        query="Ask a question.",
    )

    await actor._run_tool_permission_continuation(
        ToolPermissionOp(
            kind="tool_permission",
            call_id=call_id,
            approved=True,
            actor="dev-token",
            user_id="dev-token",
            run_id=run_id,
            recovery=True,
        )
    )

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert [event.sequence for event in persisted_events] == [0, 1, 2]
    assert isinstance(persisted_events[-1], RunFailedEvent)
    assert persisted_events[-1].error.message == (
        "Stored durable intent checkpoint schema is invalid"
    )


@pytest.mark.asyncio
async def test_tool_permission_dispatch_rejects_failed_durable_resolution() -> None:
    class FailedPermissionCoordinator(_FakeCoordinator):
        async def resolve_tool_permission(self, **_kwargs: Any):
            raise RuntimeError("durable permission commit failed")

    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        coordinator=FailedPermissionCoordinator(),  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
    )

    with pytest.raises(ChatTurnControlError) as exc_info:
        await actor._dispatch(
            ToolPermissionOp(
                kind="tool_permission",
                call_id="call-failed-commit",
                approved=True,
                actor="dev-token",
                user_id="dev-token",
            )
        )

    assert exc_info.value.code == "TOOL_PERMISSION_RESOLUTION_FAILED"


@pytest.mark.asyncio
async def test_tool_permission_dispatch_waits_for_publication_and_rejects_failure() -> (
    None
):
    class FailingPermissionPublicationStore(_FakeStore):
        def __init__(self) -> None:
            super().__init__()
            self.failed_once = False

        async def append_batch(self, **kwargs: Any) -> list[ChatRunEventRecord]:
            events = kwargs["events"]
            if not self.failed_once and any(
                isinstance(event, ToolPermissionResolvedEvent) for event in events
            ):
                self.failed_once = True
                raise RuntimeError("permission event append failed")
            return await super().append_batch(**kwargs)

    store = FailingPermissionPublicationStore()
    await store.append_batch(
        run_id="run-permission-publication-failure",
        session_id="session-permission-publication-failure",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id="run-permission-publication-failure",
                sequence=0,
                input="Approve remember.",
                thread_id="session-permission-publication-failure",
            )
        ],
    )
    actor = SessionActor(
        "session-permission-publication-failure",
        owner_user_id="dev-token",
        coordinator=_FakeContinuationCoordinator(
            run_id="run-permission-publication-failure"
        ),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=_FakeContinuationIntentStore(),  # type: ignore[arg-type]
    )
    await _admit_control_turn(
        actor,
        run_id="run-permission-publication-failure",
        query="Approve remember.",
    )

    with pytest.raises(ChatTurnControlError) as exc_info:
        await actor._dispatch(
            ToolPermissionOp(
                kind="tool_permission",
                call_id="call-publication-failure",
                approved=True,
                actor="dev-token",
                user_id="dev-token",
            )
        )

    assert exc_info.value.code == "TOOL_PERMISSION_RESOLUTION_PUBLICATION_FAILED"
    assert store.failed_once is True
    if actor._active_turn is not None:
        await asyncio.wait_for(actor._active_turn, timeout=1)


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
async def test_reconcile_interrupts_orphaned_unresolved_tool_permission() -> None:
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
    await _admit_control_turn(actor, run_id=run_id, query="Run Dream.")

    await actor._reconcile_running_turns()

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert isinstance(persisted_events[-1], RunInterruptedEvent)
    assert persisted_events[-1].sequence == 2
    assert persisted_events[-1].reason == "server_restart"


@pytest.mark.asyncio
async def test_reconcile_interrupts_run_after_permission_was_resolved() -> None:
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
    await _admit_control_turn(actor, run_id=run_id, query="Remember this.")

    await actor._reconcile_running_turns()

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert isinstance(persisted_events[-1], RunInterruptedEvent)
    assert persisted_events[-1].reason == "server_restart"


@pytest.mark.asyncio
async def test_reconcile_continues_after_existing_protocol_record_conflict() -> None:
    store = _FakeStore()
    run_id = "run-protocol-conflict-after-restart"
    store.running_ids = [run_id]
    await store.append_batch(
        run_id=run_id,
        session_id="session-protocol-conflict",
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input="Continue recovery.",
                thread_id="session-protocol-conflict",
            )
        ],
    )
    actor = SessionActor(
        "session-protocol-conflict",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    await _admit_control_turn(actor, run_id=run_id, query="Continue recovery.")
    turn = await actor._turn_control.get_turn(
        user_id="dev-token", thread_id=actor.session_id, turn_id=run_id
    )
    await actor._turn_control.append_protocol_records(
        user_id="dev-token",
        thread_id=actor.session_id,
        turn_id=run_id,
        records=[
            ChatProtocolRecordWrite(
                source_key=f"rollout:{run_id}:emitted_event:0",
                source_sequence=1,
                record_kind="turn_started",
                payload={
                    "turn": {
                        **turn.wire(items=(), items_view="notLoaded"),
                        "legacyField": True,
                    }
                },
            )
        ],
    )
    original_project = actor._chat_protocol.project

    async def project(record, **_kwargs):
        if record.event.get("event") == "run_started":
            raise ChatTurnControlError(
                "PROTOCOL_RECORD_CONFLICT",
                "protocol record source already owns different content",
            )
        return await original_project(record, **_kwargs)

    actor._chat_protocol.project = AsyncMock(side_effect=project)

    await actor._reconcile_running_turns()

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert isinstance(persisted_events[-1], RunInterruptedEvent)
    assert persisted_events[-1].reason == "server_restart"


@pytest.mark.asyncio
async def test_reconcile_interrupts_canonical_active_turn_missing_from_event_scan() -> (
    None
):
    store = _FakeStore()
    run_id = "run-canonical-stale-after-restart"
    actor = SessionActor(
        "session-canonical-stale",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    await _admit_control_turn(actor, run_id=run_id, query="Finish this task.")

    await actor._reconcile_running_turns()

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert isinstance(persisted_events[-1], RunInterruptedEvent)
    assert persisted_events[-1].reason == "server_restart"
    assert (
        await actor._turn_control.active_turn(
            user_id="dev-token",
            thread_id="session-canonical-stale",
        )
        is None
    )


@pytest.mark.asyncio
async def test_reconcile_repairs_terminal_after_commit_delivery_gap() -> None:
    store = _FakeStore()
    run_id = "run-terminal-projection-gap"
    actor = SessionActor(
        "session-terminal-projection-gap",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    await _admit_control_turn(actor, run_id=run_id, query="Fail durably.")
    terminal = RunFailedEvent(
        run_id=run_id,
        sequence=0,
        error=RunError(
            code="EMBEDDER_UNAVAILABLE",
            message="Embedder unavailable",
            retryable=False,
        ),
    )
    await actor._turn_control.commit_terminal(
        user_id="dev-token",
        thread_id="session-terminal-projection-gap",
        turn_id=run_id,
        items=(),
        terminal=terminal,
    )
    assert not await actor._turn_control.protocol_records(
        user_id="dev-token",
        thread_id="session-terminal-projection-gap",
    )

    await actor._reconcile_running_turns()

    protocol_records = await actor._turn_control.protocol_records(
        user_id="dev-token",
        thread_id="session-terminal-projection-gap",
    )
    assert [record.record_kind for record in protocol_records] == [
        "error",
        "turn_completed",
        "context_marker",
    ]


@pytest.mark.asyncio
async def test_reconcile_does_not_reproject_durable_history() -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-already-projected",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=store,
    )
    await _admit_control_turn(actor, run_id="run-history", query="History")
    await store.append_batch(
        run_id="run-history",
        session_id=actor.session_id,
        user_id="dev-token",
        events=[
            RunStartedEvent(
                run_id="run-history",
                sequence=0,
                input="History",
                thread_id=actor.session_id,
            )
        ],
    )
    await actor._turn_control.commit_terminal(
        user_id="dev-token",
        thread_id=actor.session_id,
        turn_id="run-history",
        items=(),
        terminal=RunFailedEvent(
            run_id="run-history",
            sequence=1,
            error=RunError(code="FAILED", message="Failed", retryable=False),
        ),
    )
    records = await store.list_events(run_id="run-history")
    await actor._chat_protocol.project_batch(
        records, user_id="dev-token", thread_id=actor.session_id
    )
    actor._chat_protocol.project_batch = AsyncMock(
        wraps=actor._chat_protocol.project_batch
    )

    await actor._reconcile_running_turns()

    actor._chat_protocol.project_batch.assert_not_called()


@pytest.mark.asyncio
async def test_disconnected_waiter_does_not_restart_another_subscribers_reconciliation(
    monkeypatch,
):
    actor = SessionActor(
        "session-overlap",
        owner_user_id="owner",
        coordinator=_FakeCoordinator(),
        event_store=_FakeStore(),
    )
    entered, resume = asyncio.Event(), asyncio.Event()

    async def reconcile():
        entered.set()
        await resume.wait()

    shared = AsyncMock(side_effect=reconcile)
    monkeypatch.setattr(actor, "_reconcile_running_turns", shared)
    try:
        first = asyncio.create_task(actor.ensure_started())
        await entered.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(actor.ensure_started())
        await asyncio.sleep(0)
        resume.set()
        await second
        shared.assert_awaited_once()
    finally:
        resume.set()
        await actor.close()


@pytest.mark.asyncio
async def test_failed_reconciliation_is_retried_on_the_next_start(monkeypatch) -> None:
    actor = SessionActor(
        "session-recovery-retry",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=_FakeStore(),
    )
    pending = AsyncMock(side_effect=[TimeoutError("temporary"), []])
    monkeypatch.setattr(type(actor._turn_control), "unprojected_events", pending)
    try:
        with pytest.raises(TimeoutError):
            await actor.ensure_started()
        assert not actor._reconciled
        await actor.ensure_started()
        assert actor._reconciled
        assert pending.await_count == 2
    finally:
        await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal_kind", ["failed", "interrupted"])
async def test_reconcile_abandons_failed_intent_without_success_history_repair(
    terminal_kind: str,
) -> None:
    run_id = f"run-{terminal_kind}-history-gap"
    session_id = f"session-{terminal_kind}-history-gap"
    store = _FakeStore()
    terminal = (
        RunFailedEvent(
            run_id=run_id,
            sequence=0,
            error=RunError(code="TEST_FAILURE", message="Failed before history commit"),
        )
        if terminal_kind == "failed"
        else RunInterruptedEvent(run_id=run_id, sequence=0, reason="interrupted")
    )
    await store.append_batch(
        run_id=run_id, session_id=session_id, user_id="dev-token", events=[terminal]
    )
    intents = _FakeContinuationIntentStore()
    intents.list_states = AsyncMock(
        return_value=(
            DurableIntentState(
                run_id=run_id,
                status="active",
                recoverable=True,
                retry_after_seconds=None,
            ),
        )
    )
    actor = SessionActor(
        session_id,
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=intents,
    )
    actor._ensure_completed_interaction_persisted = AsyncMock(
        side_effect=AssertionError("A non-success terminal has no success to repair")
    )
    try:
        await actor._reconcile_running_turns()
        assert intents.abandoned == [(run_id, None)]
        assert intents.completed == []
        actor._ensure_completed_interaction_persisted.assert_not_awaited()
        assert await actor._terminal_event_name(run_id) == f"run_{terminal_kind}"
    finally:
        await actor.close()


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
        tool_pool_request=tool_pool_request_payload(
            ToolPoolRequest(provider="glm", model="glm-5.2")
        ),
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
        attribution_snapshot={"run_id": run_id, "session_id": session_id},
        contract_snapshot=IntentContractSnapshot(
            system_prompt="system",
            active_user_request="继续完成本月异常支出分析",
            tool_snapshot_id="sha256:" + "1" * 64,
            provider="glm",
            provider_model="glm-5.2",
        ),
    )

    class _IntentStore(NullDurableIntentCheckpointStore):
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
                final_response_identity=_final_response_identity(run_id),
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 1,
                output=output,
                final_response_identity=_final_response_identity(run_id),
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
    await _admit_control_turn(actor, run_id=run_id, query=checkpoint.query)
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
            "is_system": False,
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
    await _admit_control_turn(actor, run_id=run_id, query="Remember this.")

    await actor._reconcile_running_turns()
    recovery = actor._active_turn
    assert recovery is not None
    await asyncio.wait_for(recovery, timeout=1)

    assert [call["call_id"] for call in coordinator.continuation_calls] == [call_id]
    assert coordinator.continuation_calls[0]["_sequence_start"] == 3
    assert coordinator.continuation_calls[0]["_resolution_already_published"] is True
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
        events=[
            RunCompletedEvent(
                run_id=run_id,
                sequence=0,
                output=output,
                final_response_identity=_final_response_identity(run_id),
            )
        ],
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
            "run_id": run_id,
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
            return SimpleNamespace(checkpoint=SimpleNamespace(frontier_index=7))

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
    await _admit_control_turn(
        actor,
        run_id=run_id,
        query="Continue the permission frontier.",
    )

    await actor._reconcile_running_turns()
    recovery = actor._active_turn
    assert recovery is not None
    await asyncio.wait_for(recovery, timeout=1)

    assert intent_store.ordinary_claims == 0
    assert intent_store.continuation_claims == 1
    assert [call["call_id"] for call in coordinator.continuation_calls] == [call_id]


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
    await _admit_control_turn(
        actor,
        run_id="run-lease-expiry",
        query="Continue the permission frontier.",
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
    await _admit_control_turn(
        actor,
        run_id="run-multiple-recovery",
        query="Continue the permission frontier.",
    )

    await actor._reconcile_running_turns()
    first = actor._active_turn
    assert first is not None
    await asyncio.wait_for(first, timeout=1)
    for _ in range(10):
        if coordinator.repair_calls and not actor.has_active_turn:
            break
        await asyncio.sleep(0)

    assert [call["call_id"] for call in coordinator.continuation_calls] == [
        "call-recovery-1",
    ]
    assert [call["call_id"] for call in coordinator.repair_calls] == [
        "call-recovery-2",
    ]
    assert coordinator.max_active_continuations == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("has_checkpoint", [False, True])
async def test_shutdown_preserves_permission_only_with_durable_intent(
    has_checkpoint: bool,
) -> None:
    store = _FakeStore()
    coordinator = _PendingPermissionCoordinator()
    actor = SessionActor(
        "automation:automation-1",
        owner_user_id="tenant-1",
        coordinator=coordinator,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
        intent_checkpoint_store=(
            _FakeContinuationIntentStore() if has_checkpoint else None
        ),  # type: ignore[arg-type]
    )
    op = TurnStartOp(
        kind="turn/start",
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
    expected = [
        "run_started",
        "tool_permission_request",
    ]
    if not has_checkpoint:
        expected.append("run_interrupted")
    assert [event.event for event in persisted_events] == expected


@pytest.mark.asyncio
async def test_cancelled_fork_waits_for_attachment_copy_before_cleanup():
    started, finish = asyncio.Event(), asyncio.Event()

    class Workspace(_AttachmentWorkspace):
        async def clone_session_data_files(self, **kwargs):
            started.set()
            await finish.wait()
            return await super().clone_session_data_files(**kwargs)

    workspace = Workspace()
    actor = SessionActor(
        "source-thread",
        owner_user_id="dev-token",
        coordinator=object(),
        event_store=_FakeStore(),
        attachment_workspace=workspace,
        turn_control=_FailingForkTurnControl(),
    )
    task = asyncio.create_task(
        actor._dispatch(
            ThreadForkOp(
                kind="thread/fork",
                actor="dev-token",
                new_thread_id="target",
                metadata={},
            )
        )
    )
    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert workspace.deleted == []
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert workspace.cloned == [("source-thread", "target")]
    assert workspace.deleted == ["target"]


@pytest.mark.asyncio
async def test_interrupt_stops_yielded_analysis_before_terminal_without_write_gate(
    tmp_path,
):
    from vestry.analysis_runtime import (
        AnalysisExecRequest,
        AnalysisExecutionPolicy,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )
    from vestry.orchestrator.tools.analysis_workspace import analysis_workspace_scope

    class _ClaimedFence(_FakeContinuationIntentStore):
        async def request_cancellation(self, **_kwargs: Any) -> str:
            return "claimed"

        async def cancellation_requested(self, **_kwargs: Any) -> bool:
            raise AssertionError("Local Stop must not wait for another database read")

    service = AnalysisWorkspaceService(
        tmp_path / "workspace",
        execution_policy=AnalysisExecutionPolicy(wall_time_seconds=70),
    )
    await service.initialize(resolve_native_analysis_sandbox())
    scope = analysis_workspace_scope(
        owner_id="owner", session_id="chat", ledger_id=None
    )
    other_scope = analysis_workspace_scope(
        owner_id="owner", session_id="other-chat", ledger_id=None
    )
    task = None
    try:
        command = 'printf preserved > "$VESTRY_WORKSPACE_DIR/kept"; sleep 60'
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope, command=command, yield_time_ms=250
            )
        )
        other = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=other_scope, command="sleep 60", yield_time_ms=250
            )
        )
        assert result.status == other.status == "running"
        execution = service.executions[result.session_id]
        other_execution = service.executions[other.session_id]
        observed_at_terminal = []

        async def listener(record):
            if record.event.get("event") == "run_interrupted":
                observed_at_terminal.append(
                    execution.done.is_set()
                    and execution.process.poll() is not None
                    and not other_execution.done.is_set()
                )

        fence = _ClaimedFence()
        actor = SessionActor(
            "chat",
            owner_user_id="owner",
            coordinator=object(),  # type: ignore[arg-type]
            event_store=_FakeStore(),  # type: ignore[arg-type]
            intent_checkpoint_store=fence,  # type: ignore[arg-type]
            attachment_workspace=service,
            event_listener=listener,
        )
        run_id = "yielded-analysis-run"
        await _admit_control_turn(actor, run_id=run_id, query="Analyze my CSV")
        actor._active_run_id = run_id
        actor._active_intent_lease_id = "lease"
        started = asyncio.Event()

        async def active_turn():
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await actor._emit_aborted(run_id, reason="interrupted")

        task = asyncio.create_task(active_turn())
        actor._active_turn = task
        await started.wait()
        cleanup_started = asyncio.Event()
        allow_cleanup = asyncio.Event()
        cancel_session = service.cancel_session

        async def pause_cleanup(*, owner_id, session_id):
            cleanup_started.set()
            await allow_cleanup.wait()
            await cancel_session(owner_id=owner_id, session_id=session_id)

        service.cancel_session = pause_cleanup
        subscriber = actor.attach(actor="owner")
        subscriber.register_interrupt(run_id, "stop")
        await actor._request_interrupt(run_id)
        await asyncio.wait_for(cleanup_started.wait(), 1)
        await actor._request_interrupt(run_id)
        assert task.cancelling() == 1
        assert subscriber.responses.empty()
        assert not observed_at_terminal
        allow_cleanup.set()
        await asyncio.wait_for(task, 3)
        assert await asyncio.wait_for(subscriber.responses.get(), 1) == {
            "id": "stop",
            "result": {},
        }
        assert observed_at_terminal == [True]
        assert scope.workspace_id not in service.active_workspaces
        next_result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command='cat "$VESTRY_WORKSPACE_DIR/kept"',
                yield_time_ms=1000,
            )
        )
        next_execution = service.executions[next_result.session_id]
        await asyncio.wait_for(next_execution.done.wait(), 3)
        assert next_execution.result.status == "succeeded"
        assert next_execution.result.stdout.text == "preserved"
        assert not other_execution.done.is_set()
    finally:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await service.aclose()


@pytest.mark.asyncio
async def test_old_interrupted_terminal_does_not_cancel_new_active_run_workspace():
    workspace = _AttachmentWorkspace()
    actor = SessionActor(
        "chat",
        owner_user_id="owner",
        coordinator=object(),  # type: ignore[arg-type]
        event_store=_FakeStore(),  # type: ignore[arg-type]
        attachment_workspace=workspace,
    )
    await _admit_control_turn(actor, run_id="old-run", query="Old analysis")
    actor._active_run_id = "new-run"
    await actor._emit_aborted("old-run", reason="interrupted")
    assert workspace.cancelled == []


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_once", [False, True])
async def test_protocol_delta_batch_preserves_replay_and_completion(
    monkeypatch, fail_once
):
    from vestry.runtime.contracts import (
        ReasoningWindowCompletedEvent,
        ReasoningWindowStartedEvent,
    )

    actor = SessionActor(
        "batch-protocol",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=_FakeStore(),
    )
    run_id = "batch-protocol-run"
    await _admit_control_turn(actor, run_id=run_id, query="batch")
    subscriber = actor.attach(actor="dev-token")
    original = actor._turn_control.append_protocol_records
    sizes = []
    failed = False

    async def append(_self, **kwargs):
        nonlocal failed
        sizes.append(len(kwargs["records"]))
        if (
            fail_once
            and not failed
            and kwargs["records"][0].record_kind == "item_completed"
        ):
            failed = True
            raise RuntimeError("temporary write failure")
        return await original(**kwargs)

    monkeypatch.setattr(type(actor._turn_control), "append_protocol_records", append)
    try:
        await actor._enqueue_event(
            ReasoningWindowStartedEvent(
                run_id=run_id, sequence=0, window_id="window", provider_turn=0
            )
        )
        for i in range(100):
            await actor._enqueue_event(
                ReasoningDeltaEvent(
                    run_id=run_id,
                    sequence=i + 1,
                    window_id="window",
                    delta=f"{i},",
                    provider_turn=0,
                    chunk_seq=i,
                )
            )
        completion = ReasoningWindowCompletedEvent(
            run_id=run_id,
            sequence=101,
            window_id="window",
            provider_turn=0,
            status="completed",
            duration_ms=100,
            reasoning_tokens=100,
        )
        if fail_once:
            with pytest.raises(RuntimeError, match="temporary write failure"):
                await actor._enqueue_event(completion)
            await actor._flush(run_id)
        else:
            await actor._enqueue_event(completion)
        assert all(size == 1 for size in sizes)
        records = await actor._turn_control.protocol_records(
            user_id=actor.owner_user_id, thread_id=actor.session_id
        )
        deltas = [r for r in records if r.record_kind == "item_delta"]
        assert deltas == []
        completed = [
            r
            for r in records
            if r.record_kind == "item_completed"
            and r.payload.get("item", {}).get("type") == "reasoning"
        ]
        expected = "".join(f"{i}," for i in range(100))
        assert completed[0].payload["item"]["content"] == [expected]
        before = tuple(records)
        raw = await actor._store.list_events(
            run_id=run_id, session_id=actor.session_id, user_id=actor.owner_user_id
        )
        await actor._chat_protocol.project_batch(
            list(raw), user_id=actor.owner_user_id, thread_id=actor.session_id
        )
        assert (
            await actor._turn_control.protocol_records(
                user_id=actor.owner_user_id, thread_id=actor.session_id
            )
            == before
        )
        wire = []
        while not subscriber.queue.empty():
            wire.append(subscriber.queue.get_nowait())
        wire_deltas = [
            m["params"]["delta"]
            for m in wire
            if m.get("method") == "item/reasoning/textDelta"
        ]
        assert "".join(wire_deltas) == expected
    finally:
        await actor.close()


@pytest.mark.asyncio
async def test_stop_during_checking_publishes_one_interruption() -> None:
    class ClaimedFence(_FakeContinuationIntentStore):
        async def request_cancellation(self, **_kwargs):
            return "claimed"

    class CheckingCoordinator:
        def __init__(self):
            self.waiting = asyncio.Event()

        async def stream(self, **kwargs):
            run_id = kwargs["_run_id"]
            sequence = kwargs["_sequence_start"]
            yield RunStartedEvent(
                run_id=run_id,
                sequence=sequence,
                input=kwargs["query"],
                thread_id=kwargs["session_id"],
            )
            yield AssistantMessageStartedEvent(
                run_id=run_id,
                sequence=sequence + 1,
                item_id="private-final",
                phase="final_answer",
                output_index=0,
            )
            yield WorkActivityEvent(
                run_id=run_id,
                sequence=sequence + 2,
                item_id="checking",
                activity_key="checking_evidence",
                status="started",
            )
            self.waiting.set()
            await asyncio.Event().wait()

    store = _FakeStore()
    coordinator = CheckingCoordinator()
    actor = SessionActor(
        "checking-session",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=ClaimedFence(),
    )
    run_id = "checking-cancel-run"
    task = asyncio.create_task(
        _run_admitted_turn(
            actor,
            TurnStartOp(
                kind="turn/start",
                query="Check answer",
                actor="dev-token",
                user_id="dev-token",
                provider="glm",
                provider_model="glm-5.2",
                run_id=run_id,
            ),
        )
    )
    actor._active_turn = task
    try:
        await asyncio.wait_for(coordinator.waiting.wait(), 2)
        actor._active_intent_lease_id = "lease"
        await actor._request_interrupt(run_id)
        await asyncio.gather(task, return_exceptions=True)
        events = [event for _, _, batch in store.batches for event in batch]
        checking = [event for event in events if isinstance(event, WorkActivityEvent)]
        assert [event.status for event in checking] == ["started"]
        assert store.batches[-1][2] == (events[-1],)
        assert isinstance(events[-1], RunInterruptedEvent)
        assert checking[-1].sequence + 1 == events[-1].sequence
        assert not any(
            isinstance(
                event,
                (
                    AnswerDocumentEvent,
                    AssistantMessageDeltaEvent,
                    AssistantMessageEvent,
                ),
            )
            for event in events
        )
        count = len(store.batches)
        await actor._emit_aborted(run_id, reason="interrupted")
        assert len(store.batches) == count
    finally:
        await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [False, True])
async def test_synthetic_terminal_preserves_observed_activity_outcomes(
    failure: bool,
) -> None:
    store = _FakeStore()
    actor = SessionActor(
        "work-session",
        owner_user_id="dev-token",
        coordinator=object(),
        event_store=store,
    )
    run_id = "work-run"
    await _admit_control_turn(actor, run_id=run_id, query="Check")
    events = [
        WorkActivityEvent(
            run_id=run_id,
            sequence=0,
            item_id="context",
            activity_key="reviewing_context",
            status="started",
        ),
        WorkActivityEvent(
            run_id=run_id,
            sequence=1,
            item_id="done",
            activity_key="preparing",
            status="completed",
        ),
        WorkActivityEvent(
            run_id=run_id,
            sequence=2,
            item_id="failed",
            activity_key="starting_analysis",
            status="failed",
        ),
    ]
    await store.append_batch(
        run_id=run_id, session_id=actor.session_id, user_id="dev-token", events=events
    )
    try:
        if failure:
            await actor._emit_failed(run_id, message="executor failed")
        else:
            await actor._emit_aborted(run_id, reason="server_restart")
        (terminal,) = store.batches[-1][2]
        assert terminal.sequence == 3
        assert terminal.event == ("run_failed" if failure else "run_interrupted")
    finally:
        await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_mode", ["cancel", "latch", "complete"])
async def test_final_document_waits_for_its_terminal_seal(stop_mode):
    class ClaimedFence(_FakeContinuationIntentStore):
        async def request_cancellation(self, **_kwargs):
            return "claimed"

    class FinalCoordinator(_FakeCoordinator):
        def __init__(self):
            super().__init__()
            self.final_consumed = asyncio.Event()
            self.release = asyncio.Event()

        async def stream(self, **kwargs):
            async for event in super().stream(**kwargs):
                yield event
                if isinstance(event, AnswerDocumentEvent):
                    self.final_consumed.set()
                    await self.release.wait()

    store = _FakeStore()
    coordinator = FinalCoordinator()
    actor = SessionActor(
        "seal-session",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=ClaimedFence(),
    )
    run_id = "seal-run"
    task = asyncio.create_task(
        _run_admitted_turn(
            actor,
            TurnStartOp(
                kind="turn/start",
                query="Check answer",
                actor="dev-token",
                user_id="dev-token",
                provider="glm",
                provider_model="glm-5.2",
                run_id=run_id,
            ),
        )
    )
    actor._active_turn = task
    try:
        await asyncio.wait_for(coordinator.final_consumed.wait(), 2)
        assert not any(
            isinstance(event, AnswerDocumentEvent)
            for _, _, batch in store.batches
            for event in batch
        )
        assert store.response_items == []
        actor._active_intent_lease_id = "lease"
        if stop_mode == "cancel":
            await actor._request_interrupt(run_id)
        elif stop_mode == "latch":
            await actor._turn_control.request_interrupt(
                user_id="dev-token", thread_id=actor.session_id, turn_id=run_id
            )
        coordinator.release.set()
        await asyncio.gather(task, return_exceptions=True)
        events = [event for _, _, batch in store.batches for event in batch]
        if stop_mode == "complete":
            assert [event.event for event in store.batches[-1][2]] == [
                "answer_document",
                "run_completed",
            ]
            assert store.response_items[-1]["phase"] == "final_answer"
            assert store.response_items[-1]["content"] == "六月预算先稳现金流。"
        else:
            assert isinstance(events[-1], RunInterruptedEvent)
            assert not any(isinstance(event, AnswerDocumentEvent) for event in events)
            assert not any(
                item.get("phase") == "final_answer" for item in store.response_items
            )
    finally:
        coordinator.release.set()
        await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", [False, True])
async def test_permission_final_is_deferred_until_atomic_seal(stop):
    class FinalCoordinator(_FakeContinuationCoordinator):
        def __init__(self):
            super().__init__()
            self.final_consumed = asyncio.Event()
            self.release = asyncio.Event()

        async def resolve_tool_permission_stream(self, **kwargs):
            async for event in super().resolve_tool_permission_stream(**kwargs):
                yield event
                if isinstance(event, AnswerDocumentEvent):
                    self.final_consumed.set()
                    await self.release.wait()

    store = _FakeStore()
    coordinator = FinalCoordinator()
    actor = SessionActor(
        "seal-permission-session",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=_FakeContinuationIntentStore(),
    )
    await _admit_control_turn(actor, run_id=coordinator.run_id, query="Remember")
    task = asyncio.create_task(
        actor._run_tool_permission_continuation(
            ToolPermissionOp(
                kind="tool_permission",
                call_id="call-continue",
                approved=True,
                actor="dev-token",
                user_id="dev-token",
            )
        )
    )
    actor._active_turn = task
    try:
        await asyncio.wait_for(coordinator.final_consumed.wait(), 2)
        assert not any(
            isinstance(event, AnswerDocumentEvent)
            for _, _, batch in store.batches
            for event in batch
        )
        if stop:
            await actor._turn_control.request_interrupt(
                user_id="dev-token",
                thread_id=actor.session_id,
                turn_id=coordinator.run_id,
            )
        coordinator.release.set()
        await asyncio.gather(task, return_exceptions=True)
        events = [event for _, _, batch in store.batches for event in batch]
        if stop:
            assert isinstance(events[-1], RunInterruptedEvent)
            assert not any(isinstance(event, AnswerDocumentEvent) for event in events)
        else:
            assert [event.event for event in store.batches[-1][2]] == [
                "answer_document",
                "run_completed",
            ]
            assert store.response_items[-1]["phase"] == "final_answer"
    finally:
        coordinator.release.set()
        await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("late_status", ["claimed", None])
async def test_stop_finishing_intent_latch_does_not_cancel_terminal_cleanup(
    late_status,
):
    class DelayedFence(_FakeContinuationIntentStore):
        def __init__(self):
            super().__init__()
            self.cancellation_entered = asyncio.Event()
            self.release_cancellation = asyncio.Event()
            self.abandon_entered = asyncio.Event()
            self.release_abandon = asyncio.Event()

        async def request_cancellation(self, **_kwargs):
            self.cancellation_entered.set()
            await self.release_cancellation.wait()
            return late_status

        async def abandon(self, **kwargs):
            self.abandon_entered.set()
            await self.release_abandon.wait()
            return await super().abandon(**kwargs)

    class FinalCoordinator(_FakeCoordinator):
        def __init__(self):
            super().__init__()
            self.final_consumed = asyncio.Event()
            self.release = asyncio.Event()

        async def stream(self, **kwargs):
            async for event in super().stream(**kwargs):
                yield event
                if isinstance(event, AnswerDocumentEvent):
                    self.final_consumed.set()
                    await self.release.wait()

    store = _FakeStore()
    coordinator = FinalCoordinator()
    fence = DelayedFence()
    actor = SessionActor(
        "seal-cleanup-session",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=fence,
    )
    run_id = "seal-cleanup-run"
    task = asyncio.create_task(
        _run_admitted_turn(
            actor,
            TurnStartOp(
                kind="turn/start",
                query="Check answer",
                actor="dev-token",
                user_id="dev-token",
                provider="glm",
                provider_model="glm-5.2",
                run_id=run_id,
            ),
        )
    )
    actor._active_turn = task
    try:
        await asyncio.wait_for(coordinator.final_consumed.wait(), 2)
        actor._active_intent_lease_id = "lease"
        interrupt = asyncio.create_task(actor._request_interrupt(run_id))
        await asyncio.wait_for(fence.cancellation_entered.wait(), 2)
        coordinator.release.set()
        await asyncio.wait_for(fence.abandon_entered.wait(), 2)
        fence.release_cancellation.set()
        await asyncio.wait_for(interrupt, 2)
        assert task.cancelling() == 0
        assert not task.done()
        fence.release_abandon.set()
        await asyncio.gather(task, return_exceptions=True)
        events = [event for _, _, batch in store.batches for event in batch]
        assert isinstance(events[-1], RunInterruptedEvent)
        assert not any(isinstance(event, AnswerDocumentEvent) for event in events)
    finally:
        coordinator.release.set()
        fence.release_cancellation.set()
        fence.release_abandon.set()
        await actor.close()


@pytest.mark.asyncio
async def test_heartbeat_terminal_read_does_not_cancel_seal_rejection_cleanup(
    monkeypatch,
):
    class PausedAbandonFence(_FakeContinuationIntentStore):
        def __init__(self):
            super().__init__()
            self.abandon_entered = asyncio.Event()
            self.release_abandon = asyncio.Event()

        async def abandon(self, **kwargs):
            self.abandon_entered.set()
            await self.release_abandon.wait()
            return await super().abandon(**kwargs)

    class FinalCoordinator(_FakeCoordinator):
        def __init__(self):
            super().__init__()
            self.final_consumed = asyncio.Event()
            self.release = asyncio.Event()

        async def stream(self, **kwargs):
            async for event in super().stream(**kwargs):
                yield event
                if isinstance(event, AnswerDocumentEvent):
                    self.final_consumed.set()
                    await self.release.wait()

    store = _FakeStore()
    fence = PausedAbandonFence()
    coordinator = FinalCoordinator()
    actor = SessionActor(
        "seal-heartbeat-session",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=fence,
    )
    run_id = "seal-heartbeat-run"
    terminal_read_entered = asyncio.Event()
    release_terminal_read = asyncio.Event()

    async def delayed_terminal_read(_run_id):
        terminal_read_entered.set()
        await release_terminal_read.wait()
        return False

    monkeypatch.setattr(actor, "_has_terminal_event", delayed_terminal_read)
    task = asyncio.create_task(
        _run_admitted_turn(
            actor,
            TurnStartOp(
                kind="turn/start",
                query="Check answer",
                actor="dev-token",
                user_id="dev-token",
                provider="glm",
                provider_model="glm-5.2",
                run_id=run_id,
            ),
        )
    )
    actor._active_turn = task
    try:
        await asyncio.wait_for(coordinator.final_consumed.wait(), 2)
        actor._start_intent_lease_heartbeat(run_id=run_id, lease_id="lease")
        heartbeat = actor._intent_lease_heartbeat_task
        await asyncio.wait_for(terminal_read_entered.wait(), 2)
        await actor._turn_control.request_interrupt(
            user_id="dev-token", thread_id=actor.session_id, turn_id=run_id
        )
        coordinator.release.set()
        await asyncio.wait_for(fence.abandon_entered.wait(), 2)
        release_terminal_read.set()
        await asyncio.wait_for(heartbeat, 2)
        assert task.cancelling() == 0
        assert not task.done()
        fence.release_abandon.set()
        await asyncio.gather(task, return_exceptions=True)
        events = [event for _, _, batch in store.batches for event in batch]
        assert isinstance(events[-1], RunInterruptedEvent)
        assert not any(isinstance(event, AnswerDocumentEvent) for event in events)
    finally:
        coordinator.release.set()
        release_terminal_read.set()
        fence.release_abandon.set()
        await actor.close()


@pytest.mark.asyncio
async def test_late_steer_at_atomic_finish_keeps_turn_active(monkeypatch):
    from vestry.runtime.chat_turn_control import ChatTurnStatus

    class LateSteer(_FakeCoordinator):
        actor = None

        async def stream(self, **kwargs):
            async for event in super().stream(**kwargs):
                if isinstance(event, RunCompletedEvent):
                    assert await kwargs["_pending_input_source"]() == ()
                    await self.actor._turn_control.steer(
                        user_id="dev-token",
                        thread_id=self.actor.session_id,
                        expected_turn_id=event.run_id,
                        client_user_message_id="late",
                        input_items=({"type": "text", "text": "late amendment"},),
                    )
                yield event

    store = _FakeStore()
    coordinator = LateSteer()
    actor = SessionActor(
        "late-steer",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
    )
    coordinator.actor = actor
    recoveries = []
    monkeypatch.setattr(actor, "_schedule_continuation_recovery", recoveries.append)
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )
    run_id = str(uuid4())
    try:
        await _run_admitted_turn(
            actor,
            TurnStartOp(
                kind="turn/start",
                query="audit",
                actor="dev-token",
                user_id="dev-token",
                provider="glm",
                provider_model="glm-5.2",
                run_id=run_id,
            ),
        )
        turn = await actor._turn_control.get_turn(
            user_id="dev-token", thread_id=actor.session_id, turn_id=run_id
        )
        assert turn.status == ChatTurnStatus.IN_PROGRESS
        assert recoveries == [0]
        assert not any(
            event.event in {"run_failed", "run_completed"}
            for _, _, batch in store.batches
            for event in batch
        )
        drain = await actor._turn_control.drain_pending_inputs(
            user_id="dev-token", thread_id=actor.session_id, turn_id=run_id
        )
        assert [item.client_user_message_id for item in drain.inputs] == ["late"]
    finally:
        await actor.close()
