from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseTextDelta,
)
from vestry.runtime import (
    AnswerPayload,
    ArtifactPayload,
    TokenUsage,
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
        return GraphNodeResult(
            message="Prepared retrieval-first execution plan.",
            state_updates={
                "plan": {
                    "strategy": "retrieval_first",
                    "steps": ["retrieval", "synthesis", "verification"],
                    "provider": context.provider.name.value,
                    "model": context.provider.model,
                }
            },
        )


class ToolExecutionNodeService:
    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        retrieval_state = _retrieval_state_from_context(context)
        selected_items = retrieval_state.selected_item_count if retrieval_state is not None else 0
        sources = (
            list(retrieval_state.selected_context.sources)
            if retrieval_state is not None
            else []
        )
        provenance = tuple(context.provenance)
        preflight_output = {
            "selected_context_items": selected_items,
            "sources": sources,
        }
        summary = (
            "Prepared retrieved context for synthesis."
            if selected_items > 0
            else "Prepared empty context for synthesis."
        )

        artifact = ArtifactPayload(
            artifact_id="selected_context_summary",
            kind="json",
            title="Selected Context Summary",
            mime_type="application/json",
            data=preflight_output,
            provenance_ids=tuple(record.provenance_id for record in provenance),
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
            tool_calls=(
                ToolCallRecord(
                    call_id="context_preflight",
                    tool_name="context_preflight",
                    arguments={"selected_context_items": selected_items},
                ),
            ),
            tool_results=(
                ToolResultRecord(
                    call_id="context_preflight",
                    tool_name="context_preflight",
                    status="success",
                    summary=summary,
                    output=preflight_output,
                    provenance=provenance,
                ),
            ),
            artifacts=(artifact,),
        )


class SynthesisNodeService:
    def __init__(
        self,
        *,
        temperature: float = 0.2,
        max_output_tokens: int = 1200,
    ) -> None:
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens

    async def __call__(self, context: GraphNodeContext) -> GraphNodeResult:
        prompt = self._build_prompt(context)
        stream = await context.provider.client.create(
            model=context.provider.model,
            input=[
                {
                    "role": "system",
                    "content": (
                        "You are Vestry, an AI personal finance copilot. "
                        "Answer conservatively in concise markdown. "
                        "Use retrieved context when available. "
                        "If specific user data is unavailable, say what is missing. "
                        "Do not claim verification that did not happen."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            stream=True,
            temperature=self._temperature,
            max_output_tokens=self._max_output_tokens,
        )

        answer_chunks: list[str] = []
        usage: TokenUsage | None = None

        async for item in stream:
            if isinstance(item, ResponseTextDelta) and item.text:
                answer_chunks.append(item.text)
                continue
            if isinstance(item, ResponseCompleted):
                usage = TokenUsage(**item.usage)

        answer_text = "".join(answer_chunks).strip()
        if answer_text == "":
            raise ValueError("Synthesis completed without emitting answer text")

        return GraphNodeResult(
            message="Synthesized final answer.",
            answer_chunks=tuple(answer_chunks),
            final_answer=AnswerPayload(format="markdown", text=answer_text),
            usage=usage,
        )

    def _build_prompt(self, context: GraphNodeContext) -> str:
        return (
            f"User question:\n{context.request.query}\n\n"
            f"Retrieved context:\n{_format_selected_context(context)}\n\n"
            "Response instructions:\n"
            "- Start with a direct answer.\n"
            "- Use markdown paragraphs or short bullets only when they help.\n"
            "- If the retrieved context is limited, say so explicitly.\n"
            "- Avoid fabricated numbers, citations, or verification claims.\n"
        )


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
) -> GraphNodeServices:
    return GraphNodeServices(
        planning=PlanningNodeService(),
        retrieval=retrieval_service,
        tool_execution=ToolExecutionNodeService(),
        synthesis=SynthesisNodeService(),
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
