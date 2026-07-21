from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from vestry.attribution.contracts import (
    AnswerBlock,
    BlockquoteBlock,
    ListBlock,
    ProposalRefBlock,
)
from vestry.logging import get_logger
from vestry.runtime import (
    AnswerDocumentEvent,
    ArtifactEvent,
    PhaseEvent,
    RetrievalEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    ToolCallEvent,
    ToolResultEvent,
    VerificationEvent,
    WorkActivityEvent,
)
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.turn_context import RuntimeTurnContext

from .providers.base import ProviderRegistry
from .skill_discovery import start_skill_discovery
from .state import (
    RuntimeGraphState,
    build_initial_state,
    build_node_context,
    state_to_result,
)
from .turn_opening import start_turn_opening_policy
from .types import (
    GraphNodeService,
    GraphPhase,
    GraphPhaseStatus,
    GraphRunRequest,
    GraphRunStatus,
    freeze_json_object,
    thaw_json_object,
    thaw_json_value,
)

logger = get_logger(__name__)

_T = TypeVar("_T")


def _proposal_group_ids(blocks: tuple[AnswerBlock, ...]) -> set[str]:
    group_ids: set[str] = set()

    def visit(children: tuple[AnswerBlock, ...]) -> None:
        for block in children:
            if isinstance(block, ProposalRefBlock):
                if block.group_id in group_ids:
                    raise ValueError(
                        f"Proposal group {block.group_id} appears more than once"
                    )
                group_ids.add(block.group_id)
            elif isinstance(block, ListBlock):
                for item in block.items:
                    visit(item.blocks)
            elif isinstance(block, BlockquoteBlock):
                visit(block.blocks)

    visit(blocks)
    return group_ids


@dataclass(frozen=True, slots=True)
class GraphNodeServices:
    planning: GraphNodeService
    retrieval: GraphNodeService
    tool_execution: GraphNodeService
    synthesis: GraphNodeService
    verification: GraphNodeService


