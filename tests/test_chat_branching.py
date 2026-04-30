from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.infrastructure.rag.memory import MemoryService
from vestry.application.services.session_history import MemorySessionHistoryBackend
from vestry.infrastructure.rag.models import Interaction
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderName,
)
from vestry.runtime import AnswerPayload, EvidencePayload, RunCompletedEvent, RunOutput
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.graph_service import GraphStreamUpdate


def _interaction(
    interaction_id: str,
    *,
    query: str = "Question",
    markdown: str = "Answer",
    parent_interaction_id: str | None = None,
    branch_id: str | None = "branch-main",
    branch_origin_id: str | None = None,
) -> Interaction:
    return Interaction(
        interaction_id=interaction_id,
        session_id="session-1",
        query=query,
        response_summary=markdown,
        markdown=markdown,
        parent_interaction_id=parent_interaction_id,
        branch_id=branch_id,
        branch_origin_id=branch_origin_id,
        interaction_kind="chat_turn",
    )


def _completed_result(request: GraphRunRequest, answer: str = "Branched answer.") -> GraphRunResult:
    completed = RunCompletedEvent(
        run_id=request.run_id,
        sequence=0,
        output=RunOutput(answer=AnswerPayload(text=answer), evidence=EvidencePayload()),
    )
    return GraphRunResult(
        request=request,
        provider=None,
        status=GraphRunStatus.COMPLETED,
        phase_history=(),
        events=(completed,),
        context={},
        output=completed.output,
        error=None,
    )


class _Runtime:
    def __init__(self) -> None:
        self.requests: list[GraphRunRequest] = []

    async def stream(self, request: GraphRunRequest):
        self.requests.append(request)
        result = _completed_result(request)
        yield GraphStreamUpdate(events=result.events, result=result)


class _AsyncContext:
    def __init__(self, value: Any = None) -> None:
        self.value = value

    async def __aenter__(self) -> Any:
        return self.value

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


class _ConversationStoreConn:
    def __init__(self) -> None:
        self.execute_calls: list[tuple[str, tuple[Any, ...]]] = []

    def transaction(self) -> _AsyncContext:
        return _AsyncContext()

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
        return {
            "active_branch_id": "branch-main",
            "active_tip_interaction_id": "turn-current",
        }

    async def fetchval(self, query: str, *args: Any) -> str:
        return "branch-main"

    async def execute(self, query: str, *args: Any) -> None:
        self.execute_calls.append((query, args))


@pytest.mark.asyncio
async def test_session_history_backend_reads_active_branch_chain() -> None:
    turn_1 = _interaction("turn-1", query="Original", parent_interaction_id=None)
    turn_2 = _interaction("turn-2", query="Follow-up", parent_interaction_id="turn-1")

    memory = MagicMock()
    memory.get_active_session_history = AsyncMock(return_value=[turn_2, turn_1])
    memory.retrieve_session_history = AsyncMock(return_value=[])

    backend = MemorySessionHistoryBackend(memory)
    rows = await backend.get_session_history("session-1")

    memory.get_active_session_history.assert_awaited_once_with(
        session_id="session-1",
        limit=50,
    )
    memory.retrieve_session_history.assert_not_called()
    assert [row["id"] for row in rows] == ["turn-1", "turn-2"]
    assert rows[1]["parent_interaction_id"] == "turn-1"
    assert rows[1]["branch_id"] == "branch-main"


@pytest.mark.asyncio
async def test_persist_interaction_stores_branch_metadata() -> None:
    run_id = str(uuid.uuid4())
    stored: list[Interaction] = []
    memory = MagicMock()
    memory.store_interaction = AsyncMock(side_effect=lambda interaction: stored.append(interaction))

    request = GraphRunRequest(
        run_id=run_id,
        query="Edited question",
        provider=ProviderName.XAI,
        thread_id="session-1",
    )
    result = _completed_result(request)
    svc = LangGraphChatService(runtime_service=MagicMock(), memory_service=memory)

    await svc._persist_interaction(
        request,
        result,
        events=result.events,
        parent_interaction_id="parent-turn",
        branch_id="branch-new",
        branch_origin_id="origin-turn",
    )

    assert len(stored) == 1
    assert stored[0].parent_interaction_id == "parent-turn"
    assert stored[0].branch_id == "branch-new"
    assert stored[0].branch_origin_id == "origin-turn"


