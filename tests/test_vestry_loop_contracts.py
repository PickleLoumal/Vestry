from __future__ import annotations

from collections.abc import Mapping
from dataclasses import FrozenInstanceError

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionIssue
from vestry.attribution.run import AttributionRun
from vestry.runtime.contracts import RunError, RunOutput, WorkActivityEvent
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    AgentOutcome,
    ToolCallRecord,
    ToolResultRecord,
    TurnExecutionContext,
    TurnOutcome,
    TurnRequest,
    TurnStatus,
    VerificationRecord,
)
from vestry.runtime.providers.contracts import (
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
)


class _Client:
    enabled = True

    async def create(self, **_kwargs: object) -> object:
        return {}

    async def close(self) -> None:
        return None

    async def prewarm_transport(self) -> None:
        return None


def _provider() -> ResolvedProvider:
    return ResolvedProvider(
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


def _answer_output(run_id: str) -> RunOutput:
    snapshot = AttributionRun.open(
        run_id=run_id,
        session_id="session-contracts",
    ).freeze()
    answer = AnswerAttributor.compile(
        raw_markdown="Runway is stable.",
        evidence=snapshot,
    )
    return RunOutput(document=answer.document, attribution=answer.attribution)


def _final_identity(run_id: str) -> dict[str, object]:
    return {
        "response_id": None,
        "item_id": f"{run_id}:assistant",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


def test_turn_request_validates_and_canonicalizes_admission_data() -> None:
    request = TurnRequest(
        run_id="  run-contract  ",
        query="Check runway",
        provider="GLM",
        provider_model="  glm-test  ",
        session_id="  session-1  ",
        assistant_id="\n assistant-1 \t",
        metadata={"filters": {"accounts": ["cash"]}},
    )

    assert request.run_id == "run-contract"
    assert request.provider is ProviderName.GLM
    assert request.provider_model == "glm-test"
    assert request.session_id == "session-1"
    assert request.assistant_id == "assistant-1"
    assert isinstance(request.metadata, Mapping)
    assert isinstance(request.metadata["filters"], Mapping)
    assert request.metadata["filters"]["accounts"] == ("cash",)

    deepseek_request = TurnRequest(
        run_id="run",
        query="Check",
        provider="DEEPSEEK",
        provider_model=" deepseek-v4-pro ",
    )
    assert deepseek_request.provider is ProviderName.DEEPSEEK
    assert deepseek_request.provider_model == "deepseek-v4-pro"

    with pytest.raises(ValueError, match="Unsupported provider"):
        TurnRequest(run_id="run", query="Check", provider="unsupported")
    with pytest.raises(ValueError, match="query must not be blank"):
        TurnRequest(run_id="run", query="  ", provider=ProviderName.GLM)
    with pytest.raises(TypeError, match="valid JSON value"):
        TurnRequest(
            run_id="run",
            query="Check",
            provider=ProviderName.GLM,
            metadata={"invalid": object()},
        )


def test_turn_request_normalizes_blank_optional_identity_fields() -> None:
    request = TurnRequest(
        run_id="run-blank-optionals",
        query="Check runway",
        provider=ProviderName.GLM,
        provider_model="   ",
        session_id="\n\t",
        assistant_id="  ",
    )

    assert request.provider_model is None
    assert request.session_id is None
    assert request.assistant_id is None


def test_turn_context_and_model_outputs_are_deeply_immutable() -> None:
    request = TurnRequest(
        run_id="run-immutable",
        query="Check runway",
        provider=ProviderName.GLM,
        metadata={"plan": {"steps": ["retrieve", "synthesize"]}},
    )
    emitter = RunEventEmitter(run_id=request.run_id)
    context = TurnExecutionContext(
        tool_pool_request=TurnContextSnapshot.from_turn_request(
            request
        ).tool_pool_request(),
        request=request,
        provider=_provider(),
        emitter=emitter,
        recommended_skill_ids=("budget", "budget", "fact-citation"),
        tool_runtime_state={"cursor": {"items": [1, 2]}},
        rollout_response_items=({"type": "message", "content": [{"text": "draft"}]},),
    )
    outcome = AgentOutcome(
        draft_markdown="Runway is stable.",
        draft_visibility="user",
        attribution_snapshot=AttributionRun.open(
            run_id=request.run_id,
            session_id="session-immutable",
        ).freeze(),
        final_response_identity=_final_identity(request.run_id),
        tool_calls=[
            ToolCallRecord(
                call_id="call-1",
                tool_name="quant_deep_scan",
                arguments={"windows": [3, 6]},
            )
        ],
        tool_results=[
            ToolResultRecord(
                call_id="call-1",
                tool_name="quant_deep_scan",
                status="success",
                output={"summary": {"months": [8.4]}},
            )
        ],
        tool_runtime_state={"done": ["call-1"]},
    )

    assert context.recommended_skill_ids == ("budget", "fact-citation")
    assert context.tool_runtime_state["cursor"]["items"] == (1, 2)
    assert context.rollout_response_items[0]["content"][0]["text"] == "draft"
    assert isinstance(outcome.tool_calls, tuple)
    assert isinstance(outcome.tool_results, tuple)
    assert outcome.tool_calls[0].arguments["windows"] == (3, 6)
    assert outcome.tool_results[0].output["summary"]["months"] == (8.4,)

    with pytest.raises(FrozenInstanceError):
        context.route = context.route  # type: ignore[misc]
    with pytest.raises(TypeError):
        context.tool_runtime_state["cursor"]["next"] = 3
    with pytest.raises(AttributeError):
        outcome.tool_results.append(outcome.tool_results[0])


def test_native_result_records_coerce_sequences_and_reject_non_json_output() -> None:
    issue = AttributionIssue(
        code="ROUNDED_OUTPUT",
        severity="warning",
        message="Rounded output",
    )
    verification = VerificationRecord(
        status="passed",
        summary="Verified",
        graph_hash="0" * 64,
        issues=[issue],
    )
    tool_result = ToolResultRecord(
        call_id="call-output",
        tool_name="quant_deep_scan",
        status="success",
        artifacts=[],
        output={"summary": {"months": [8.4]}},
    )

    assert verification.issues == (issue,)
    assert tool_result.artifacts == ()
    assert isinstance(tool_result.output, Mapping)
    assert tool_result.output["summary"]["months"] == (8.4,)

    with pytest.raises(TypeError, match="valid JSON value"):
        ToolResultRecord(
            call_id="call-bad-output",
            tool_name="quant_deep_scan",
            status="error",
            output={"invalid": object()},
        )


def test_turn_outcome_enforces_terminal_payloads_and_freezes_snapshots() -> None:
    request = TurnRequest(
        run_id="run-outcome",
        query="Check runway",
        provider=ProviderName.GLM,
    )
    emitter = RunEventEmitter(run_id=request.run_id)
    activity = emitter.emit(
        WorkActivityEvent,
        item_id="activity-agent",
        activity_key="starting_analysis",
        status="started",
    )
    completed = TurnOutcome(
        request=request,
        provider=_provider(),
        status=TurnStatus.COMPLETED,
        events=[activity],
        output=_answer_output(request.run_id),
        tool_runtime_state={"completed_calls": ["call-1"]},
        final_response_identity=_final_identity(request.run_id),
    )
    failed = TurnOutcome(
        request=request,
        provider=None,
        status=TurnStatus.FAILED,
        events=[],
        error=RunError(code="FAILED", message="Failed"),
    )

    assert completed.events == (activity,)
    assert completed.tool_runtime_state["completed_calls"] == ("call-1",)
    assert failed.error is not None

    with pytest.raises(ValueError, match="completed turn requires RunOutput"):
        TurnOutcome(
            request=request,
            provider=_provider(),
            status=TurnStatus.COMPLETED,
            events=(),
        )
    with pytest.raises(ValueError, match="failed turn requires RunError"):
        TurnOutcome(
            request=request,
            provider=None,
            status=TurnStatus.FAILED,
            events=(),
        )
