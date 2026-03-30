from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from langgraph.config import get_stream_writer

from vestry.application.services.facts import FactCollector
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseTextDelta,
)
from vestry.orchestrator.citation_normalizer import CitationNormalizer
from vestry.orchestrator.responses_loop import (
    ResponsesAgentLoop,
    RuntimeCompleted,
    RuntimeEvent,
    RuntimeReasoning,
    RuntimeReasoningDelta as LoopReasoningDelta,
    RuntimeSource,
    RuntimeTextDelta,
    RuntimeToolEnd,
    RuntimeToolStart,
)
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    ArtifactPayload,
    EvidenceRecord,
    ProvenanceRecord,
    TokenUsage,
    ToolCallEvent,
    ToolResultEvent,
    VerificationIssue,
)

from .graph import GraphNodeServices
from .retrieval import LangGraphRetrievalService, RetrievalRequest, RetrievalState
from .types import (
    GraphNodeContext,
    GraphNodeResult,
    ToolCallRecord,
    ToolResultRecord,
    VerificationRecord,
    thaw_json_object,
)



def _truncate(value: str, *, limit: int) -> str:
    if len(value) <= limit:
        return value
    return f"{value[: limit - 3].rstrip()}..."


def _retrieval_state_from_context(context: GraphNodeContext) -> RetrievalState | None:
    raw = context.context.get("retrieval")
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        return None
    return RetrievalState.model_validate(thaw_json_object(raw))


def _format_selected_context(context: GraphNodeContext) -> str:
    retrieval_state = _retrieval_state_from_context(context)
    if retrieval_state is None or not retrieval_state.selected_context.items:
        return "No retrieved context is available for this run."

    lines: list[str] = []
    for index, item in enumerate(retrieval_state.selected_context.items, start=1):
        lines.append(f"{index}. [{item.source}/{item.item_kind}] {item.title}")
        if item.snippet:
            lines.append(f"   Snippet: {_truncate(item.snippet, limit=400)}")
        if item.content:
            lines.append(f"   Content: {_truncate(item.content, limit=1200)}")
    return "\n".join(lines)


class AvailableSourceRetrievalQueryRewriter:
    def __init__(
        self,
        *,
        memory_enabled: bool,
        knowledge_enabled: bool,
        success_cases_enabled: bool,
        domain_knowledge_enabled: bool,
    ) -> None:
        self._memory_enabled = memory_enabled
        self._knowledge_enabled = knowledge_enabled
        self._success_cases_enabled = success_cases_enabled
        self._domain_knowledge_enabled = domain_knowledge_enabled

    async def rewrite(
        self,
        request: RetrievalRequest,
        *,
        context: GraphNodeContext | None = None,
    ) -> RetrievalRequest:
        del context
        enabled_sources = request.enabled_sources.model_copy(
            update={
                "memory": request.enabled_sources.memory and self._memory_enabled,
                "knowledge": request.enabled_sources.knowledge and self._knowledge_enabled,
                "success_cases": (
                    request.enabled_sources.success_cases and self._success_cases_enabled
                ),
                "domain_knowledge": (
                    request.enabled_sources.domain_knowledge and self._domain_knowledge_enabled
                ),
            }
        )
        return request.model_copy(update={"enabled_sources": enabled_sources})


class PlanningNodeService:
    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        plan_steps = ["retrieval", "synthesis", "verification"]
        return GraphNodeResult(
            message="Prepared retrieval-first execution plan.",
            state_updates={
                "plan": {
                    "strategy": "retrieval_first",
                    "steps": plan_steps,
                    "provider": context.provider.name.value,
                    "model": context.provider.model,
                }
            },
        )


class ToolExecutionNodeService:
    """Pass-through node — real tool execution now happens inside SynthesisNodeService."""

    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        retrieval_state = _retrieval_state_from_context(context)
        selected_items = retrieval_state.selected_item_count if retrieval_state is not None else 0
        sources = (
            list(retrieval_state.selected_context.sources)
            if retrieval_state is not None
            else []
        )
        summary = (
            "Prepared retrieved context for agentic synthesis."
            if selected_items > 0
            else "Prepared empty context for agentic synthesis."
        )
        return GraphNodeResult(
            message=summary,
            state_updates={
                "tool_execution": {
                    "executed": True,
                    "tool_name": "context_preflight",
                    "selected_context_items": selected_items,
                    "sources": sources,
                }
            },
        )


