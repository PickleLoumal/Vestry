from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest

from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    RunCompletedEvent,
    RunOutput,
    RunStartedEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
)
from vestry.runtime.permission_session import DurableToolContinuationState
from vestry.runtime.session_actor import SessionActor, ToolPermissionOp, UserTurnOp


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

    async def append_completed_rollout(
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


class _FakeChatService:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, **kwargs: Any):
        self.calls.append(kwargs)
        run_id = "run-1"
        query = str(kwargs["query"])
        provider_input = "provider-visible query" if query == "/regenerate" else query
        yield RunStartedEvent(
            run_id=run_id,
            sequence=0,
            input=provider_input,
            thread_id=str(kwargs["session_id"]),
        )
        output = _run_output(
            "六月预算先稳现金流。",
            run_id=run_id,
            session_id=str(kwargs["session_id"]),
        )
        yield AnswerDocumentEvent(
            run_id=run_id,
            sequence=1,
            document=output.document,
            attribution=output.attribution,
        )
        yield RunCompletedEvent(
            run_id=run_id,
            sequence=2,
            output=output,
        )

    async def stream_regenerate(self, **kwargs: Any):
        async for event in self.stream(query="/regenerate", **kwargs):
            yield event


class _FakeContinuationChatService:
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

    async def list_tool_continuation_states(
        self,
        **_kwargs: Any,
    ) -> tuple[DurableToolContinuationState, ...]:
        return self.durable_states

    async def resolve_tool_permission(self, **kwargs: Any) -> dict[str, str]:
        self.resolve_calls.append(kwargs)
        return {
            "status": "continuation_required",
            "session_id": str(kwargs["session_id"]),
            "call_id": str(kwargs["call_id"]),
        }

    async def stream_tool_permission_continuation(self, **kwargs: Any):
        self.continuation_calls.append(kwargs)
        run_id = self.run_id
        self.active_continuations += 1
        self.max_active_continuations = max(
            self.max_active_continuations,
            self.active_continuations,
        )
        try:
            yield RunStartedEvent(
                run_id=run_id,
                sequence=0,
                input="Approved tool permission for remember.",
                thread_id=str(kwargs["session_id"]),
            )
            output = _run_output(
                "已保存记忆。",
                run_id=run_id,
                session_id=str(kwargs["session_id"]),
            )
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=1,
                document=output.document,
                attribution=output.attribution,
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=2,
                output=output,
            )
        finally:
            self.active_continuations -= 1


class _PendingPermissionChatService:
    def __init__(self) -> None:
        self.permission_persisted = asyncio.Event()
        self._wait_forever = asyncio.Event()

    async def stream(self, **kwargs: Any):
        run_id = str(kwargs.get("_run_id") or "run-pending-permission")
        yield RunStartedEvent(
            run_id=run_id,
            sequence=0,
            input=str(kwargs["query"]),
            thread_id=str(kwargs["session_id"]),
        )
        yield ToolPermissionRequestEvent(
            run_id=run_id,
            sequence=1,
            call_id="call-dream-pending",
            tool_name="dream_profile_write",
            arguments={},
            reason="Approval required.",
        )
        self.permission_persisted.set()
        await self._wait_forever.wait()


