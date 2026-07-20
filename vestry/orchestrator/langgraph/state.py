from __future__ import annotations

import operator
import time
from typing import Annotated, Literal, TypedDict

from vestry.attribution.contracts import AttributedAnswer, AttributionRunSnapshot
from vestry.runtime import (
    ArtifactPayload,
    JsonValue,
    ProvenanceRecord,
    RunError,
    RunOutput,
    RuntimeStreamEvent,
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
    artifacts: Annotated[list[ArtifactPayload], operator.add]
    proposal_group_ids: Annotated[list[str], operator.add]
    draft_markdown: str | None
    draft_visibility: Literal["user", "transient"]
    attribution_snapshot: AttributionRunSnapshot | None
    attributed_answer: AttributedAnswer | None
    usage: TokenUsage | None
    duration_ms: int | None
    output: RunOutput | None
    error: RunError | None
    rollout_response_items: list[dict[str, JsonValue]]
    final_response_identity: dict[str, JsonValue] | None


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
        artifacts=[],
        proposal_group_ids=[],
        draft_markdown=None,
        draft_visibility="user",
        attribution_snapshot=None,
        attributed_answer=None,
        usage=None,
        duration_ms=None,
        output=None,
        error=None,
        rollout_response_items=[],
        final_response_identity=None,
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
        artifacts=tuple(state["artifacts"]),
        draft_markdown=state["draft_markdown"],
        draft_visibility=state["draft_visibility"],
        attribution_snapshot=state["attribution_snapshot"],
        attributed_answer=state["attributed_answer"],
        usage=state["usage"],
        output=state["output"],
        error=state["error"],
        rollout_response_items=tuple(state.get("rollout_response_items", []) or []),
        final_response_identity=state.get("final_response_identity"),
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
