from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.runtime.contracts import (
    RunCompletedEvent,
    RunStartedEvent,
    WorkActivityEvent,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    AgentOutcome,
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


async def _tool_pool(request, _provider):
    return TurnContextSnapshot.from_turn_request(request).tool_pool_request()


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


def _loop(run_id: str) -> tuple[VestryLoop, _Agent]:
    agent = _Agent(run_id)
    loop = VestryLoop(
        services=VestryLoopServices(
            tool_pool=_tool_pool,
            agent=agent,
            verification=_Verifier(agent),
        ),
        provider_registry=_ProviderRegistry(),  # type: ignore[arg-type]
    )
    return loop, agent


@pytest.mark.asyncio
async def test_online_session_failure_keeps_its_code_without_loop_error_log(
    monkeypatch,
):
    from unittest.mock import Mock

    from vestry.runtime.loop import engine
    from vestry.runtime.online_session import OnlineSessionRequired

    async def unavailable(_context):
        raise OnlineSessionRequired()

    logger = Mock()
    monkeypatch.setattr(engine, "logger", logger)
    loop = VestryLoop(
        services=VestryLoopServices(
            tool_pool=_tool_pool,
            agent=unavailable,
            verification=_Verifier(_Agent("unavailable")),
        ),
        provider_registry=_ProviderRegistry(),
    )
    result = await loop.invoke(
        TurnRequest(
            run_id="unavailable",
            session_id="session-1",
            query="suggest",
            provider=ProviderName.GLM,
        )
    )
    assert result.error.code == "ONLINE_SESSION_REQUIRED"
    assert result.error.retryable is False
    logger.exception.assert_not_called()


@pytest.mark.asyncio
async def test_lease_loss_reaches_actor_without_failed_terminal():
    from vestry.runtime.contracts import RunFailedEvent
    from vestry.runtime.durable_intent import DurableIntentLeaseLost

    async def lost(_context):
        raise DurableIntentLeaseLost("test ownership transfer")

    loop = VestryLoop(
        services=VestryLoopServices(
            tool_pool=_tool_pool, agent=lost, verification=_Verifier(_Agent("lost"))
        ),
        provider_registry=_ProviderRegistry(),
    )
    run = loop.start(
        TurnRequest(
            run_id="lost",
            query="看看支出",
            provider=ProviderName.GLM,
            session_id="session-1",
        )
    )
    events = [event async for event in run.events()]
    with pytest.raises(DurableIntentLeaseLost):
        await run.result()
    assert not any(
        isinstance(event, (RunFailedEvent, RunCompletedEvent)) for event in events
    )


@pytest.mark.asyncio
async def test_direct_route_has_one_event_owner() -> None:
    loop, agent = _loop("run-direct")

    outcome = await loop.invoke(
        TurnRequest(
            run_id="run-direct",
            query="你好!",
            provider=ProviderName.GLM,
            session_id="session-1",
        )
    )

    assert agent.routes == [TurnRoute.DIRECT]
    assert [event.sequence for event in outcome.events] == list(
        range(len(outcome.events))
    )
    assert sum(isinstance(event, RunStartedEvent) for event in outcome.events) == 1
    assert sum(isinstance(event, RunCompletedEvent) for event in outcome.events) == 1
    activity = next(
        event
        for event in outcome.events
        if isinstance(event, WorkActivityEvent)
        and event.activity_key == "matching_capabilities"
        and event.status != "started"
    )
    assert activity.status == "completed"


@pytest.mark.asyncio
async def test_agentic_route_honors_external_sequence_owner() -> None:
    loop, agent = _loop("run-agentic")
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

    assert agent.routes == [TurnRoute.AGENTIC]
    assert [event.sequence for event in outcome.events] == list(
        range(9, 9 + len(outcome.events))
    )
    assert sum(isinstance(event, RunStartedEvent) for event in outcome.events) == 1
    assert sum(isinstance(event, RunCompletedEvent) for event in outcome.events) == 1
    activity = next(
        event
        for event in outcome.events
        if isinstance(event, WorkActivityEvent)
        and event.activity_key == "matching_capabilities"
        and event.status != "started"
    )
    assert activity.status == "completed"
    assert activity.metadata["route"] == "agentic"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "agent", "review", "verification", "cancel"])
