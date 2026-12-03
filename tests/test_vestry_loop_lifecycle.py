from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.runtime.loop.execution import AnswerVerifier

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    ArtifactEvent,
    ArtifactPayload,
    ProvenanceRecord,
    RunCompletedEvent,
    RunFailedEvent,
    RunStartedEvent,
    ToolCallEvent,
    ToolResultEvent,
    VerificationEvent,
    WorkActivityEvent,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    AgentOutcome,
    ToolCallRecord,
    ToolResultRecord,
    TurnExecutionContext,
    TurnRequest,
    TurnRoute,
    TurnStatus,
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

    async def create(self, **_kwargs: Any) -> object:
        raise AssertionError("the admission classifier must be bypassed in this test")

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


class _ProviderRegistry:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.resolve_calls: list[dict[str, object]] = []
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

    def resolve(self, **kwargs: object) -> ResolvedProvider:
        self.resolve_calls.append(kwargs)
        if self.error is not None:
            raise self.error
        model = kwargs.get("provider_model")
        if isinstance(model, str) and model:
            return ResolvedProvider(
                name=self.provider.name,
                model=model,
                client=self.provider.client,
                capabilities=self.provider.capabilities,
            )
        return self.provider

    async def close(self) -> None:
        return None


def _provenance() -> ProvenanceRecord:
    return ProvenanceRecord(
        provenance_id="prov-runway",
        source_kind="ledger",
        title="Runway snapshot",
        snippet="Monthly burn and cash balance from ledger aggregates.",
        locator={
            "uri": "ledger://analytics/runway",
            "path": "metrics.runway.months",
            "record_key": "runway_months",
        },
    )


def _artifact() -> ArtifactPayload:
    return ArtifactPayload(
        schema_version=2,
        artifact_id="artifact-runway",
        kind="table",
        name="runway-detail.json",
        mime="application/json",
        sha256="cb4deaac37b80bd948caf9be6f2f2367bbb5ab450f6c1b3b56957e614e9dc11f",
        byte_length=61,
        content={
            "kind": "inline",
            "data": {
                "columns": ["metric", "value"],
                "rows": [["runway_months", 8.4]],
            },
        },
        source_ids=(),
        evidence_ids=(),
        derivation_ids=(),
    )


class _Agent:
    def __init__(
        self,
        *,
        markdown: str = "Runway looks stable.",
        trace: list[str] | None = None,
        artifacts: tuple[ArtifactPayload, ...] = (),
        tool_results: tuple[ToolResultRecord, ...] = (),
        emit_tool_events: bool = False,
        wait_until: asyncio.Event | None = None,
    ) -> None:
        self.markdown = markdown
        self.trace = trace if trace is not None else []
        self.artifacts = artifacts
        self.tool_results = tool_results
        self.emit_tool_events = emit_tool_events
        self.wait_until = wait_until
        self.entered = asyncio.Event()
        self.contexts: list[TurnExecutionContext] = []

    async def __call__(self, context: TurnExecutionContext) -> AgentOutcome:
        self.trace.append("agent")
        self.contexts.append(context)
        self.entered.set()
        if self.wait_until is not None:
            await self.wait_until.wait()
        if self.emit_tool_events:
            context.emitter.emit(
                ToolCallEvent,
                node="agent",
                call_id="call-runway",
                tool_name="financial_health",
                arguments={"window_months": 3},
            )
            context.emitter.emit(
                ToolResultEvent,
                node="agent",
                call_id="call-runway",
                tool_name="financial_health",
                status="success",
                outcome=ToolOutcome.succeeded_result(
                    tool_name="financial_health", output={"runway_months": 8.4}
                ).audit_record(),
                summary="Computed runway from ledger aggregates.",
                output={"runway_months": 8.4},
                artifacts=self.artifacts,
                duration_ms=12,
            )
        snapshot = AttributionRun.open(
            run_id=context.request.run_id,
            session_id=context.request.session_id or "session-lifecycle",
        ).freeze()
        return AgentOutcome(
            draft_markdown=self.markdown,
            draft_visibility="user",
            attribution_snapshot=snapshot,
            tool_calls=(
                ToolCallRecord(
                    call_id="call-runway",
                    tool_name="financial_health",
                    arguments={"window_months": 3},
                ),
            )
            if self.emit_tool_events
            else (),
            tool_results=self.tool_results,
            artifacts=self.artifacts,
            tool_runtime_state={"frontier": 1},
            rollout_response_items=(
                {"type": "message", "role": "assistant", "content": self.markdown},
            ),
            final_response_identity={
                "response_id": "response-runway",
                "item_id": "message-runway",
                "output_index": 0,
                "provider_turn": 0,
                "phase": "final_answer",
            },
        )


