from __future__ import annotations

from typing import Any

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.runtime.contracts import (
    RetrievalEvent,
    RunCompletedEvent,
    RunStartedEvent,
)
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    AgentOutcome,
    RetrievalOutcome,
    TurnExecutionContext,
    TurnRequest,
    TurnRoute,
    VerificationOutcome,
    VerificationRecord,
    VestryLoopServices,
)
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)
from vestry.runtime.retrieval.types import (
    RetrievalRequest,
    RetrievalState,
    SelectedContext,
)


class _Client:
    enabled = True

    async def create(self, **_: Any) -> dict[str, Any]:
        raise AssertionError("closed-set routing must not call a classifier")

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


class _ProviderRegistry:
    def __init__(self) -> None:
        self.provider = ResolvedProvider(
            name=ProviderName.GLM,
            model="glm-test",
            client=_Client(),
            capabilities=ProviderCapabilities(
                supports_request_metadata=True,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        )

    def resolve(self, **_: Any) -> ResolvedProvider:
        return self.provider

    async def close(self) -> None:
        return None


def _answer(run_id: str):
    snapshot = AttributionRun.open(
        run_id=run_id,
        session_id="session-1",
    ).freeze()
    return snapshot, AnswerAttributor.compile(
        raw_markdown="你好, 我在。",
        evidence=snapshot,
    )


class _Retrieval:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, context: TurnExecutionContext) -> RetrievalOutcome:
        self.calls += 1
        request = RetrievalRequest(
            query={"text": context.request.query, "session_id": "session-1"},
            enabled_sources={
                "memory": False,
                "knowledge": False,
                "success_cases": False,
                "domain_knowledge": False,
            },
        )
        state = RetrievalState(
            selected_context=SelectedContext(query=context.request.query),
        )
        return RetrievalOutcome(request=request, state=state)


class _Agent:
    def __init__(self, run_id: str) -> None:
        self.snapshot, self.answer = _answer(run_id)
        self.routes: list[TurnRoute] = []

    async def __call__(self, context: TurnExecutionContext) -> AgentOutcome:
        self.routes.append(context.route)
        return AgentOutcome(
            draft_markdown="你好, 我在。",
            draft_visibility="user",
            attribution_snapshot=self.snapshot,
            final_response_identity={
                "response_id": None,
                "item_id": f"{context.request.run_id}:assistant",
                "output_index": 0,
                "provider_turn": 0,
                "phase": "final_answer",
            },
        )


class _Verifier:
    def __init__(self, agent: _Agent) -> None:
        self._agent = agent

    async def __call__(
        self,
        context: TurnExecutionContext,
        agent: AgentOutcome,
    ) -> VerificationOutcome:
        del context, agent
        answer = self._agent.answer
        return VerificationOutcome(
            answer=answer,
            record=VerificationRecord(
                status="passed",
                summary="Passed deterministic validation.",
                graph_hash=answer.attribution.graph_hash,
            ),
        )


def _loop(run_id: str) -> tuple[VestryLoop, _Retrieval, _Agent]:
    retrieval = _Retrieval()
    agent = _Agent(run_id)
    loop = VestryLoop(
        services=VestryLoopServices(
            retrieval=retrieval,
            agent=agent,
            verification=_Verifier(agent),
        ),
        provider_registry=_ProviderRegistry(),  # type: ignore[arg-type]
    )
    return loop, retrieval, agent


@pytest.mark.asyncio
async def test_direct_route_skips_retrieval_with_one_event_owner() -> None:
    loop, retrieval, agent = _loop("run-direct")

    outcome = await loop.invoke(
        TurnRequest(
            run_id="run-direct",
            query="你好!",
            provider=ProviderName.GLM,
            session_id="session-1",
        )
    )

    assert retrieval.calls == 0
    assert agent.routes == [TurnRoute.DIRECT]
    assert [event.sequence for event in outcome.events] == list(
        range(len(outcome.events))
    )
    assert sum(isinstance(event, RunStartedEvent) for event in outcome.events) == 1
    assert sum(isinstance(event, RunCompletedEvent) for event in outcome.events) == 1
    assert not any(isinstance(event, RetrievalEvent) for event in outcome.events)


@pytest.mark.asyncio
async def test_agentic_route_honors_external_sequence_owner() -> None:
    loop, retrieval, agent = _loop("run-agentic")
    request = TurnRequest(
        run_id="run-agentic",
        query="Review my budget",
        provider=ProviderName.GLM,
        session_id="session-1",
        metadata={},
    )
    emitter = RunEventEmitter(run_id=request.run_id, start_sequence=9)
    emitter.emit(
        RunStartedEvent,
        node="turn",
        input=request.query,
        thread_id=request.session_id,
    )

    outcome = await loop.execute(
        request,
        emitter=emitter,
        emit_started=False,
    )

    assert retrieval.calls == 1
    assert agent.routes == [TurnRoute.AGENTIC]
    assert [event.sequence for event in outcome.events] == list(
        range(9, 9 + len(outcome.events))
    )
    assert sum(isinstance(event, RunStartedEvent) for event in outcome.events) == 1
    assert sum(isinstance(event, RunCompletedEvent) for event in outcome.events) == 1
