from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from typing import Any

from langgraph.config import get_stream_writer

from vestry.application.services.facts import FactCollector
from vestry.orchestrator.citation_normalizer import CitationNormalizer
from vestry.orchestrator.responses_loop import (
    ResponsesAgentLoop,
    RuntimeCompleted,
    RuntimeReasoning,
    RuntimeSource,
    RuntimeTextDelta,
    RuntimeToolEnd,
    RuntimeToolPermissionRequest,
    RuntimeToolPermissionResolved,
    RuntimeToolStart,
)
from vestry.orchestrator.responses_loop import (
    RuntimeReasoningDelta as LoopReasoningDelta,
)
from vestry.orchestrator.tool_display import (
    build_tool_call_display,
    build_tool_permission_request_display,
    build_tool_permission_resolved_display,
    build_tool_result_display,
)
from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
from vestry.orchestrator.tool_result_store import FileToolResultStore
from vestry.infrastructure.rag.memory import MemoryService
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime.skills.catalog_formatter import (
    format_skill_catalog_markdown,
    skill_runtime_section as build_skill_runtime_section,
)
from vestry.runtime.skills.preferences import load_user_skill_preferences
from vestry.runtime.skills.registry import get_skill_registry
from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    EvidenceRecord,
    ProvenanceRecord,
    ReasoningDeltaEvent,
    ReasoningEvent,
    TokenUsage,
    ToolCallEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
    VerificationIssue,
)
_RAW_REF_MARKER_RE = re.compile(r"\s*\[ref:[A-Za-z0-9_:-]+\]")


def _finalize_answer_text(answer_text: str, *, known_fact_ids: set[str]) -> str:
    second_pass = CitationNormalizer(known_fact_ids)
    normalized = second_pass.feed(answer_text) + second_pass.flush()
    sanitized = _RAW_REF_MARKER_RE.sub("", normalized)
    sanitized = re.sub(r"\s+([,.;:!?])", r"\1", sanitized)
    sanitized = re.sub(r" {2,}", " ", sanitized).strip()
    return sanitized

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


_FACT_SOURCE_VALUES = {"quant", "calc", "scout"}
_FACT_KIND_VALUES = {"metric", "price", "ratio", "cashflow", "simulation", "derived"}
_FACT_SCOPE_VALUES = {"user_financial", "external_market", "derived"}


def _normalized_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _resolve_tool_def(tool_registry: Any, tool_name: str):
    getter = getattr(tool_registry, "get_tool_def", None)
    if not callable(getter):
        return None
    return getter(tool_name)


def _tool_result_status(output: Any) -> str:
    if isinstance(output, Mapping):
        if output.get("error") is True:
            return "error"
        if output.get("kind") in {"tool_error", "tool_cancelled", "tool_timeout"}:
            return "error"
    return "success"


