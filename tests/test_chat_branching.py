from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.application.services.session_history import MemorySessionHistoryBackend
from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.attribution.posthoc_verification import POSTHOC_ALGORITHM_VERSION
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import Interaction
from vestry.runtime import RunCompletedEvent, RunOutput
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import TurnOutcome, TurnRequest, TurnStatus
from vestry.runtime.providers.contracts import ProviderName
from vestry.runtime.turn_coordinator import TurnCoordinator


@pytest.fixture(autouse=True)
def _isolate_runtime_identity_lookups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )


def _interaction(
    interaction_id: str,
    *,
    query: str = "Question",
    answer: str = "Answer",
    parent_interaction_id: str | None = None,
    branch_id: str | None = "branch-main",
    branch_origin_id: str | None = None,
) -> Interaction:
    document, attribution = _attributed_answer(
        answer,
        run_id=interaction_id,
        session_id="session-1",
    )
    return Interaction(
        interaction_id=interaction_id,
        session_id="session-1",
        query=query,
        response_summary=answer,
        document=document,
        attribution=attribution,
        parent_interaction_id=parent_interaction_id,
        branch_id=branch_id,
        branch_origin_id=branch_origin_id,
        interaction_kind="chat_turn",
    )


def _attributed_answer(
    text: str,
    *,
    run_id: str,
    session_id: str,
) -> tuple[AnswerDocument, AttributionGraphSnapshot]:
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
    return document, attribution


def _run_output(
    text: str,
    *,
    run_id: str,
    session_id: str,
) -> RunOutput:
    document, attribution = _attributed_answer(
        text,
        run_id=run_id,
        session_id=session_id,
    )
    return RunOutput(document=document, attribution=attribution)


def _completed_result(
    request: TurnRequest,
    answer: str = "Branched answer.",
) -> TurnOutcome:
    completed = RunCompletedEvent(
        run_id=request.run_id,
        sequence=0,
        output=_run_output(
            answer,
            run_id=request.run_id,
            session_id=request.session_id or request.run_id,
        ),
    )
    return TurnOutcome(
        request=request,
        provider=None,
        status=TurnStatus.COMPLETED,
        events=(completed,),
        output=completed.output,
    )


class _Loop(VestryLoop):
    def __init__(self) -> None:
        self.requests: list[TurnRequest] = []
        self._shadow_evaluation_runner = None

    async def execute(
        self,
        request: TurnRequest,
        *,
        emitter: RunEventEmitter,
        emit_started: bool,
    ) -> TurnOutcome:
        assert emit_started is False
        self.requests.append(request)
        output = _run_output(
            "Branched answer.",
            run_id=request.run_id,
            session_id=request.session_id or request.run_id,
        )
        emitter.emit(RunCompletedEvent, node="finalize", output=output)
        return TurnOutcome(
            request=request,
            provider=None,
            status=TurnStatus.COMPLETED,
            events=emitter.events,
            output=output,
        )


class _AsyncContext:
    def __init__(self, value: Any = None) -> None:
        self.value = value

    async def __aenter__(self) -> Any:
        return self.value

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


def _rag_row(
    interaction_id: str,
    *,
    query: str,
    parent_interaction_id: str | None,
    branch_id: str,
    created_at: datetime,
) -> dict[str, Any]:
    document, attribution = _attributed_answer(
        f"Answer for {query}",
        run_id=interaction_id,
        session_id="session-1",
    )
    return {
        "id": interaction_id,
        "session_id": "session-1",
        "parent_interaction_id": parent_interaction_id,
        "branch_id": branch_id,
        "branch_origin_id": None,
        "query": query,
        "response_summary": f"Answer for {query}",
        "tools_used": [],
        "output_schema": None,
        "thinking_steps": None,
        "thinking_start_ms": None,
        "reasoning_text": None,
        "interaction_kind": "chat_turn",
        "interaction_metadata": None,
        "approvals": None,
        "tool_permissions": None,
        "document": document.model_dump(mode="json"),
        "attribution": attribution.model_dump(mode="json"),
        "success": True,
        "feedback_vote": None,
        "created_at": created_at,
    }