class LangGraphApp:
    def __init__(
        self,
        *,
        node_services: GraphNodeServices,
        provider_registry: ProviderRegistry | None = None,
        graph_name: str = "vestry_langgraph",
    ) -> None:
        self._node_services = node_services
        self._provider_registry = provider_registry or ProviderRegistry()
        self._graph_name = graph_name
        self._compiled: Any | None = None

    def compile(self) -> Any:
        if self._compiled is not None:
            return self._compiled

        graph = StateGraph(RuntimeGraphState)
        graph.add_node(GraphPhase.BOOTSTRAP.value, self._bootstrap_node)
        graph.add_node(
            GraphPhase.PLANNING.value,
            self._planning_node,
        )
        graph.add_node(
            GraphPhase.RETRIEVAL.value,
            self._retrieval_node,
        )
        graph.add_node(
            GraphPhase.TOOL_EXECUTION.value,
            self._tool_execution_node,
        )
        graph.add_node(
            GraphPhase.SYNTHESIS.value,
            self._synthesis_node,
        )
        graph.add_node(
            GraphPhase.VERIFICATION.value,
            self._verification_node,
        )
        graph.add_node("finalize", self._finalize_node)
        graph.add_node("finalize_failure", self._finalize_failed_node)

        graph.add_edge(START, GraphPhase.BOOTSTRAP.value)
        graph.add_conditional_edges(
            GraphPhase.BOOTSTRAP.value,
            self._route_after_phase(GraphPhase.PLANNING.value),
        )
        graph.add_conditional_edges(
            GraphPhase.PLANNING.value,
            self._route_after_phase(GraphPhase.RETRIEVAL.value),
        )
        graph.add_conditional_edges(
            GraphPhase.RETRIEVAL.value,
            self._route_after_phase(GraphPhase.TOOL_EXECUTION.value),
        )
        graph.add_conditional_edges(
            GraphPhase.TOOL_EXECUTION.value,
            self._route_after_phase(GraphPhase.SYNTHESIS.value),
        )
        graph.add_conditional_edges(
            GraphPhase.SYNTHESIS.value,
            self._route_after_phase(GraphPhase.VERIFICATION.value),
        )

        graph.add_conditional_edges(
            GraphPhase.VERIFICATION.value,
            self._route_after_phase("finalize"),
        )
        graph.add_edge("finalize", END)
        graph.add_edge("finalize_failure", END)

        self._compiled = graph.compile(name=self._graph_name)
        return self._compiled

    def build_initial_state(self, request: GraphRunRequest) -> RuntimeGraphState:
        provider = self._provider_registry.resolve(
            provider=request.provider,
            provider_model=request.provider_model,
        )
        return build_initial_state(request, provider)

    def to_result(self, state: RuntimeGraphState):
        return state_to_result(state)

    async def close(self) -> None:
        await self._provider_registry.close()

    async def _bootstrap_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        request = state["request"]
        sequence = state["sequence"]
        events: list[Any] = []
        current_sequence = sequence

        try:
            events.append(
                RunStartedEvent(
                    run_id=request.run_id,
                    sequence=current_sequence,
                    node=GraphPhase.BOOTSTRAP.value,
                    graph=self._graph_name,
                    input=request.query,
                    thread_id=request.thread_id,
                    assistant_id=request.assistant_id,
                    metadata=thaw_json_object(request.metadata),
                )
            )
            current_sequence += 1
            events.append(
                PhaseEvent(
                    run_id=request.run_id,
                    sequence=current_sequence,
                    node=GraphPhase.BOOTSTRAP.value,
                    phase=GraphPhase.BOOTSTRAP.value,
                    status=GraphPhaseStatus.STARTED.value,
                )
            )
            current_sequence += 1
            events.append(
                PhaseEvent(
                    run_id=request.run_id,
                    sequence=current_sequence,
                    node=GraphPhase.BOOTSTRAP.value,
                    phase=GraphPhase.BOOTSTRAP.value,
                    status=GraphPhaseStatus.COMPLETED.value,
                    message="LangGraph runtime initialized.",
                )
            )
            current_sequence += 1
            # Layer 3 — kick off the concurrent fast-model skill discovery
            # pass (Claude Code's startSkillDiscoveryPrefetch equivalent). It
            # runs alongside planning/retrieval/tool_exec; synthesis awaits it
            # with a short timeout. Fire-and-forget: the launcher swallows all
            # errors and returns None when the flag is off, so the run never
            # depends on it.
            try:
                turn_context = RuntimeTurnContext.from_graph_request(request)
                if not turn_context.extra_metadata.get("onboarding_active"):
                    discovery_task = start_skill_discovery(
                        run_id=request.run_id,
                        query=request.query,
                        provider_registry=self._provider_registry,
                        activation_ctx=turn_context.skill_activation_context(),
                    )
                    if discovery_task is not None:
                        events.append(
                            WorkActivityEvent(
                                run_id=request.run_id,
                                sequence=current_sequence,
                                node=GraphPhase.BOOTSTRAP.value,
                                item_id=turn_context.work_activity_item_id(
                                    "matching_capabilities"
                                ),
                                activity_key="matching_capabilities",
                                status="started",
                            )
                        )
                        current_sequence += 1
                    if discovery_task is None:
                        start_turn_opening_policy(
                            run_id=request.run_id,
                            query=request.query,
                            provider_registry=self._provider_registry,
                        )
            except Exception as exc:
                # Never destabilize bootstrap on a discovery launch failure.
                logger.warning(
                    "skill_discovery_bootstrap_failed",
                    run_id=request.run_id,
                    error=str(exc),
                )
            return {
                "status": GraphRunStatus.RUNNING,
                "current_phase": GraphPhase.BOOTSTRAP,
                "phase_history": [GraphPhase.BOOTSTRAP],
                "events": events,
                "sequence": current_sequence,
            }
        except Exception as exc:
            phase_error = self._build_phase_error(GraphPhase.BOOTSTRAP, exc)
            events.append(
                PhaseEvent(
                    run_id=request.run_id,
                    sequence=current_sequence,
                    node=GraphPhase.BOOTSTRAP.value,
                    phase=GraphPhase.BOOTSTRAP.value,
                    status=GraphPhaseStatus.FAILED.value,
                    message=phase_error.message,
                    metadata=self._error_metadata(phase_error, exc),
                )
            )
            current_sequence += 1
            return {
                "status": GraphRunStatus.FAILED,
                "current_phase": GraphPhase.BOOTSTRAP,
                "phase_history": [GraphPhase.BOOTSTRAP],
                "events": events,
                "sequence": current_sequence,
                "error": phase_error,
                "output": None,
            }

    async def _planning_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        return await self._execute_phase(
            state,
            phase=GraphPhase.PLANNING,
            service=self._node_services.planning,
        )

    async def _retrieval_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        return await self._execute_phase(
            state,
            phase=GraphPhase.RETRIEVAL,
            service=self._node_services.retrieval,
        )

    async def _tool_execution_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        return await self._execute_phase(
            state,
            phase=GraphPhase.TOOL_EXECUTION,
            service=self._node_services.tool_execution,
        )

    async def _synthesis_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        return await self._execute_phase(
            state,
            phase=GraphPhase.SYNTHESIS,
            service=self._node_services.synthesis,
        )

    async def _verification_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        return await self._execute_phase(
            state,
            phase=GraphPhase.VERIFICATION,
            service=self._node_services.verification,
        )

    async def _finalize_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        request = state["request"]
        sequence = state["sequence"]
        try:
            answer = state["attributed_answer"]
            if answer is None:
                raise ValueError(
                    "Verification must produce an AttributedAnswer before finalize"
                )
            artifacts = self._unique_by(
                state["artifacts"],
                key=lambda artifact: artifact.artifact_id,
            )

            proposal_group_ids = set(state.get("proposal_group_ids") or ())
            for event in state["events"]:
                if not isinstance(event, ToolResultEvent) or event.status != "success":
                    continue
                raw_output = (
                    thaw_json_value(event.output) if event.output is not None else None
                )
                if not isinstance(raw_output, Mapping):
                    continue
                raw_group = raw_output.get("proposal_group") or raw_output.get(
                    "proposal"
                )
                if not isinstance(raw_group, Mapping):
                    continue
                raw_group_id = raw_group.get("group_id")
                if isinstance(raw_group_id, str) and raw_group_id.strip():
                    proposal_group_ids.add(raw_group_id.strip())
            document_group_ids = _proposal_group_ids(answer.document.blocks)
            if document_group_ids != proposal_group_ids:
                raise ValueError(
                    "Answer proposal anchors do not match successful proposal groups"
                )

            usage_snapshot = run_usage_registry.get(request.run_id)
            output = RunOutput(
                document=answer.document,
                attribution=answer.attribution,
                artifacts=artifacts,
                usage=state["usage"],
                duration_ms=max(
                    0,
                    int((time.perf_counter() - state["started_at_monotonic"]) * 1000),
                ),
                provider_model=(
                    usage_snapshot.provider_model
                    if usage_snapshot is not None
                    else state["provider"].model
                ),
            )

            events: list[Any] = [
                AnswerDocumentEvent(
                    run_id=request.run_id,
                    sequence=sequence,
                    node="finalize",
                    document=answer.document,
                    attribution=answer.attribution,
                )
            ]
            sequence += 1

            completed_event = RunCompletedEvent(
                run_id=request.run_id,
                sequence=sequence,
                output=output,
                rollout_response_items=tuple(
                    dict(item)
                    for item in state.get("rollout_response_items", [])
                ),
                final_response_identity=(
                    dict(state["final_response_identity"])
                    if state.get("final_response_identity") is not None
                    else None
                ),
            )
            events.append(completed_event)

            return {
                "status": GraphRunStatus.COMPLETED,
                "current_phase": None,
                "events": events,
                "sequence": sequence + 1,
                "attributed_answer": answer,
                "output": output,
            }
        except Exception as exc:
            usage_snapshot = run_usage_registry.get(request.run_id)
            finalize_error = RunError(
                code="FINALIZE_FAILED",
                message=str(exc).strip() or "LangGraph finalize step failed",
                retryable=False,
                details={
                    "stage": "finalize",
                    "exception_type": exc.__class__.__name__,
                    "phase": (
                        state["current_phase"].value
                        if state["current_phase"] is not None
                        else "unknown"
                    ),
                },
            )
            failed_event = RunFailedEvent(
                run_id=request.run_id,
                sequence=sequence,
                node=(
                    state["current_phase"].value
                    if state["current_phase"] is not None
                    else None
                ),
                error=finalize_error,
                usage=state["usage"] or (
                    usage_snapshot.usage if usage_snapshot is not None else None
                ),
                provider_model=state["provider"].model,
            )
            return {
                "status": GraphRunStatus.FAILED,
                "current_phase": state["current_phase"],
                "events": [failed_event],
                "sequence": sequence + 1,
                "error": finalize_error,
                "output": None,
            }

    async def _finalize_failed_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        request = state["request"]
        sequence = state["sequence"]
        current_phase = state["current_phase"]
        error = state["error"] or RunError(
            code="GRAPH_RUNTIME_FAILED",
            message="LangGraph runtime failed.",
            retryable=False,
            details={
                "phase": (
                    current_phase.value if current_phase is not None else "unknown"
                ),
                "exception_type": "RuntimeError",
            },
        )
        usage_snapshot = run_usage_registry.get(request.run_id)
        failed_event = RunFailedEvent(
            run_id=request.run_id,
            sequence=sequence,
            node=current_phase.value if current_phase is not None else None,
            error=error,
            usage=state["usage"] or (
                usage_snapshot.usage if usage_snapshot is not None else None
            ),
            provider_model=(
                usage_snapshot.provider_model
                if usage_snapshot is not None
                else state["provider"].model
            ),
        )

        return {
            "status": GraphRunStatus.FAILED,
            "events": [failed_event],
            "sequence": sequence + 1,
            "error": error,
            "output": None,
        }

    async def _execute_phase(
        self,
        state: RuntimeGraphState,
        *,
        phase: GraphPhase,
        service: GraphNodeService,
    ) -> dict[str, Any]:
        request = state["request"]
        sequence = state["sequence"]
        events: list[Any] = [
            PhaseEvent(
                run_id=request.run_id,
                sequence=sequence,
                node=phase.value,
                phase=phase.value,
                status=GraphPhaseStatus.STARTED.value,
            )
        ]
        sequence += 1
        activity_started_at: float | None = None
        activity_item_id: str | None = None
        if phase == GraphPhase.RETRIEVAL:
            activity_started_at = time.perf_counter()
            activity_item_id = RuntimeTurnContext.from_graph_request(
                request
            ).work_activity_item_id("reviewing_context")
            get_stream_writer()(
                WorkActivityEvent(
                    run_id=request.run_id,
                    sequence=sequence,
                    node=phase.value,
                    item_id=activity_item_id,
                    activity_key="reviewing_context",
                    status="started",
                )
            )

        try:
            result = await service(build_node_context(state, phase=phase))
            if phase == GraphPhase.RETRIEVAL:
                source_counts = {
                    retrieval.source: len(retrieval.items)
                    for retrieval in result.retrievals
                    if retrieval.items
                }
                get_stream_writer()(
                    WorkActivityEvent(
                        run_id=request.run_id,
                        sequence=sequence,
                        node=phase.value,
                        item_id=activity_item_id
                        or RuntimeTurnContext.from_graph_request(
                            request
                        ).work_activity_item_id("reviewing_context"),
                        activity_key="reviewing_context",
                        status="completed",
                        duration_ms=(
                            max(
                                0,
                                int((time.perf_counter() - activity_started_at) * 1000),
                            )
                            if activity_started_at is not None
                            else None
                        ),
                        metadata={
                            "item_count": sum(source_counts.values()),
                            "source_count": len(source_counts),
                            "source_counts": source_counts,
                        },
                    )
                )
            collected_provenance = list(result.provenance)
            collected_artifacts = list(result.artifacts)

            for retrieval in result.retrievals:
                events.append(
                    RetrievalEvent(
                        run_id=request.run_id,
                        sequence=sequence,
                        node=phase.value,
                        source=retrieval.source,
                        query=retrieval.query,
                        items=retrieval.items,
                        duration_ms=retrieval.duration_ms,
                    )
                )
                sequence += 1
                collected_provenance.extend(item.provenance for item in retrieval.items)

            streamed_via_writer = phase == GraphPhase.SYNTHESIS

            if not streamed_via_writer:
                for tool_call in result.tool_calls:
                    events.append(
                        ToolCallEvent(
                            run_id=request.run_id,
                            sequence=sequence,
                            node=phase.value,
                            call_id=tool_call.call_id,
                            tool_name=tool_call.tool_name,
                            item_id=tool_call.item_id,
                            output_index=tool_call.output_index,
                            provider_turn=tool_call.provider_turn,
                            arguments=thaw_json_object(tool_call.arguments),
                        )
                    )
                    sequence += 1

                for tool_result in result.tool_results:
                    events.append(
                        ToolResultEvent(
                            run_id=request.run_id,
                            sequence=sequence,
                            node=phase.value,
                            call_id=tool_result.call_id,
                            tool_name=tool_result.tool_name,
                            item_id=tool_result.item_id,
                            output_index=tool_result.output_index,
                            provider_turn=tool_result.provider_turn,
                            status=tool_result.status,
                            summary=tool_result.summary,
                            output=(
                                thaw_json_value(tool_result.output)
                                if tool_result.output is not None
                                else None
                            ),
                            artifacts=tool_result.artifacts,
                            duration_ms=tool_result.duration_ms,
                        )
                    )
                    sequence += 1

            for tool_result in result.tool_results:
                collected_artifacts.extend(tool_result.artifacts)

            if result.verification is not None:
                events.append(
                    VerificationEvent(
                        run_id=request.run_id,
                        sequence=sequence,
                        node=phase.value,
                        verifier=result.verification.verifier,
                        status=result.verification.status,
                        summary=result.verification.summary,
                        graph_hash=result.verification.graph_hash,
                        issues=result.verification.issues,
                        checked_claim_count=(
                            result.verification.checked_claim_count
                        ),
                        checked_mention_count=(
                            result.verification.checked_mention_count
                        ),
                        checked_formula_count=(
                            result.verification.checked_formula_count
                        ),
                    )
                )
                sequence += 1

            if result.artifacts:
                for artifact in result.artifacts:
                    events.append(
                        ArtifactEvent(
                            run_id=request.run_id,
                            sequence=sequence,
                            node=phase.value,
                            artifact=artifact,
                        )
                    )
                    sequence += 1

            events.append(
                PhaseEvent(
                    run_id=request.run_id,
                    sequence=sequence,
                    node=phase.value,
                    phase=phase.value,
                    status=GraphPhaseStatus.COMPLETED.value,
                    message=result.message,
                )
            )
            sequence += 1

            merged_context = thaw_json_object(state["context"])
            merged_context.update(thaw_json_object(result.state_updates))
            phase_proposal_group_ids: list[str] = []
            for tool_result in result.tool_results:
                if tool_result.status != "success":
                    continue
                raw_output = (
                    thaw_json_value(tool_result.output)
                    if tool_result.output is not None
                    else None
                )
                if not isinstance(raw_output, Mapping):
                    continue
                raw_group = raw_output.get("proposal_group") or raw_output.get(
                    "proposal"
                )
                if not isinstance(raw_group, Mapping):
                    continue
                raw_group_id = raw_group.get("group_id")
                if isinstance(raw_group_id, str) and raw_group_id.strip():
                    phase_proposal_group_ids.append(raw_group_id.strip())

            phase_state: dict[str, Any] = {
                "status": GraphRunStatus.RUNNING,
                "current_phase": phase,
                "phase_history": [phase],
                "events": events,
                "sequence": sequence,
                "context": freeze_json_object(merged_context),
                "provenance": collected_provenance,
                "artifacts": collected_artifacts,
                "proposal_group_ids": phase_proposal_group_ids,
                "draft_markdown": (
                    result.draft_markdown
                    if result.draft_markdown is not None
                    else state["draft_markdown"]
                ),
                "draft_visibility": (
                    result.draft_visibility
                    if result.draft_visibility is not None
                    else state["draft_visibility"]
                ),
                "attribution_snapshot": (
                    result.attribution_snapshot
                    if result.attribution_snapshot is not None
                    else state["attribution_snapshot"]
                ),
                "attributed_answer": (
                    result.attributed_answer
                    if result.attributed_answer is not None
                    else state["attributed_answer"]
                ),
                "usage": result.usage if result.usage is not None else state["usage"],
                "duration_ms": state["duration_ms"],
            }
            if result.rollout_response_items is not None:
                phase_state["rollout_response_items"] = [
                    thaw_json_object(item)
                    for item in result.rollout_response_items
                ]
            if result.final_response_identity is not None:
                phase_state["final_response_identity"] = thaw_json_object(
                    result.final_response_identity
                )
            return phase_state
        except Exception as exc:
            phase_error = self._build_phase_error(phase, exc)
            events.append(
                PhaseEvent(
                    run_id=request.run_id,
                    sequence=sequence,
                    node=phase.value,
                    phase=phase.value,
                    status=GraphPhaseStatus.FAILED.value,
                    message=phase_error.message,
                    metadata=self._error_metadata(phase_error, exc),
                )
            )
            sequence += 1
            return {
                "status": GraphRunStatus.FAILED,
                "current_phase": phase,
                "phase_history": [phase],
                "events": events,
                "sequence": sequence,
                "error": phase_error,
                "output": None,
            }

    @staticmethod
    def _unique_by(items: Sequence[_T], *, key: Any) -> tuple[_T, ...]:
        seen: set[str] = set()
        ordered: list[_T] = []
        for item in items:
            item_key = key(item)
            if item_key in seen:
                continue
            seen.add(item_key)
            ordered.append(item)
        return tuple(ordered)

    @staticmethod
    def _route_after_phase(next_node: str):
        def _route(state: RuntimeGraphState) -> str:
            if state["status"] == GraphRunStatus.FAILED:
                return "finalize_failure"
            return next_node

        return _route

    @staticmethod
    def _build_phase_error(phase: GraphPhase, exc: Exception) -> RunError:
        message = str(exc).strip() or f"{phase.value} phase failed"
        return RunError(
            code=f"{phase.name}_FAILED",
            message=message,
            retryable=False,
            details={
                "phase": phase.value,
                "exception_type": exc.__class__.__name__,
            },
        )

    @staticmethod
    def _error_metadata(error: RunError, exc: Exception) -> dict[str, Any]:
        return {
            "error_code": error.code or "GRAPH_RUNTIME_FAILED",
            "retryable": error.retryable,
            "exception_type": exc.__class__.__name__,
        }


__all__ = [
    "GraphNodeServices",
    "LangGraphApp",
]