class _Verifier:
    def __init__(self, trace: list[str] | None = None) -> None:
        self.trace = trace if trace is not None else []
        self.contexts: list[TurnExecutionContext] = []

    async def __call__(
        self,
        context: TurnExecutionContext,
        agent: AgentOutcome,
    ) -> VerificationOutcome:
        self.trace.append("verification")
        self.contexts.append(context)
        answer = AnswerAttributor.compile(
            raw_markdown=agent.draft_markdown,
            evidence=agent.attribution_snapshot,
            visibility=agent.draft_visibility,
            proposal_group_ids=agent.proposal_group_ids,
        )
        return VerificationOutcome(
            answer=answer,
            record=VerificationRecord(
                status="passed",
                summary="Validated the attributed answer contract.",
                graph_hash=answer.attribution.graph_hash,
                checked_claim_count=len(answer.attribution.claims),
            ),
        )


def _loop(
    *,
    agent: Callable[[TurnExecutionContext], Awaitable[AgentOutcome]],
    verification: Callable[
        [TurnExecutionContext, AgentOutcome],
        Awaitable[VerificationOutcome],
    ],
    provider_registry: _ProviderRegistry | None = None,
    shadow_evaluation_runner: Any | None = None,
) -> VestryLoop:
    return VestryLoop(
        services=VestryLoopServices(
            tool_pool=_tool_pool,
            agent=agent,
            verification=verification,
        ),
        provider_registry=provider_registry or _ProviderRegistry(),  # type: ignore[arg-type]
        shadow_evaluation_runner=shadow_evaluation_runner,  # type: ignore[arg-type]
    )