@pytest.mark.asyncio
async def test_edit_stream_creates_branch_from_target_parent() -> None:
    target = _interaction(
        "turn-2",
        query="Original question",
        parent_interaction_id="turn-1",
        branch_id="branch-main",
    )
    stored: list[Interaction] = []
    memory = MagicMock()
    memory.get_interaction = AsyncMock(return_value=target)
    memory.retrieve_session_history = AsyncMock(return_value=[])
    memory.store_interaction = AsyncMock(side_effect=lambda interaction: stored.append(interaction))
    runtime = _Runtime()

    svc = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    async for _event in svc.stream_edit(
        session_id="session-1",
        interaction_id="turn-2",
        query="Edited question",
        provider="xai",
        provider_model=None,
        actor="dev-token",
    ):
        pass

    memory.get_interaction.assert_awaited_once_with(
        session_id="session-1",
        interaction_id="turn-2",
    )
    assert runtime.requests[0].query == "Edited question"
    assert len(stored) == 1
    assert stored[0].query == "Edited question"
    assert stored[0].parent_interaction_id == "turn-1"
    assert stored[0].branch_origin_id == "turn-2"
    assert stored[0].branch_id
    assert stored[0].branch_id != "branch-main"


@pytest.mark.asyncio
async def test_conversation_store_preserves_null_parent_for_explicit_new_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _ConversationStoreConn()
    svc = MemoryService(use_tiered_memory=False, use_voyage_embeddings=False)
    monkeypatch.setattr(svc, "_connection", lambda: _AsyncContext(conn))

    await svc._store_to_conversations(
        _interaction(
            "turn-root-edit",
            query="Edited root question",
            parent_interaction_id=None,
            branch_id="branch-new",
        )
    )

    insert_args = conn.execute_calls[0][1]
    assert insert_args[2] is None
    assert insert_args[3] == "branch-new"


@pytest.mark.asyncio
async def test_conversation_store_infers_active_tip_for_normal_send(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _ConversationStoreConn()
    svc = MemoryService(use_tiered_memory=False, use_voyage_embeddings=False)
    monkeypatch.setattr(svc, "_connection", lambda: _AsyncContext(conn))

    await svc._store_to_conversations(
        _interaction(
            "turn-next",
            query="Follow-up",
            parent_interaction_id=None,
            branch_id=None,
        )
    )

    insert_args = conn.execute_calls[0][1]
    assert insert_args[2] == "turn-current"
    assert insert_args[3] == "branch-main"


@pytest.mark.asyncio
async def test_regenerate_stream_reuses_query_and_branches_from_target_parent() -> None:
    target = _interaction(
        "turn-2",
        query="Original question",
        parent_interaction_id="turn-1",
        branch_id="branch-main",
    )
    stored: list[Interaction] = []
    memory = MagicMock()
    memory.get_interaction = AsyncMock(return_value=target)
    memory.retrieve_session_history = AsyncMock(return_value=[])
    memory.store_interaction = AsyncMock(side_effect=lambda interaction: stored.append(interaction))
    runtime = _Runtime()

    svc = LangGraphChatService(runtime_service=runtime, memory_service=memory)

    async for _event in svc.stream_regenerate(
        session_id="session-1",
        interaction_id="turn-2",
        provider="xai",
        provider_model=None,
        actor="dev-token",
    ):
        pass

    assert runtime.requests[0].query == "Original question"
    assert len(stored) == 1
    assert stored[0].query == "Original question"
    assert stored[0].parent_interaction_id == "turn-1"
    assert stored[0].branch_origin_id == "turn-2"
    assert stored[0].branch_id
    assert stored[0].branch_id != "branch-main"