class _ConversationStoreConn:
    def __init__(self) -> None:
        self.execute_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.fetchval_calls: list[tuple[str, tuple[Any, ...]]] = []

    def transaction(self) -> _AsyncContext:
        return _AsyncContext()

    async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
        del query, args
        return {
            "active_branch_id": "branch-main",
            "active_tip_interaction_id": "turn-current",
        }

    async def fetchval(self, query: str, *args: Any) -> str:
        self.fetchval_calls.append((query, args))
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
        user_id=None,
    )
    memory.retrieve_session_history.assert_not_called()
    assert [row["id"] for row in rows] == ["turn-1", "turn-2"]
    assert rows[1]["parent_interaction_id"] == "turn-1"
    assert rows[1]["branch_id"] == "branch-main"


@pytest.mark.asyncio
async def test_session_history_backend_batch_hydrates_posthoc_verifications() -> None:
    turn = _interaction("turn-1")
    verification = MagicMock()
    verification.model_dump.return_value = {
        "result": {"verification_id": "verification-1"},
        "verified_at": "2026-07-22T00:00:00+00:00",
    }
    memory = MagicMock()
    memory.get_active_session_history = AsyncMock(return_value=[turn])
    memory.retrieve_session_history = AsyncMock(return_value=[])
    memory.get_posthoc_verifications = AsyncMock(return_value={"turn-1": verification})

    rows = await MemorySessionHistoryBackend(memory).get_session_history(
        "session-1", user_id="user-1"
    )

    memory.get_posthoc_verifications.assert_awaited_once_with(
        session_id="session-1",
        interaction_ids=["turn-1"],
        user_id="user-1",
        algorithm_version=POSTHOC_ALGORITHM_VERSION,
    )
    assert rows[0]["posthoc_verification"] == verification.model_dump.return_value


@pytest.mark.asyncio
async def test_active_history_recovers_branch_rows_when_chain_is_self_cyclic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base_time = datetime(2026, 5, 30, tzinfo=UTC)
    branch_id = "branch-main"
    all_rows = [
        _rag_row(
            "turn-1",
            query="使用longbridge-behavioral-finance 这个skill 分析我的财务状况",
            parent_interaction_id=None,
            branch_id=branch_id,
            created_at=base_time,
        ),
        _rag_row(
            "turn-2",
            query="那我最近有点财务焦虑怎么办",
            parent_interaction_id="turn-1",
            branch_id=branch_id,
            created_at=base_time + timedelta(minutes=1),
        ),
        _rag_row(
            "turn-3",
            query="很好 现在再结合我的真实历史开支 给我一份合理的六月预算",
            parent_interaction_id="turn-3",
            branch_id=branch_id,
            created_at=base_time + timedelta(minutes=2),
        ),
        _rag_row(
            "turn-4",
            query="我这轮session和你讨论了什么?",
            parent_interaction_id="turn-3",
            branch_id=branch_id,
            created_at=base_time + timedelta(minutes=3),
        ),
    ]

    class Connection:
        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
            del query, args
            return {
                "active_branch_id": branch_id,
                "active_tip_interaction_id": "turn-4",
            }

        async def fetch(self, query: str, *_args: Any) -> list[dict[str, Any]]:
            if "WITH RECURSIVE active_chain" in query:
                return [all_rows[3], all_rows[2]]
            return list(reversed(all_rows))

    memory = MemoryService(use_tiered_memory=False, use_voyage_embeddings=False)
    monkeypatch.setattr(memory, "_connection", lambda: _AsyncContext(Connection()))

    rows = await memory.get_active_session_history(
        "session-1",
        limit=50,
        user_id="user-1",
    )

    assert [row.interaction_id for row in rows] == [
        "turn-4",
        "turn-3",
        "turn-2",
        "turn-1",
    ]