def _agentic_request(run_id: str, **overrides: object) -> TurnRequest:
    values: dict[str, object] = {
        "run_id": run_id,
        "query": "How healthy is my runway?",
        "provider": ProviderName.GLM,
        "provider_model": "glm-test",
        "session_id": "session-lifecycle",
        "assistant_id": "assistant-lifecycle",
        "metadata": {"surface": "test", "turn_execution_kind": "chat"},
    }
    values.update(overrides)
    return TurnRequest(**values)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_loop_builds_typed_output_with_verification_before_finalization() -> None:
    trace: list[str] = []
    artifact = _artifact()
    tool_result = ToolResultRecord(
        call_id="call-runway",
        tool_name="financial_health",
        status="success",
        output={"runway_months": 8.4},
        artifacts=(artifact,),
    )
    agent = _Agent(
        trace=trace,
        artifacts=(artifact, artifact),
        tool_results=(tool_result,),
        emit_tool_events=True,
    )
    verifier = _Verifier(trace)
    registry = _ProviderRegistry()
    loop = _loop(
        agent=agent,
        verification=verifier,
        provider_registry=registry,
    )
    request = _agentic_request("run-full-lifecycle")

    outcome = await loop.invoke(request)

    assert outcome.status is TurnStatus.COMPLETED
    assert outcome.request.run_id == request.run_id
    assert outcome.request.query == request.query
    assert outcome.request.metadata["turn_execution_kind"] == "chat"
    assert outcome.provider is not None
    assert outcome.provider.model == "glm-test"
    assert outcome.output is not None
    assert outcome.output.document.plain_text == "Runway looks stable."
    assert outcome.output.artifacts == (artifact,)
    assert outcome.tool_runtime_state == {"frontier": 1}
    assert trace == ["agent", "verification"]
    assert verifier.contexts[0].tool_runtime_state == {"frontier": 1}
    assert registry.resolve_calls == [
        {"provider": ProviderName.GLM, "provider_model": "glm-test"}
    ]

    events = outcome.events
    assert [event.sequence for event in events] == list(range(len(events)))
    assert isinstance(events[0], RunStartedEvent)
    assert events[0].thread_id == "session-lifecycle"
    assert events[0].assistant_id == "assistant-lifecycle"
    assert isinstance(events[-1], RunCompletedEvent)
    assert sum(isinstance(event, RunStartedEvent) for event in events) == 1
    assert sum(isinstance(event, RunCompletedEvent) for event in events) == 1
    assert any(isinstance(event, ToolCallEvent) for event in events)
    assert any(isinstance(event, ToolResultEvent) for event in events)

    tool_result_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, ToolResultEvent)
    )
    verification_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, VerificationEvent)
    )
    artifact_index = next(
        index for index, event in enumerate(events) if isinstance(event, ArtifactEvent)
    )
    answer_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, AnswerDocumentEvent)
    )
    terminal_index = len(events) - 1
    assert (
        tool_result_index
        < verification_index
        < artifact_index
        < answer_index
        < terminal_index
    )
    verification_event = events[verification_index]
    assert verification_event.graph_hash == outcome.output.attribution.graph_hash


@pytest.mark.asyncio
async def test_loop_rejects_conflicting_artifacts_across_tool_results() -> None:
    artifact = _artifact()
    conflicting = artifact.model_copy(update={"name": "different-name.json"})
    loop = _loop(
        agent=_Agent(artifacts=(artifact, conflicting)),
        verification=_Verifier(),
    )

    outcome = await loop.invoke(_agentic_request("run-conflicting-artifacts"))

    assert outcome.status is TurnStatus.FAILED
    assert outcome.output is None
    assert outcome.error is not None
    assert outcome.error.code == "FINALIZE_FAILED"
    assert outcome.error.message == (
        "conflicting artifact payloads share artifact_id 'artifact-runway'"
    )


@pytest.mark.asyncio
async def test_shadow_submission_failure_cannot_reverse_a_completed_turn() -> None:
    class _RejectingShadowRunner:
        def submit(self, _evaluation: object) -> asyncio.Task[Any]:
            raise RuntimeError("shadow scheduler unavailable")

    loop = _loop(
        agent=_Agent(markdown="Runway looks stable."),
        verification=_Verifier(),
        shadow_evaluation_runner=_RejectingShadowRunner(),
    )

    outcome = await loop.invoke(_agentic_request("run-shadow-submit-failure"))

    assert outcome.status is TurnStatus.COMPLETED
    assert outcome.error is None
    assert isinstance(outcome.events[-1], RunCompletedEvent)
    assert not any(isinstance(event, RunFailedEvent) for event in outcome.events)
    await loop.close()


@pytest.mark.asyncio
async def test_loop_stream_yields_each_event_then_one_terminal_outcome() -> None:
    agent = _Agent(markdown="你好, 我在。")
    verifier = _Verifier()
    loop = _loop(agent=agent, verification=verifier)
    request = TurnRequest(
        run_id="run-stream",
        query="你好!",
        provider=ProviderName.GLM,
        session_id="session-lifecycle",
    )

    updates = [update async for update in loop.stream(request, start_sequence=4)]

    streamed_events = [event for update in updates for event in update.events]
    result_updates = [update.result for update in updates if update.result is not None]
    assert len(result_updates) == 1
    outcome = result_updates[0]
    assert outcome.status is TurnStatus.COMPLETED
    assert outcome.output is not None
    assert outcome.output.document.plain_text == "你好, 我在。"
    assert tuple(streamed_events) == outcome.events
    assert [event.sequence for event in streamed_events] == list(
        range(4, 4 + len(streamed_events))
    )
    assert isinstance(streamed_events[-1], RunCompletedEvent)
    assert agent.contexts[0].route is TurnRoute.DIRECT