def _string_list(value: Any) -> list[str] | None:
    if not isinstance(value, list | tuple):
        return None
    normalized = [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return normalized or None


def _fact_source(value: Any) -> str | None:
    normalized = _normalized_string(value)
    return normalized if normalized in _FACT_SOURCE_VALUES else None


def _fact_kind(value: Any) -> str | None:
    normalized = _normalized_string(value)
    return normalized if normalized in _FACT_KIND_VALUES else None


def _fact_scope(value: Any) -> str | None:
    normalized = _normalized_string(value)
    return normalized if normalized in _FACT_SCOPE_VALUES else None


def _evidence_kind_from_fact_kind(fact_kind: str | None) -> str:
    if fact_kind in {"ratio", "cashflow", "simulation", "derived"}:
        return "calculation"
    return "metric"


def _provenance_source_kind_for_fact(
    *,
    fact_source: str | None,
    fact_kind: str | None,
    tool_name: str | None,
) -> str:
    if fact_source == "quant":
        return "ledger"
    if fact_source == "calc":
        return "derived"
    if fact_source == "scout":
        if fact_kind == "price" or (tool_name or "").startswith("market_"):
            return "market"
        return "web"
    if fact_kind == "price" or (tool_name or "").startswith("market_"):
        return "market"
    return "tool"


def _fallback_fact_uri(
    *,
    source_kind: str,
    tool_name: str | None,
    record_id: str,
) -> str:
    tool_segment = (tool_name or "fact").strip() or "fact"
    return f"{source_kind}://{tool_segment}/{record_id}"


def _build_fact_provenance(
    *,
    record_id: str,
    label: str,
    summary_text: str,
    fact_source: str | None,
    fact_kind: str | None,
    tool_name: str | None,
    url: str | None,
    field_path: str | None,
    api_endpoint: str | None,
) -> ProvenanceRecord:
    source_kind = _provenance_source_kind_for_fact(
        fact_source=fact_source,
        fact_kind=fact_kind,
        tool_name=tool_name,
    )
    locator_uri = (
        url
        or (api_endpoint if api_endpoint and "://" in api_endpoint else None)
        or _fallback_fact_uri(
            source_kind=source_kind,
            tool_name=tool_name,
            record_id=record_id,
        )
    )
    return ProvenanceRecord(
        provenance_id=f"fact:{record_id}",
        source_kind=source_kind,
        title=label or tool_name or record_id,
        snippet=summary_text or None,
        locator={
            "uri": locator_uri,
            "path": field_path,
            "record_key": record_id,
        },
        metadata={
            key: value
            for key, value in {
                "tool_name": tool_name,
                "api_endpoint": api_endpoint,
                "source": fact_source,
                "fact_kind": fact_kind,
            }.items()
            if value is not None
        },
    )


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
        bookkeeping_schema_provider: Callable[[], Awaitable[list[str]]] | None = None,
        memory_service: MemoryService | None = None,
        tool_permission_store: InMemoryToolPermissionStore | None = None,
        tool_result_store: FileToolResultStore | None = None,
        temperature: float = 0.2,
        max_output_tokens: int = 4096,
        parallel_tool_calls: bool | None = None,
    ) -> None:
        self._tool_registry = tool_registry
        self._system_prompt_builder = system_prompt_builder
        self._bookkeeping_schema_provider = bookkeeping_schema_provider
        self._memory_service = memory_service
        self._tool_permission_store = tool_permission_store
        self._tool_result_store = tool_result_store
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._parallel_tool_calls = parallel_tool_calls

    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        writer = get_stream_writer()
        run_id = context.request.run_id
        phase_node = "synthesis"

        retrieved_context = _format_selected_context(context)
        bookkeeping_schema: list[str] | None = None
        if self._bookkeeping_schema_provider is not None:
            bookkeeping_schema = await self._bookkeeping_schema_provider()
        system_prompt = await self._build_system_prompt(
            context,
            retrieved_context,
            account_schema=bookkeeping_schema,
        )

        fact_collector = FactCollector(id_prefix="q", pad_width=3)
        runtime_handlers = build_runtime_tool_handlers(
            custom_tool_handlers=self._tool_registry.custom_tool_handlers,
            fact_collector=fact_collector,
        )
        raw_tool_runtime_state = thaw_json_object(context.context).get("tool_runtime_state")
        if not isinstance(raw_tool_runtime_state, dict):
            request_metadata = thaw_json_object(context.request.metadata)
            metadata_tool_runtime_state = request_metadata.get("tool_runtime_state")
            raw_tool_runtime_state = (
                metadata_tool_runtime_state
                if isinstance(metadata_tool_runtime_state, dict)
                else None
            )
        tool_runtime_state = ToolRuntimeState.from_dict(
            raw_tool_runtime_state if isinstance(raw_tool_runtime_state, dict) else None
        )
        loaded_tool_names = [
            str(tool.get("name"))
            for tool in self._tool_registry.tools
            if isinstance(tool, dict) and isinstance(tool.get("name"), str)
        ]
        loop = ResponsesAgentLoop(
            client=context.provider.client,
            tool_registry=self._tool_registry,
            custom_tool_handlers=runtime_handlers,
            tool_permission_store=self._tool_permission_store,
            tool_result_store=self._tool_result_store,
            tool_runtime_state=tool_runtime_state,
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
            "parallel_tool_calls": self._parallel_tool_calls,
        }
        if context.provider.capabilities.supports_reasoning_encryption:
            loop_kwargs["include"] = ["reasoning.encrypted_content"]
        metadata = {
            key: value
            for key, value in thaw_json_object(context.request.metadata).items()
            if isinstance(value, str)
        }
        metadata.setdefault("surface", "chat")
        metadata["provider"] = context.provider.name.value
        loop_kwargs["metadata"] = metadata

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
                    writer(ReasoningDeltaEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node=phase_node,
                        delta=event.text,
                    ))
                    sequence += 1
                    continue

                if isinstance(event, RuntimeReasoning):
                    # Suppress bootstrap turns where the provider emits a
                    # zero-token reasoning sentinel before actual generation
                    # begins; these carry no content and would create empty
                    # rows in the UI.
                    if event.reasoning_tokens == 0:
                        continue
                    writer(ReasoningEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node=phase_node,
                        reasoning_tokens=event.reasoning_tokens,
                    ))
                    sequence += 1
                    continue

                if isinstance(event, RuntimeToolStart):
                    tool_def = _resolve_tool_def(self._tool_registry, event.tool_name)
                    call_event = ToolCallEvent(
                        run_id=run_id,
                        sequence=sequence,
                        node=phase_node,
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                        arguments=event.arguments,
                        display=build_tool_call_display(
                            tool_def,
                            tool_name=event.tool_name,
                            arguments=event.arguments,
                        ),
                    )
                    tool_calls.append(ToolCallRecord(
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                    ))
                    writer(call_event)
                    sequence += 1
                    continue

                if isinstance(event, RuntimeToolPermissionRequest):
                    tool_def = _resolve_tool_def(self._tool_registry, event.tool_name)
                    writer(
                        ToolPermissionRequestEvent(
                            run_id=run_id,
                            sequence=sequence,
                            node=phase_node,
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            arguments=event.arguments,
                            reason=event.reason,
                            matched_rule=event.matched_rule,
                            display=build_tool_permission_request_display(
                                tool_def,
                                tool_name=event.tool_name,
                                arguments=event.arguments,
                                reason=event.reason,
                            ),
                        )
                    )
                    sequence += 1
                    continue

                if isinstance(event, RuntimeToolPermissionResolved):
                    tool_def = _resolve_tool_def(self._tool_registry, event.tool_name)
                    writer(
                        ToolPermissionResolvedEvent(
                            run_id=run_id,
                            sequence=sequence,
                            node=phase_node,
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            decision=event.decision,
                            reason=event.reason,
                            matched_rule=event.matched_rule,
                            display=build_tool_permission_resolved_display(
                                tool_def,
                                tool_name=event.tool_name,
                                decision=event.decision,
                                reason=event.reason,
                            ),
                        )
                    )
                    sequence += 1
                    continue

                if isinstance(event, RuntimeToolEnd):
                    tool_def = _resolve_tool_def(self._tool_registry, event.tool_name)
                    result_status = _tool_result_status(event.output)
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
                        label = str(fact.get("label", fact.get("tool_name", event.tool_name)))
                        display_value = fact.get("display_value", "")
                        summary_text = _normalized_string(fact.get("summary")) or str(
                            display_value
                        )
                        numeric_value = fact.get("numeric_value")
                        value: Any = numeric_value if numeric_value is not None else display_value
                        tool_name = _normalized_string(fact.get("tool_name")) or event.tool_name
                        url = _normalized_string(fact.get("url"))
                        field_path = _normalized_string(fact.get("field_path"))
                        api_endpoint = _normalized_string(fact.get("api_endpoint"))
                        fact_source = _fact_source(fact.get("source"))
                        fact_kind = _fact_kind(fact.get("kind"))
                        fact_scope = _fact_scope(fact.get("fact_scope"))
                        provenance = _build_fact_provenance(
                            record_id=str(record_id),
                            label=label,
                            summary_text=summary_text,
                            fact_source=fact_source,
                            fact_kind=fact_kind,
                            tool_name=tool_name,
                            url=url,
                            field_path=field_path,
                            api_endpoint=api_endpoint,
                        )
                        provenance_records.append(provenance)

                        evidence_records.append(EvidenceRecord(
                            record_id=str(record_id),
                            kind=_evidence_kind_from_fact_kind(fact_kind),
                            label=label,
                            summary=summary_text or label,
                            value=value,
                            confidence=fact.get("confidence"),
                            provenance_ids=(provenance.provenance_id,),
                            metadata={
                                k: v for k, v in {
                                    "tool_name": tool_name,
                                    "display_value": str(display_value) if display_value else None,
                                    "unit": fact.get("unit"),
                                    "currency": fact.get("currency"),
                                    "query_timestamp": _normalized_string(
                                        fact.get("query_timestamp")
                                    ),
                                    "api_endpoint": api_endpoint,
                                    "field_path": field_path,
                                    "raw_fields": _string_list(fact.get("raw_fields")),
                                    "url": url,
                                    "calculation_method": _normalized_string(
                                        fact.get("calculation_method")
                                    ),
                                    "source": fact_source,
                                    "fact_kind": fact_kind,
                                    "fact_scope": fact_scope,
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
                        status=result_status,
                        summary=event.summary,
                        output=event.output,
                        provenance=tuple(provenance_records),
                        evidence=tuple(evidence_records),
                        artifacts=(),
                        duration_ms=event.duration_ms,
                        display=build_tool_result_display(
                            tool_def,
                            tool_name=event.tool_name,
                            summary=event.summary,
                            output=event.output,
                            status=result_status,
                        ),
                    )
                    tool_results.append(ToolResultRecord(
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                        status=result_status,
                        summary=event.summary,
                        output=event.output,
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
            with suppress(RuntimeError):
                await gen.aclose()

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
        answer_text = _finalize_answer_text(
            answer_text,
            known_fact_ids=known_fact_ids,
        )

        state_updates = (
            {"tool_runtime_state": tool_runtime_state.to_dict()}
            if tool_runtime_state.has_persisted_state
            else {}
        )
        return GraphNodeResult(
            message="Synthesized final answer with agentic tool loop.",
            state_updates=state_updates,
            answer_chunks=tuple(answer_chunks),
            collected_facts=tuple(fact_collector.get_facts()),
            final_answer=AnswerPayload(format="markdown", text=answer_text),
            usage=usage,
            tool_calls=tuple(tool_calls),
            tool_results=tuple(tool_results),
            evidence=tuple(collected_evidence),
            provenance=tuple(collected_provenance),
        )

    async def _build_system_prompt(
        self,
        context: GraphNodeContext,
        _retrieved_context: str,
        *,
        account_schema: list[str] | None = None,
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

        request_meta = thaw_json_object(context.request.metadata)
        actor_raw = request_meta.get("actor")
        actor = str(actor_raw).strip() if isinstance(actor_raw, str) else ""
        prefs = await load_user_skill_preferences(self._memory_service, actor=actor)
        activation_ctx = {
            "current_route": request_meta.get("current_route"),
            "active_ledger_id": request_meta.get("active_ledger_id"),
            "actor_role": request_meta.get("actor_role"),
        }
        catalog_md = format_skill_catalog_markdown(
            get_skill_registry(),
            prefs,
            context_window_tokens=None,
            activation_ctx=activation_ctx,
        )
        skill_block = build_skill_runtime_section(catalog_markdown=catalog_md)

        return self._system_prompt_builder(
            memory_context=memory_text,
            cfo_knowledge=cfo_text,
            success_case_section=success_text,
            account_schema=account_schema,
            skill_runtime_section=skill_block,
        )

class VerificationNodeService:
    def __init__(self, *, guardian_agent: Any) -> None:
        self._guardian_agent = guardian_agent

    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        retrieval_state = _retrieval_state_from_context(context)
        selected_items = retrieval_state.selected_item_count if retrieval_state is not None else 0
        answer_text = (
            context.final_answer.text
            if context.final_answer is not None
            else "".join(context.answer_chunks)
        ).strip()

        if answer_text == "":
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

        if not context.collected_facts:
            issues = (
                VerificationIssue(
                    severity="warning",
                    message="No collected facts were available for deterministic verification.",
                ),
            )
            return GraphNodeResult(
                verification=VerificationRecord(
                    status="flagged",
                    summary=(
                        "No fact rows were available for deterministic verification; "
                        f"answer was synthesized from {selected_items} retrieved context items."
                    ),
                    issues=issues,
                )
            )

        verification_map = await self._guardian_agent.verify_facts(
            answer_text,
            context.collected_facts,
        )
        claims = tuple(verification_map.claims)
        issues = tuple(verification_map.issues)
        if any(issue.severity == "error" for issue in issues):
            status = "failed" if not claims else "flagged"
        elif issues or not claims:
            status = "flagged"
        else:
            status = "passed"

        if issues:
            summary = (
                f"Verified {len(claims)} fact-backed claim(s) with {len(issues)} issue(s) "
                f"across {len(context.collected_facts)} collected fact row(s)."
            )
        else:
            summary = (
                f"Verified {len(claims)} fact-backed claim(s) against "
                f"{len(context.collected_facts)} collected fact row(s)."
            )

        return GraphNodeResult(
            verified_claims=claims,
            verification=VerificationRecord(
                status=status,
                summary=summary,
                claims=claims,
                issues=issues,
            )
        )


def build_production_node_services(
    *,
    retrieval_service: LangGraphRetrievalService,
    tool_registry: ResponseToolRegistry,
    system_prompt_builder: Any,
    bookkeeping_schema_provider: Callable[[], Awaitable[list[str]]] | None = None,
    memory_service: MemoryService | None = None,
    guardian_agent: Any,
    tool_permission_store: InMemoryToolPermissionStore | None = None,
    tool_result_store: FileToolResultStore | None = None,
    parallel_tool_calls: bool | None = None,
) -> GraphNodeServices:
    return GraphNodeServices(
        planning=PlanningNodeService(),
        retrieval=retrieval_service,
        tool_execution=ToolExecutionNodeService(),
        synthesis=SynthesisNodeService(
            tool_registry=tool_registry,
            system_prompt_builder=system_prompt_builder,
            bookkeeping_schema_provider=bookkeeping_schema_provider,
            memory_service=memory_service,
            tool_permission_store=tool_permission_store,
            tool_result_store=tool_result_store,
            parallel_tool_calls=parallel_tool_calls,
        ),
        verification=VerificationNodeService(guardian_agent=guardian_agent),
    )


__all__ = [
    "AvailableSourceRetrievalQueryRewriter",
    "PlanningNodeService",
    "SynthesisNodeService",
    "ToolExecutionNodeService",
    "VerificationNodeService",
    "build_production_node_services",
]
