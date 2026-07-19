from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from langgraph.graph import END, START, StateGraph

from vestry.logging import get_logger
from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    ArtifactEvent,
    EvidencePayload,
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
)
from vestry.runtime.answer_parts import (
    analysis_parts_from_markdown,
    validate_proposal_anchor_invariants,
)
from vestry.runtime.turn_context import RuntimeTurnContext

from .providers.base import ProviderRegistry
from .skill_discovery import start_skill_discovery
from .state import (
    RuntimeGraphState,
    build_initial_state,
    build_node_context,
    state_to_result,
)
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


@dataclass(frozen=True, slots=True)
class GraphNodeServices:
    planning: GraphNodeService
    retrieval: GraphNodeService
    tool_execution: GraphNodeService
    synthesis: GraphNodeService
    verification: GraphNodeService
    ai_critic: GraphNodeService | None = None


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

        ai_critic_enabled = self._node_services.ai_critic is not None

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
        if ai_critic_enabled:
            graph.add_node(
                GraphPhase.AI_CRITIC.value,
                self._ai_critic_node,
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

        if ai_critic_enabled:
            graph.add_conditional_edges(
                GraphPhase.VERIFICATION.value,
                self._route_after_verification(),
            )
            graph.add_conditional_edges(
                GraphPhase.AI_CRITIC.value,
                self._route_after_critic(),
            )
        else:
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
                    start_skill_discovery(
                        run_id=request.run_id,
                        query=request.query,
                        provider_registry=self._provider_registry,
                        activation_ctx=turn_context.skill_activation_context(),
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

    async def _ai_critic_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        ai_critic_service = self._node_services.ai_critic
        if ai_critic_service is None:
            # Defensive: route should not have placed us here.
            return {
                "status": GraphRunStatus.RUNNING,
                "current_phase": GraphPhase.AI_CRITIC,
                "phase_history": [GraphPhase.AI_CRITIC],
                "events": [],
                "sequence": state["sequence"],
            }
        return await self._execute_phase(
            state,
            phase=GraphPhase.AI_CRITIC,
            service=ai_critic_service,
        )

    async def _finalize_node(self, state: RuntimeGraphState) -> dict[str, Any]:
        request = state["request"]
        sequence = state["sequence"]
        try:
            pending_chunks = list(state.get("pending_answer_chunks") or ())
            answer = state["final_answer"]
            if answer is None:
                answer_text = "".join(pending_chunks) or "".join(state["answer_chunks"])
                if answer_text.strip():
                    answer = AnswerPayload(format="markdown", text=answer_text)
                else:
                    raise ValueError(
                        "LangGraph synthesis phase must provide a final answer "
                        "or answer chunks"
                    )

            provenance = self._unique_by(
                state["provenance"],
                key=lambda record: record.provenance_id,
            )
            evidence = self._unique_by(
                state["evidence"],
                key=lambda record: record.record_id,
            )
            artifacts = self._unique_by(
                state["artifacts"],
                key=lambda artifact: artifact.artifact_id,
            )

            parts = analysis_parts_from_markdown(answer.text)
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
            validate_proposal_anchor_invariants(
                parts,
                expected_group_ids=proposal_group_ids,
            )

            output = RunOutput(
                answer=answer,
                parts=parts,
                evidence=EvidencePayload(
                    records=evidence,
                    provenance=provenance,
                ),
                artifacts=artifacts,
                usage=state["usage"],
                duration_ms=max(
                    0,
                    int((time.perf_counter() - state["started_at_monotonic"]) * 1000),
                ),
                provider_model=state["provider"].model,
            )

            events: list[Any] = []
            if pending_chunks:
                answer_format = answer.format if answer is not None else "markdown"
                for chunk in pending_chunks:
                    events.append(
                        AnswerDeltaEvent(
                            run_id=request.run_id,
                            sequence=sequence,
                            node=GraphPhase.SYNTHESIS.value,
                            format=answer_format,
                            delta=chunk,
                            visibility=answer.visibility,
                        )
                    )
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
                "final_answer": answer,
                "output": output,
                "pending_answer_chunks": [],
            }
        except Exception as exc:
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
        failed_event = RunFailedEvent(
            run_id=request.run_id,
            sequence=sequence,
            node=current_phase.value if current_phase is not None else None,
            error=error,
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

        try:
            result = await service(build_node_context(state, phase=phase))
            collected_provenance = list(result.provenance)
            collected_evidence = list(result.evidence)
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
                            provenance=tool_result.provenance,
                            evidence=tool_result.evidence,
                            artifacts=tool_result.artifacts,
                            duration_ms=tool_result.duration_ms,
                        )
                    )
                    sequence += 1

            for tool_result in result.tool_results:
                collected_provenance.extend(tool_result.provenance)
                collected_evidence.extend(tool_result.evidence)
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
                        provenance=result.verification.provenance,
                        claims=result.verification.claims,
                        issues=result.verification.issues,
                        evidence=result.verification.evidence,
                    )
                )
                sequence += 1
                collected_provenance.extend(result.verification.provenance)
                collected_evidence.extend(result.verification.evidence)

            if result.artifacts:
                artifact_provenance = self._unique_by(
                    [*state["provenance"], *collected_provenance],
                    key=lambda record: record.provenance_id,
                )
                for artifact in result.artifacts:
                    events.append(
                        ArtifactEvent(
                            run_id=request.run_id,
                            sequence=sequence,
                            node=phase.value,
                            provenance=artifact_provenance,
                            artifact=artifact,
                        )
                    )
                    sequence += 1

            if phase != GraphPhase.SYNTHESIS and result.answer_chunks:
                answer_format = (
                    result.final_answer.format
                    if result.final_answer is not None
                    else (
                        state["final_answer"].format
                        if state["final_answer"] is not None
                        else "markdown"
                    )
                )
                for chunk in result.answer_chunks:
                    events.append(
                        AnswerDeltaEvent(
                            run_id=request.run_id,
                            sequence=sequence,
                            node=phase.value,
                            format=answer_format,
                            delta=chunk,
                            visibility=(
                                result.final_answer.visibility
                                if result.final_answer is not None
                                else (
                                    state["final_answer"].visibility
                                    if state["final_answer"] is not None
                                    else "user"
                                )
                            ),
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
            phase_verified_claims = self._unique_by(
                [
                    *result.verified_claims,
                    *(
                        result.verification.claims
                        if result.verification is not None
                        else ()
                    ),
                ],
                key=lambda claim: claim.fact_id,
            )
            merged_collected_facts = self._unique_by(
                [*state["collected_facts"], *result.collected_facts],
                key=lambda fact: fact.id,
            )
            merged_verified_claims = self._unique_by(
                [*state["verified_claims"], *phase_verified_claims],
                key=lambda claim: claim.fact_id,
            )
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
                "evidence": collected_evidence,
                "artifacts": collected_artifacts,
                "proposal_group_ids": phase_proposal_group_ids,
                "answer_chunks": list(result.answer_chunks),
                "collected_facts": list(merged_collected_facts),
                "verified_claims": list(merged_verified_claims),
                "final_answer": result.final_answer or state["final_answer"],
                "usage": result.usage if result.usage is not None else state["usage"],
                "duration_ms": state["duration_ms"],
            }
            if result.pending_answer_chunks is not None:
                phase_state["pending_answer_chunks"] = list(
                    result.pending_answer_chunks
                )
            if result.revise_count is not None:
                phase_state["revise_count"] = int(result.revise_count)
            if result.critic_feedback is not None:
                phase_state["critic_feedback"] = result.critic_feedback
            if result.critic_directive is not None:
                phase_state["critic_directive"] = thaw_json_object(
                    result.critic_directive
                )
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

    def _route_after_verification(self):
        """Skip the critic module entirely when it is disabled for this actor."""

        def _route(state: RuntimeGraphState) -> str:
            if state["status"] == GraphRunStatus.FAILED:
                return "finalize_failure"
            critic = self._node_services.ai_critic
            enabled_for_actor = getattr(critic, "enabled_for_current_actor", None)
            if callable(enabled_for_actor) and not enabled_for_actor():
                return "finalize"
            return GraphPhase.AI_CRITIC.value

        return _route

    def _route_after_critic(self):
        ai_critic_service = self._node_services.ai_critic
        max_revisions = (
            getattr(ai_critic_service, "max_revisions", 0)
            if ai_critic_service is not None
            else 0
        )

        def _route(state: RuntimeGraphState) -> str:
            if state["status"] == GraphRunStatus.FAILED:
                return "finalize_failure"
            directive = state.get("critic_directive") or {}
            should_revise = bool(directive.get("should_revise"))
            revise_count = int(state.get("revise_count", 0) or 0)
            if should_revise and revise_count <= max_revisions:
                return GraphPhase.SYNTHESIS.value
            return "finalize"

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