@pytest.mark.asyncio
async def test_persist_interaction_stores_branch_metadata() -> None:
    run_id = str(uuid.uuid4())
    stored: list[Interaction] = []
    memory = MagicMock()
    memory.store_interaction = AsyncMock(
        side_effect=lambda interaction: stored.append(interaction)
    )

    request = TurnRequest(
        run_id=run_id,
        query="Edited question",
        provider=ProviderName.XAI,
        session_id="session-1",
    )
    result = _completed_result(request)
    svc = TurnCoordinator(loop=MagicMock(), memory_service=memory)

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
    memory.store_interaction = AsyncMock(
        side_effect=lambda interaction: stored.append(interaction)
    )
    loop = _Loop()

    svc = TurnCoordinator(loop=loop, memory_service=memory)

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
        user_id="dev-token",
    )
    assert loop.requests[0].query == "Edited question"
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
async def test_detached_history_repair_does_not_advance_active_tip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _ConversationStoreConn()
    svc = MemoryService(use_tiered_memory=False, use_voyage_embeddings=False)
    monkeypatch.setattr(svc, "_connection", lambda: _AsyncContext(conn))

    await svc._store_to_conversations(
        _interaction(
            "turn-recovered",
            query="Recovered historical answer",
            parent_interaction_id="turn-parent",
            branch_id="branch-main",
        ),
        advance_active_tip=False,
    )

    assert len(conn.execute_calls) == 1
    insert_args = conn.execute_calls[0][1]
    assert insert_args[2] == "turn-parent"
    assert insert_args[3] == "branch-main"


@pytest.mark.asyncio
async def test_completed_interaction_confirmation_repairs_from_events() -> None:
    memory = MagicMock()
    memory.get_interaction = AsyncMock(side_effect=KeyError("turn-missing"))
    memory.recover_completed_interaction_from_events = AsyncMock(
        return_value=_interaction("turn-missing", query="Recovered")
    )
    svc = TurnCoordinator(loop=MagicMock(), memory_service=memory)

    confirmed = await svc.ensure_completed_interaction_persisted(
        session_id="session-1",
        interaction_id="turn-missing",
        user_id="dev-token",
    )

    assert confirmed is True
    memory.recover_completed_interaction_from_events.assert_awaited_once_with(
        session_id="session-1",
        interaction_id="turn-missing",
        user_id="dev-token",
    )


@pytest.mark.asyncio
async def test_conversation_store_does_not_self_parent_on_retry_upsert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RetryConn(_ConversationStoreConn):
        async def fetchrow(self, query: str, *args: Any) -> dict[str, Any]:
            del query, args
            return {
                "active_branch_id": "branch-main",
                "active_tip_interaction_id": "turn-current",
            }

        async def fetchval(self, query: str, *args: Any) -> str | None:
            self.fetchval_calls.append((query, args))
            if "SELECT parent_interaction_id" in query:
                return "turn-parent"
            return "branch-main"

    conn = RetryConn()
    svc = MemoryService(use_tiered_memory=False, use_voyage_embeddings=False)
    monkeypatch.setattr(svc, "_connection", lambda: _AsyncContext(conn))

    await svc._store_to_conversations(
        _interaction(
            "turn-current",
            query="Retry write",
            parent_interaction_id=None,
            branch_id=None,
        )
    )

    insert_args = conn.execute_calls[0][1]
    assert insert_args[2] == "turn-parent"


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
    memory.store_interaction = AsyncMock(
        side_effect=lambda interaction: stored.append(interaction)
    )
    loop = _Loop()
    mention = {
        "type": "account",
        "id": "acc-pluse",
        "label_snapshot": "Pluse HKD",
        "account_type": "liability",
        "currency_code": "HKD",
        "card_network": "unionpay",
        "card_last4": "1785",
    }

    svc = TurnCoordinator(loop=loop, memory_service=memory)

    async for _event in svc.stream_regenerate(
        session_id="session-1",
        interaction_id="turn-2",
        query="Original question",
        provider="xai",
        provider_model=None,
        actor="dev-token",
        mentions=[mention],
    ):
        pass

    assert loop.requests[0].query == "Original question"
    assert thaw_json_value(loop.requests[0].metadata["mentions"]) == [mention]
    assert thaw_json_value(loop.requests[0].metadata["mentioned_account_ids"]) == [
        "acc-pluse"
    ]
    assert len(stored) == 1
    assert stored[0].query == "Original question"
    assert stored[0].parent_interaction_id == "turn-1"
    assert stored[0].branch_origin_id == "turn-2"
    assert stored[0].branch_id
    assert stored[0].branch_id != "branch-main"

    with pytest.raises(ValueError, match="does not match branch target"):
        async for _event in svc.stream_regenerate(
            session_id="session-1",
            interaction_id="turn-2",
            query="tampered question",
            provider="xai",
            provider_model=None,
            actor="dev-token",
        ):
            pass
