from __future__ import annotations

import operator
import time
from typing import Annotated, TypedDict

from vestry.runtime import (
    AnswerPayload,
    ArtifactPayload,
    EvidenceRecord,
    JsonValue,
    ProvenanceRecord,
    RuntimeStreamEvent,
    RunError,
    RunOutput,
    TokenUsage,
)

from .types import (
    GraphNodeContext,
    GraphPhase,
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ResolvedProvider,
    freeze_json_object,
)


class RuntimeGraphState(TypedDict):
    request: GraphRunRequest
    provider: ResolvedProvider
    status: GraphRunStatus
    current_phase: GraphPhase | None
    started_at_monotonic: float
    sequence: int
    phase_history: Annotated[list[GraphPhase], operator.add]
    events: Annotated[list[RuntimeStreamEvent], operator.add]
    context: dict[str, JsonValue]
    provenance: Annotated[list[ProvenanceRecord], operator.add]
    evidence: Annotated[list[EvidenceRecord], operator.add]
    artifacts: Annotated[list[ArtifactPayload], operator.add]
    answer_chunks: Annotated[list[str], operator.add]
    final_answer: AnswerPayload | None
    usage: TokenUsage | None
    duration_ms: int | None
    output: RunOutput | None
    error: RunError | None


def build_initial_state(
    request: GraphRunRequest,
    provider: ResolvedProvider,
) -> RuntimeGraphState:
    return RuntimeGraphState(
        request=request,
        provider=provider,
        status=GraphRunStatus.PENDING,
        current_phase=None,
        started_at_monotonic=time.perf_counter(),
        sequence=0,
        phase_history=[],
        events=[],
        context=freeze_json_object({}),
        provenance=[],
        evidence=[],
        artifacts=[],
        answer_chunks=[],
        final_answer=None,
        usage=None,
        duration_ms=None,
        output=None,
        error=None,
    )


def build_node_context(
    state: RuntimeGraphState,
    *,
    phase: GraphPhase,
) -> GraphNodeContext:
    return GraphNodeContext(
        request=state["request"],
        provider=state["provider"],
        phase=phase,
        status=state["status"],
        current_phase=phase,
        phase_history=tuple(state["phase_history"]),
        events=tuple(state["events"]),
        context=state["context"],
        provenance=tuple(state["provenance"]),
        evidence=tuple(state["evidence"]),
        artifacts=tuple(state["artifacts"]),
        answer_chunks=tuple(state["answer_chunks"]),
        final_answer=state["final_answer"],
        usage=state["usage"],
        output=state["output"],
        error=state["error"],
    )


def state_to_result(state: RuntimeGraphState) -> GraphRunResult:
    return GraphRunResult(
        request=state["request"],
        provider=state["provider"],
        status=state["status"],
        current_phase=state["current_phase"],
        phase_history=tuple(state["phase_history"]),
        events=tuple(state["events"]),
        context=state["context"],
        output=state["output"],
        error=state["error"],
    )


__all__ = [
    "RuntimeGraphState",
    "build_initial_state",
    "build_node_context",
    "state_to_result",
]