class SynthesisNodeService:
    """Agentic synthesis node.

    Runs the full ResponsesAgentLoop with tool registry (Quant, Scout, market,
    proposals) and the Strategist system prompt.  Each intermediate event
    (reasoning, tool call/result, answer token) is pushed through the
    LangGraph StreamWriter for real-time SSE delivery.
    """

    def __init__(
        self,
        *,
        tool_registry: ResponseToolRegistry,
        system_prompt_builder: Any,
        temperature: float = 0.2,
        max_output_tokens: int = 4096,
    ) -> None:
        self._tool_registry = tool_registry
        self._system_prompt_builder = system_prompt_builder
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens

    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        writer = get_stream_writer()
        run_id = context.request.run_id
        phase_node = "synthesis"

        retrieval_state = _retrieval_state_from_context(context)
        retrieved_context = _format_selected_context(context)
        selected_item_count = (
            retrieval_state.selected_item_count if retrieval_state is not None else 0
        )

        system_prompt = self._build_system_prompt(context, retrieved_context)

        fact_collector = FactCollector(id_prefix="q", pad_width=3)
        runtime_handlers = self._build_runtime_handlers(fact_collector)
        loop = ResponsesAgentLoop(
            client=context.provider.client,
            custom_tool_handlers=runtime_handlers,
        )

        loop_kwargs: dict[str, Any] = {
            "model": context.provider.model,
            "input": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": context.request.query},
            ],
            "tools": self._tool_registry.tools,
            "temperature": self._temperature,
            "max_output_tokens": self._max_output_tokens,
        }
        if context.provider.capabilities.supports_reasoning_encryption:
            loop_kwargs["include"] = ["reasoning.encrypted_content"]
        if context.provider.capabilities.supports_request_metadata:
            loop_kwargs["metadata"] = {"surface": "chat"}

        answer_chunks: list[str] = []
        tool_calls: list[ToolCallRecord] = []
        tool_results: list[ToolResultRecord] = []
        collected_evidence: list[EvidenceRecord] = []
        collected_provenance: list[ProvenanceRecord] = []
        known_fact_ids: set[str] = set()
        normalizer = CitationNormalizer(())
        usage: TokenUsage | None = None
        sequence = context.events[-1].sequence + 1 if context.events else 0

        gen = loop.run(**loop_kwargs)
        loop_error: Exception | None = None
        try:
            async for event in gen:
                if isinstance(event, RuntimeTextDelta):
                    normalized = normalizer.feed(event.text)
                    if not normalized:
                        continue
                    answer_chunks.append(normalized)
                    delta_event = AnswerDeltaEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node=phase_node,
                        format="markdown",
                        delta=normalized,
                    )
                    writer(delta_event)
                    sequence += 1
                    continue

                if isinstance(event, LoopReasoningDelta):
                    continue

                if isinstance(event, RuntimeReasoning):
                    continue

                if isinstance(event, RuntimeToolStart):
                    call_event = ToolCallEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node=phase_node,
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                        arguments={},
                    )
                    tool_calls.append(ToolCallRecord(
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                    ))
                    writer(call_event)
                    sequence += 1
                    continue

                if isinstance(event, RuntimeToolEnd):
                    facts = event.facts or []
                    fresh_ids = {
                        str(fact.get("id"))
                        for fact in facts
                        if isinstance(fact, dict) and fact.get("id")
                    }
                    if fresh_ids:
                        known_fact_ids.update(fresh_ids)
                        normalizer.register_known_ids(fresh_ids)
                    evidence_records: list[EvidenceRecord] = []
                    provenance_records: list[ProvenanceRecord] = []

                    for fact in facts:
                        if not isinstance(fact, dict):
                            continue
                        record_id = fact.get("id") or str(uuid.uuid4())[:8]
                        label = fact.get("label", fact.get("tool_name", event.tool_name))
                        display_value = fact.get("display_value", "")
                        summary_text = fact.get("summary", str(display_value))
                        numeric_value = fact.get("numeric_value")
                        value: Any = numeric_value if numeric_value is not None else display_value

                        evidence_records.append(EvidenceRecord(
                            record_id=str(record_id),
                            kind="metric",
                            label=str(label),
                            summary=str(summary_text) or str(label),
                            value=value,
                            confidence=fact.get("confidence"),
                            provenance_ids=[],
                            metadata={
                                k: v for k, v in {
                                    "tool_name": event.tool_name,
                                    "display_value": str(display_value) if display_value else None,
                                    "unit": fact.get("unit"),
                                    "currency": fact.get("currency"),
                                    "group": fact.get("group"),
                                    "display_order": fact.get("display_order"),
                                }.items() if v is not None
                            },
                        ))

                    result_event = ToolResultEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node=phase_node,
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                        status="success",
                        summary=event.summary,
                        output=None,
                        provenance=tuple(provenance_records),
                        evidence=tuple(evidence_records),
                        artifacts=(),
                        duration_ms=event.duration_ms,
                    )
                    tool_results.append(ToolResultRecord(
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                        status="success",
                        summary=event.summary,
                        provenance=tuple(provenance_records),
                        evidence=tuple(evidence_records),
                        duration_ms=event.duration_ms,
                    ))
                    collected_evidence.extend(evidence_records)
                    collected_provenance.extend(provenance_records)
                    writer(result_event)
                    sequence += 1
                    continue

                if isinstance(event, RuntimeSource):
                    prov = ProvenanceRecord(
                        provenance_id=f"src-{uuid.uuid4().hex[:8]}",
                        source_kind="web",
                        title=event.title or event.url,
                        locator={"uri": event.url},
                    )
                    collected_provenance.append(prov)
                    continue

                if isinstance(event, RuntimeCompleted):
                    usage = TokenUsage(**event.usage)
                    continue
        except Exception as exc:
            loop_error = exc
        finally:
            try:
                await gen.aclose()
            except RuntimeError:
                pass

        if loop_error is not None:
            raise loop_error

        normalized_tail = normalizer.flush()
        if normalized_tail:
            answer_chunks.append(normalized_tail)
            writer(AnswerDeltaEvent(
                run_id=run_id,
                sequence=sequence,
                node=phase_node,
                format="markdown",
                delta=normalized_tail,
            ))
            sequence += 1

        answer_text = "".join(answer_chunks).strip()
        if answer_text == "":
            raise ValueError("Synthesis completed without emitting answer text")

        return GraphNodeResult(
            message="Synthesized final answer with agentic tool loop.",
            answer_chunks=tuple(answer_chunks),
            final_answer=AnswerPayload(format="markdown", text=answer_text),
            usage=usage,
            tool_calls=tuple(tool_calls),
            tool_results=tuple(tool_results),
            evidence=tuple(collected_evidence),
            provenance=tuple(collected_provenance),
        )

    def _build_system_prompt(
        self,
        context: GraphNodeContext,
        retrieved_context: str,
    ) -> str:
        retrieval_state = _retrieval_state_from_context(context)
        memory_text: str | None = None
        cfo_text: str | None = None
        success_text: str | None = None

        if retrieval_state is not None:
            for item in retrieval_state.selected_context.items:
                if item.source == "memory" and item.content:
                    if memory_text is None:
                        memory_text = item.content
                    else:
                        memory_text += "\n\n" + item.content
                elif item.source == "knowledge" and item.content:
                    if cfo_text is None:
                        cfo_text = item.content
                    else:
                        cfo_text += "\n\n" + item.content
                elif item.source == "success_cases" and item.content:
                    if success_text is None:
                        success_text = item.content
                    else:
                        success_text += "\n\n" + item.content

        return self._system_prompt_builder(
            memory_context=memory_text,
            cfo_knowledge=cfo_text,
            success_case_section=success_text,
        )

    def _build_runtime_handlers(
        self,
        fact_collector: FactCollector,
    ) -> dict[str, Any]:
        wrapped: dict[str, Any] = {}
        for tool_name, handler in self._tool_registry.custom_tool_handlers.items():

            async def _wrapped(
                arguments: dict[str, Any],
                *,
                _name: str = tool_name,
                _handler: Any = handler,
            ) -> dict[str, Any]:
                try:
                    output = await _handler(arguments)
                except Exception as exc:
                    return {
                        "error": True,
                        "error_type": exc.__class__.__name__,
                        "error_message": str(exc),
                        "summary": f"Tool '{_name}' failed: {exc.__class__.__name__}: {exc}",
                    }
                if not isinstance(output, dict):
                    return {"value": output}
                raw_facts = output.get("facts")
                if not isinstance(raw_facts, list) or not raw_facts:
                    return output
                materialized: list[dict[str, Any]] = []
                for raw_fact in raw_facts:
                    if not isinstance(raw_fact, dict):
                        continue
                    fact_payload = dict(raw_fact)
                    fact_payload.setdefault("tool_name", _name)
                    fact_row = fact_collector.add(**fact_payload)
                    materialized.append(fact_row.model_dump(mode="json"))
                enriched = dict(output)
                enriched["facts"] = materialized
                return enriched

            wrapped[tool_name] = _wrapped
        return wrapped