@pytest.mark.asyncio
async def test_provider_resolution_failure_returns_one_canonical_terminal() -> None:
    registry = _ProviderRegistry(error=RuntimeError("provider registry exploded"))
    loop = _loop(
        agent=_Agent(),
        verification=_Verifier(),
        provider_registry=registry,
    )

    outcome = await loop.invoke(_agentic_request("run-provider-failure"))

    assert outcome.status is TurnStatus.FAILED
    assert outcome.provider is None
    assert outcome.output is None
    assert outcome.error is not None
    assert outcome.error.code == "PROVIDER_RESOLUTION_FAILED"
    assert outcome.error.details == {
        "stage": "provider_resolution",
        "exception_type": "RuntimeError",
    }
    assert len(outcome.events) == 1
    assert isinstance(outcome.events[0], RunFailedEvent)
    assert outcome.events[0].sequence == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stage", "expected_code"),
    (
        ("agent", "AGENT_FAILED"),
        ("verification", "VERIFICATION_FAILED"),
    ),
)
async def test_service_failure_preserves_event_prefix_and_closes_once(
    stage: str,
    expected_code: str,
) -> None:
    async def explode(*_args: object) -> Any:
        raise RuntimeError(f"{stage} exploded")

    agent: Any = explode if stage == "agent" else _Agent()
    verification: Any = explode if stage == "verification" else _Verifier()
    loop = _loop(
        agent=agent,
        verification=verification,
    )

    outcome = await loop.invoke(_agentic_request(f"run-{stage}-failure"))

    assert outcome.status is TurnStatus.FAILED
    assert outcome.output is None
    assert outcome.error is not None
    assert outcome.error.code == expected_code
    assert outcome.error.message == f"{stage} exploded"
    assert outcome.error.details == {
        "stage": stage,
        "exception_type": "RuntimeError",
    }
    assert isinstance(outcome.events[0], RunStartedEvent)
    assert isinstance(outcome.events[-1], RunFailedEvent)
    assert outcome.events[-1].error.code == expected_code
    assert sum(isinstance(event, RunFailedEvent) for event in outcome.events) == 1
    assert [event.sequence for event in outcome.events] == list(
        range(len(outcome.events))
    )


@pytest.mark.asyncio
async def test_cancelling_a_live_turn_returns_retryable_terminal_failure() -> None:
    release = asyncio.Event()
    agent = _Agent(markdown="This should not complete.", wait_until=release)
    loop = _loop(
        agent=agent,
        verification=_Verifier(),
    )
    request = TurnRequest(
        run_id="run-cancelled",
        query="你好",
        provider=ProviderName.GLM,
        session_id="session-lifecycle",
    )
    run = loop.start(request, start_sequence=12)
    await asyncio.wait_for(agent.entered.wait(), timeout=1)

    run.cancel()
    outcome = await asyncio.wait_for(run.result(), timeout=1)

    assert outcome.status is TurnStatus.FAILED
    assert outcome.error is not None
    assert outcome.error.code == "TURN_CANCELLED"
    assert outcome.error.retryable is True
    assert outcome.error.details == {
        "stage": "agent",
        "exception_type": "CancelledError",
    }
    assert isinstance(outcome.events[-1], RunFailedEvent)
    assert [event.sequence for event in outcome.events] == list(
        range(12, 12 + len(outcome.events))
    )
    assert run.done is True


