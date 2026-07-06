from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.contracts import (
    AnswerPayload,
    RunCompletedEvent,
    RunOutput,
    RunStartedEvent,
)
from vestry.runtime.session_actor import SessionActor, ToolPermissionOp, UserTurnOp


class _FakeStore:
    def __init__(self) -> None:
        self.batches: list[tuple[str, str, tuple[Any, ...]]] = []
        self.response_items: list[dict[str, Any]] = []
        self._global_seq = 0

    async def append_batch(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None = None,
        events: list[Any],
    ) -> list[ChatRunEventRecord]:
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
        self.response_items.extend(
            item.model_dump(mode="json", exclude_none=True) for item in items
        )
        return []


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
        yield RunCompletedEvent(
            run_id=run_id,
            sequence=1,
            output=RunOutput(
                answer=AnswerPayload(format="markdown", text="六月预算先稳现金流。"),
                duration_ms=10,
            ),
        )

    async def stream_regenerate(self, **kwargs: Any):
        async for event in self.stream(query="/regenerate", **kwargs):
            yield event


class _FakeContinuationChatService:
    def __init__(self) -> None:
        self.resolve_calls: list[dict[str, Any]] = []
        self.continuation_calls: list[dict[str, Any]] = []

    async def resolve_tool_permission(self, **kwargs: Any) -> dict[str, str]:
        self.resolve_calls.append(kwargs)
        return {
            "status": "continuation_required",
            "session_id": str(kwargs["session_id"]),
            "call_id": str(kwargs["call_id"]),
        }

    async def stream_tool_permission_continuation(self, **kwargs: Any):
        self.continuation_calls.append(kwargs)
        run_id = "run-permission-1"
        yield RunStartedEvent(
            run_id=run_id,
            sequence=0,
            input="Approved tool permission for remember.",
            thread_id=str(kwargs["session_id"]),
        )
        yield RunCompletedEvent(
            run_id=run_id,
            sequence=1,
            output=RunOutput(
                answer=AnswerPayload(format="markdown", text="已保存记忆。"),
                duration_ms=10,
            ),
        )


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
        },
    ]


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
        event
        for _run_id, _session_id, batch in store.batches
        for event in batch
    ]
    assert [event.event for event in persisted_events] == [
        "run_started",
        "run_completed",
    ]