@pytest.mark.asyncio
async def test_session_actor_persists_response_items_after_successful_turn() -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        chat_service=_FakeChatService(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._run_turn(
        UserTurnOp(
            kind="user_turn",
            query="结合我的真实历史开支 给我六月预算",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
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
async def test_session_actor_does_not_publish_completed_when_rollout_commit_fails() -> (
    None
):
    class _FailingCompletedRolloutStore(_FakeStore):
        async def append_completed_rollout(self, **_kwargs: Any) -> list[Any]:
            raise RuntimeError("rollout commit unavailable")

    store = _FailingCompletedRolloutStore()
    actor = SessionActor(
        "session-failed-commit",
        owner_user_id="dev-token",
        chat_service=_FakeChatService(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    subscriber = actor.attach(actor="dev-token")

    await actor._run_turn(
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
        async def append_completed_rollout(self, **_kwargs: Any) -> list[Any]:
            raise RuntimeError("continuation rollout commit unavailable")

    store = _FailingCompletedRolloutStore()
    actor = SessionActor(
        "session-failed-continuation",
        owner_user_id="dev-token",
        chat_service=_FakeContinuationChatService(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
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
    assert [event.sequence for event in persisted_events] == [0, 1, 2]


@pytest.mark.asyncio
async def test_session_actor_builds_typed_rollout_before_verified_final() -> None:
    store = _FakeStore()
    actor = SessionActor(
        "session-typed",
        owner_user_id="dev-token",
        chat_service=_FakeChatService(),  # type: ignore[arg-type]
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
    chat_service = _FakeChatService()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )
    mention = {
        "type": "account",
        "id": "acc-pluse",
        "label_snapshot": "Pluse HKD",
    }

    await actor._run_turn(
        UserTurnOp(
            kind="user_turn",
            query="/regenerate",
            actor="dev-token",
            user_id="dev-token",
            provider="xai",
            provider_model="grok-test",
            mode="regenerate",
            interaction_id="turn-1",
            mentions=(mention,),
        )
    )

    assert store.response_items[0]["content"] == "provider-visible query"
    assert chat_service.calls[0]["mentions"] == [mention]


@pytest.mark.asyncio
async def test_session_actor_forwards_glm_provider_options_to_chat_service() -> None:
    store = _FakeStore()
    chat_service = _FakeChatService()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._run_turn(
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

    assert chat_service.calls[0]["provider"] == "glm"
    assert chat_service.calls[0]["provider_model"] == "glm-5.2"
    assert chat_service.calls[0]["provider_options"] == {"thinking": True}


@pytest.mark.asyncio
async def test_session_actor_forwards_automation_identity_and_runtime_metadata() -> (
    None
):
    store = _FakeStore()
    chat_service = _FakeChatService()
    actor = SessionActor(
        "automation-session-1",
        owner_user_id="tenant-1",
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._run_turn(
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
                "automation_enabled_tool_names": ["dream_profile_write"],
                "automation_grants": [
                    {"tool_name": "dream_profile_write", "resource_scope": {}}
                ],
            },
        )
    )

    assert chat_service.calls[0]["_run_id"] == "automation-attempt-1"
    assert chat_service.calls[0]["_surface"] == "automation.scheduled"
    assert chat_service.calls[0]["_runtime_metadata"] == {
        "automation_id": "automation-1",
        "automation_run_id": "occurrence-1",
        "automation_enabled_tool_names": ["dream_profile_write"],
        "automation_grants": [
            {"tool_name": "dream_profile_write", "resource_scope": {}}
        ],
    }


@pytest.mark.asyncio
async def test_session_actor_runs_detached_tool_permission_continuation() -> None:
    store = _FakeStore()
    chat_service = _FakeContinuationChatService()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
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

    assert chat_service.resolve_calls[0]["call_id"] == "call_remember_1"
    assert chat_service.continuation_calls == [
        {
            "session_id": "session-1",
            "call_id": "call_remember_1",
            "approved": True,
            "actor": "dev-token",
            "user_id": "dev-token",
            "answers": None,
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
        chat_service=_FakeContinuationChatService(),  # type: ignore[arg-type]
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
                tool_name="dream_profile_write",
                arguments={},
                reason="Approval required.",
            ),
        ],
    )
    actor = SessionActor(
        "automation:automation-1",
        owner_user_id="tenant-1",
        chat_service=_FakeChatService(),  # type: ignore[arg-type]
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
        chat_service=_FakeChatService(),  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()

    persisted_events = [
        event for _run_id, _session_id, batch in store.batches for event in batch
    ]
    assert persisted_events[-1].event == "run_failed"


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
    chat_service = _FakeContinuationChatService(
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
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()
    recovery = actor._active_turn
    assert recovery is not None
    await asyncio.wait_for(recovery, timeout=1)

    assert [call["call_id"] for call in chat_service.continuation_calls] == [call_id]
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
    chat_service = _FakeContinuationChatService(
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
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()

    assert actor._active_turn is None
    assert chat_service.continuation_calls == []
    assert store.batches == []


@pytest.mark.asyncio
async def test_valid_claim_wakes_once_at_lease_expiry_then_recovers() -> None:
    class _LeaseAwareChatService(_FakeContinuationChatService):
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
    chat_service = _LeaseAwareChatService()
    actor = SessionActor(
        "session-1",
        owner_user_id="dev-token",
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()
    assert chat_service.continuation_calls == []
    assert actor._continuation_recovery_task is not None

    for _ in range(20):
        if chat_service.continuation_calls and not actor.has_active_turn:
            break
        await asyncio.sleep(0.01)

    assert chat_service.list_calls == 2
    assert [call["call_id"] for call in chat_service.continuation_calls] == [
        "call-lease-expiry"
    ]


@pytest.mark.asyncio
async def test_reconcile_serializes_multiple_recoverable_continuations() -> None:
    store = _FakeStore()
    chat_service = _FakeContinuationChatService(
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
        chat_service=chat_service,  # type: ignore[arg-type]
        event_store=store,  # type: ignore[arg-type]
    )

    await actor._reconcile_running_turns()
    first = actor._active_turn
    assert first is not None
    await asyncio.wait_for(first, timeout=1)
    for _ in range(10):
        if len(chat_service.continuation_calls) == 2 and not actor.has_active_turn:
            break
        await asyncio.sleep(0)

    assert [call["call_id"] for call in chat_service.continuation_calls] == [
        "call-recovery-1",
        "call-recovery-2",
    ]
    assert chat_service.max_active_continuations == 1


@pytest.mark.asyncio
async def test_shutdown_preserves_an_unresolved_permission_turn() -> None:
    store = _FakeStore()
    chat_service = _PendingPermissionChatService()
    actor = SessionActor(
        "automation:automation-1",
        owner_user_id="tenant-1",
        chat_service=chat_service,  # type: ignore[arg-type]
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
    task = asyncio.create_task(actor._run_turn(op))
    actor._active_turn = task
    await asyncio.wait_for(chat_service.permission_persisted.wait(), timeout=1)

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