@pytest.mark.asyncio
@pytest.mark.parametrize("use_timeout", [False, True])
async def test_caller_cancellation_survives_the_turn_terminal_record(
    use_timeout: bool,
) -> None:
    agent = _Agent(wait_until=asyncio.Event())
    loop = _loop(agent=agent, verification=_Verifier())
    request = TurnRequest(
        run_id="caller-cancelled", query="你好", provider=ProviderName.GLM
    )
    deadlines = []
    continued = []

    async def caller():
        async with asyncio.timeout(None) as deadline:
            deadlines.append(deadline)
            await loop.invoke(request)
            continued.append(True)

    task = asyncio.create_task(caller())
    await asyncio.wait_for(agent.entered.wait(), timeout=1)
    if use_timeout:
        deadlines[0].reschedule(asyncio.get_running_loop().time())
    else:
        task.cancel()
    with pytest.raises(TimeoutError if use_timeout else asyncio.CancelledError):
        await task
    assert not continued
    terminal = agent.contexts[0].emitter.events[-1]
    assert isinstance(terminal, RunFailedEvent)
    assert terminal.error.code == "TURN_CANCELLED"


@pytest.mark.asyncio
async def test_matching_proposal_result_and_answer_anchor_complete() -> None:
    proposal_result = ToolResultRecord(
        call_id="call-proposal",
        tool_name="propose_transaction",
        status="success",
        proposal_group_id="group-1",
        output={
            "proposal_group": {"group_id": "group-1", "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": "group-1"},
            "answer_token": "[proposal:group-1]",
        },
    )
    loop = _loop(
        agent=_Agent(
            markdown="Proposal ready.\n\n[proposal:group-1]",
            tool_results=(proposal_result,),
        ),
        verification=AnswerVerifier(guardian_agent=GuardianAgent()),
    )

    outcome = await loop.invoke(_agentic_request("run-proposal-valid"))

    assert outcome.status is TurnStatus.COMPLETED
    assert outcome.output is not None
    assert any(
        block.type == "proposal_ref" and block.group_id == "group-1"
        for block in outcome.output.document.blocks
    )
    assert isinstance(outcome.events[-1], RunCompletedEvent)


@pytest.mark.asyncio
async def test_approved_tool_result_adds_its_card_without_model_anchor_or_flag() -> None:
    proposal_result = ToolResultRecord(
        call_id="call-proposal",
        tool_name="propose_transaction",
        status="success",
        proposal_group_id="group-1",
        output={
            "proposal_group": {"group_id": "group-1", "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": "group-1"},
            "answer_token": "[proposal:group-1]",
        },
    )
    loop = _loop(
        agent=_Agent(
            markdown="Proposal ready for review.",
            tool_results=(proposal_result,),
        ),
        verification=AnswerVerifier(guardian_agent=GuardianAgent()),
    )

    outcome = await loop.invoke(_agentic_request("run-proposal-reconciled"))

    assert outcome.status is TurnStatus.COMPLETED
    assert outcome.output is not None
    assert [
        block.group_id
        for block in outcome.output.document.blocks
        if block.type == "proposal_ref"
    ] == ["group-1"]
    verification = next(
        event for event in outcome.events if isinstance(event, VerificationEvent)
    )
    assert verification.status == "passed"
    assert not verification.issues
    assert isinstance(outcome.events[-1], RunCompletedEvent)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("markdown", "tool_results"),
    (
        ("Proposal ready.\n\n[proposal:group-1]", ()),
        (
            "[proposal:group-1]\n\n[proposal:group-1]",
            (
                ToolResultRecord(
                    call_id="call-proposal",
                    tool_name="propose_transaction",
                    status="success",
                    proposal_group_id="group-1",
                    output={
                        "proposal_group": {"group_id": "group-1"},
                        "answer_part": {
                            "type": "proposal_ref",
                            "group_id": "group-1",
                        },
                        "answer_token": "[proposal:group-1]",
                    },
                ),
            ),
        ),
    ),
)
async def test_proposal_anchor_mismatch_is_reconciled_without_hiding_answer(
    markdown: str,
    tool_results: tuple[ToolResultRecord, ...],
) -> None:
    loop = _loop(
        agent=_Agent(markdown=markdown, tool_results=tool_results),
        verification=AnswerVerifier(guardian_agent=GuardianAgent()),
    )

    outcome = await loop.invoke(_agentic_request("run-proposal-invalid"))

    assert outcome.status is TurnStatus.COMPLETED
    assert outcome.output is not None
    proposal_blocks = [
        block
        for block in outcome.output.document.blocks
        if block.type == "proposal_ref"
    ]
    assert len(proposal_blocks) == len(tool_results)
    verification = next(
        event for event in outcome.events if isinstance(event, VerificationEvent)
    )
    assert verification.status == "flagged"
    assert {issue.code for issue in verification.issues} == {
        "INVALID_PROPOSAL_REFERENCE"
    }
    assert any(isinstance(event, AnswerDocumentEvent) for event in outcome.events)
    assert isinstance(outcome.events[-1], RunCompletedEvent)