class VerificationNodeService:
    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        retrieval_state = _retrieval_state_from_context(context)
        selected_items = retrieval_state.selected_item_count if retrieval_state is not None else 0

        if context.final_answer is None and not context.answer_chunks:
            return GraphNodeResult(
                verification=VerificationRecord(
                    status="failed",
                    summary="No answer was available for verification.",
                    issues=(
                        VerificationIssue(
                            severity="error",
                            message="Synthesis did not produce answer text.",
                        ),
                    ),
                )
            )

        return GraphNodeResult(
            verification=VerificationRecord(
                status="flagged",
                summary=(
                    "Deterministic post-answer verification is not yet implemented; "
                    f"answer was synthesized from {selected_items} retrieved context items."
                ),
                issues=(
                    VerificationIssue(
                        severity="info",
                        message=(
                            "This LangGraph runtime path emits verification state, but it does not "
                            "yet perform deterministic numeric claim verification."
                        ),
                    ),
                ),
            )
        )


def build_production_node_services(
    *,
    retrieval_service: LangGraphRetrievalService,
    tool_registry: ResponseToolRegistry,
    system_prompt_builder: Any,
) -> GraphNodeServices:
    return GraphNodeServices(
        planning=PlanningNodeService(),
        retrieval=retrieval_service,
        tool_execution=ToolExecutionNodeService(),
        synthesis=SynthesisNodeService(
            tool_registry=tool_registry,
            system_prompt_builder=system_prompt_builder,
        ),
        verification=VerificationNodeService(),
    )


__all__ = [
    "AvailableSourceRetrievalQueryRewriter",
    "PlanningNodeService",
    "SynthesisNodeService",
    "ToolExecutionNodeService",
    "VerificationNodeService",
    "build_production_node_services",
]