async def test_evidence_checking_tracks_publication(failure):
    import asyncio

    from vestry.runtime.loop.models import TurnStatus

    run_id = "checking-lifecycle"
    base = _Agent(run_id)
    release_check = asyncio.Event()

    async def agent(context):
        from unittest.mock import AsyncMock

        from vestry.runtime.loop.source_evidence import TurnEvidenceReview

        if failure == "agent":
            raise RuntimeError("Agent failed")

        async def load_skill():
            await release_check.wait()
            if failure == "review":
                raise RuntimeError("Review failed")
            return "Cite each field."

        review = TurnEvidenceReview(
            run=AttributionRun.open(run_id=run_id, session_id="session-1"),
            user_id=None,
            ledger_id=None,
            snapshot_sink=AsyncMock(),
            reload_citation_skill=load_skill,
            start_checking=context.start_evidence_checking,
        )
        decision = await review.review("Expense 【cite:v1】", {}, allow_revision=True)
        assert decision.action == "revise"
        return await base(context)

    async def verify(context, outcome):
        checking = [
            e
            for e in context.emitter.events
            if e.event == "work_activity" and e.activity_key == "checking_evidence"
        ]
        await release_check.wait()
        assert [e.status for e in checking] == ["started"]
        assert not any(e.event == "answer_document" for e in context.emitter.events)
        if failure == "verification":
            raise RuntimeError("Verification failed")
        if failure == "cancel":
            raise asyncio.CancelledError
        return await _Verifier(base)(context, outcome)

    loop = VestryLoop(
        services=VestryLoopServices(
            tool_pool=_tool_pool, agent=agent, verification=verify
        ),
        provider_registry=_ProviderRegistry(),
    )
    handle = loop.start(
        TurnRequest(
            run_id=run_id,
            query="你好",
            provider=ProviderName.GLM,
            session_id="session-1",
        )
    )
    if failure != "agent":

        async def wait_for_start():
            async for event in handle.events():
                if (
                    isinstance(event, WorkActivityEvent)
                    and event.activity_key == "checking_evidence"
                ):
                    return event
            pytest.fail("Run ended before emitting the start of evidence review")

        try:
            started = await asyncio.wait_for(wait_for_start(), timeout=5)
            assert started.status == "started"
        finally:
            release_check.set()
    outcome = await handle.result()
    checking = [
        e
        for e in outcome.events
        if e.event == "work_activity" and e.activity_key == "checking_evidence"
    ]
    if failure == "agent":
        assert checking == []
    else:
        assert [e.status for e in checking] == [
            "started",
            "failed" if failure else "completed",
        ]
        assert checking[0].item_id == checking[1].item_id
        assert checking[1].duration_ms >= 0
        assert checking[1].sequence < outcome.events[-1].sequence
    if failure:
        assert outcome.status is TurnStatus.FAILED
        assert not any(e.event == "answer_document" for e in outcome.events)
    else:
        final = next(e for e in outcome.events if e.event == "answer_document")
        assert checking[1].sequence < final.sequence


@pytest.mark.asyncio
async def test_unlimited_policy_is_shared_by_admission_and_agent():
    agent = _Agent("run-unlimited")
    resolved = []

    async def policy(request, provider):
        value = replace(await _tool_pool(request, provider), unlimited=True)
        resolved.append(value)
        return value

    async def run_agent(context):
        assert context.tool_pool_request is resolved[0]
        return await agent(context)

    loop = VestryLoop(
        services=VestryLoopServices(
            tool_pool=policy, agent=run_agent, verification=_Verifier(agent)
        ),
        provider_registry=_ProviderRegistry(),
    )
    run = loop.start(
        TurnRequest(
            run_id="run-unlimited",
            query="全面分析我的财物状况",
            provider=ProviderName.GLM,
            session_id="session-1",
        )
    )
    outcome = await run.result()
    assert outcome.output is not None
    assert len(resolved) == 1
    assert agent.routes == [TurnRoute.AGENTIC]
    activity = next(
        e
        for e in outcome.events
        if isinstance(e, WorkActivityEvent)
        and e.activity_key == "matching_capabilities"
        and e.status == "completed"
    )
    assert activity.metadata["route"] == "agentic"