@pytest.mark.asyncio
async def test_data_named_proposal_does_not_create_an_answer_interaction() -> None:
    result = ToolResultRecord(
        call_id="call-read",
        tool_name="read_analysis",
        status="success",
        output={"proposal": {"group_id": "data-group"}},
    )
    loop = _loop(
        agent=_Agent(markdown="Analysis complete.", tool_results=(result,)),
        verification=_Verifier(),
    )

    outcome = await loop.invoke(_agentic_request("run-proposal-shaped-data"))

    assert outcome.status is TurnStatus.COMPLETED
    assert outcome.output is not None
    assert not any(
        block.type == "proposal_ref" for block in outcome.output.document.blocks
    )
    verification = next(
        event for event in outcome.events if isinstance(event, VerificationEvent)
    )
    assert verification.status == "passed"
    assert verification.issues == ()


@pytest.mark.asyncio
async def test_output_duration_measures_the_whole_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from vestry.runtime.loop import engine

    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(engine, "time", SimpleNamespace(perf_counter=lambda: clock.now))

    async def generate(context):
        result = await _Agent()(context)
        clock.now = 100.5
        return result

    async def verify(context, agent):
        result = await _Verifier()(context, agent)
        clock.now = 101.25
        return result

    loop = _loop(agent=generate, verification=verify)

    outcome = await loop.invoke(_agentic_request("run-total-duration"))

    assert outcome.output is not None
    assert outcome.output.duration_ms == 1250
    assert outcome.output.duration_ms != 6
    checking = [event for event in outcome.events
                if isinstance(event, WorkActivityEvent)
                and event.activity_key == "checking_evidence"]
    assert [event.status for event in checking] == ["started", "completed"]
    assert checking[1].duration_ms == 750


def test_loop_rejects_an_emitter_owned_by_another_run() -> None:
    loop = _loop(
        agent=_Agent(),
        verification=_Verifier(),
    )
    request = _agentic_request("run-a")

    with pytest.raises(ValueError, match="run ids must match"):
        loop.start(request, emitter=RunEventEmitter(run_id="run-b"))


@pytest.mark.asyncio
async def test_provider_http_status_survives_terminal_failure_for_background_policy():
    from vestry.application.services.chat_suggestions import (
        SuggestionResearchError,
        suggestion_failure_kind,
    )
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekHTTPError

    async def explode(*_args):
        raise DeepSeekHTTPError(
            status_code=402,
            message="Balance required",
            error_code=None,
            provider_request_id=None,
            retry_after_seconds=None,
        )

    outcome = await _loop(agent=explode, verification=_Verifier()).invoke(
        _agentic_request("background-balance-failure")
    )
    assert outcome.error.details["provider_status_code"] == 402
    error = SuggestionResearchError(
        outcome.error.message, outcome.error.details["provider_status_code"]
    )
    assert suggestion_failure_kind(error) == "provider"
