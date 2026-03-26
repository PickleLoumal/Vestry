"""
Pipeline Service (Responses-native unified analysis stream).
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from vestry.application.services.reference_parser import ReferenceStreamParser
from vestry.agents.quant.facts import extract_quant_facts  # backward-compatible test hook
from vestry.agents.scout.facts import extract_scout_facts  # backward-compatible test hook
from vestry.config import get_settings
from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.domain.interfaces import IGuardianAgent, IOrchestrator
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.logging import get_logger
from vestry.orchestrator.models import ToolCallRecord
from vestry.orchestrator.responses_loop import (
    RuntimeCompleted,
    RuntimeReasoning,
    RuntimeReasoningDelta,
    RuntimeSource,
    RuntimeTextDelta,
    RuntimeToolEnd,
    RuntimeToolStart,
)
from vestry.presentation.schemas.streaming import (
    FactRow,
    LogChunk,
    ResultChunk,
    SourceRow,
    SseApprovalPayload,
    SseDonePayload,
    SseErrorPayload,
    SseRefPayload,
    SseSourcePayload,
    SseTextPayload,
    SseThinkingPayload,
    SseToolEndPayload,
    SseToolStartPayload,
    TextStreamChunk,
    UsageSummary,
)

if TYPE_CHECKING:
    from vestry.infrastructure.rag import MemoryContext, MemoryService, RagStore
    from vestry.infrastructure.rag.digest import SessionDigestService
    from vestry.infrastructure.rag.entity_extractor import EntityExtractor

logger = get_logger(__name__)


class SseProtocolOrderError(ValueError):
    """Backward-compatible alias kept for callers importing the old symbol."""


def to_sse(event: str, payload: BaseModel | dict[str, Any]) -> str:
    """Serialize one SSE event with compact JSON on a single `data:` line."""
    if isinstance(payload, BaseModel):
        data = payload.model_dump(mode="json", exclude_none=True)
    else:
        data = payload
    line = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return f"event: {event}\ndata: {line}\n\n"


def build_done_event(
    *,
    response_id: str,
    parts: list[dict[str, Any]],
    facts: list[FactRow],
    sources: list[SourceRow],
    approvals: list[SseApprovalPayload],
    usage: dict[str, int],
    duration_ms: int,
    formulas: dict[str, str] | None = None,
    formula_fact_ids: dict[str, list[str]] | None = None,
    stream_version: str = "sse_v3",
    markdown_compat: str | None = None,
) -> SseDonePayload:
    return SseDonePayload(
        response_id=response_id,
        parts=list(parts),
        facts=list(facts),
        sources=list(sources),
        approvals=list(approvals),
        usage=UsageSummary.model_validate(usage),
        duration_ms=duration_ms,
        formulas=dict(formulas or {}),
        formula_fact_ids=dict(formula_fact_ids or {}),
        stream_version=stream_version,
        markdown_compat=markdown_compat,
    )


def _render_parts_markdown_compat(
    parts: list[dict[str, Any]],
    facts: list[FactRow],
) -> str:
    fact_map = {fact.id: fact for fact in facts}
    rendered: list[str] = []
    for part in parts:
        if part.get("type") == "text":
            text = part.get("text")
            if isinstance(text, str):
                rendered.append(text)
            continue

        if part.get("type") == "ref":
            fact_id = part.get("fact_id")
            if not isinstance(fact_id, str):
                continue
            fact = fact_map.get(fact_id)
            rendered.append(fact.display_value if fact else f"[{fact_id}]")

    return "".join(rendered).strip()


def _terminal_result_chunk_ndjson(
    markdown: str,
    *,
    source_urls: list[str] | None = None,
    facts: list[FactRow] | None = None,
    parts: list[dict[str, Any]] | None = None,
    sources: list[SourceRow] | None = None,
    approvals: list[SseApprovalPayload] | None = None,
    usage: dict[str, int] | None = None,
    duration_ms: int | None = None,
    stream_version: str = "ndjson_v2",
) -> str:
    return (
        ResultChunk(
            markdown=markdown,
            markdown_compat=markdown,
            source_urls=list(source_urls or []),
            references=[],
            facts=list(facts or []),
            parts=list(parts or []) if parts is not None else None,
            sources=list(sources or []),
            approvals=list(approvals or []),
            usage=UsageSummary.model_validate(usage or {}),
            duration_ms=duration_ms,
            stream_version=stream_version,
        ).model_dump_json(exclude_none=True)
        + "\n"
    )


def _coerce_health(payload: dict[str, Any]) -> DataHealthReport | None:
    health = payload.get("health")
    if not isinstance(health, dict):
        return None

    normalized = dict(health)
    status = normalized.get("status")
    if isinstance(status, str):
        normalized["status"] = DataHealthStatus(status)
    try:
        return DataHealthReport(**normalized)
    except Exception:
        return None


def _extract_formulas(payload: dict[str, Any]) -> dict[str, str]:
    report = payload.get("report")
    if not isinstance(report, dict):
        return {}

    risk_assessment = report.get("risk_assessment")
    if not isinstance(risk_assessment, dict):
        return {}

    formulas = risk_assessment.get("formulas")
    if not isinstance(formulas, dict):
        return {}

    return {k: v for k, v in formulas.items() if isinstance(k, str) and isinstance(v, str)}


def _extract_approval(payload: dict[str, Any]) -> SseApprovalPayload | None:
    proposal = payload.get("proposal")
    if not isinstance(proposal, dict):
        return None
    try:
        return SseApprovalPayload(
            proposal_id=str(proposal["proposal_id"]),
            action_type=str(proposal["action_type"]),
            summary=str(proposal["summary"]),
            details=(
                dict(proposal["details"])
                if isinstance(proposal.get("details"), dict)
                else {}
            ),
            impact=(
                dict(proposal["impact"])
                if isinstance(proposal.get("impact"), dict)
                else dict(proposal["impact_snapshot"])
                if isinstance(proposal.get("impact_snapshot"), dict)
                else None
            ),
        )
    except Exception:
        return None


class PipelineService:
    SUCCESS_CASE_CONFIDENCE_THRESHOLD = 0.8

    def __init__(
        self,
        orchestrator: IOrchestrator,
        guardian_agent: IGuardianAgent,
        memory_service: MemoryService | None = None,
        rag_store: RagStore | None = None,
        digest_service: SessionDigestService | None = None,
        entity_extractor: EntityExtractor | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._guardian = guardian_agent
        self._memory = memory_service
        self._rag_store = rag_store
        self._digest_service = digest_service
        self._entity_extractor = entity_extractor
        self._sql_repo = LedgerAnalyticsRepository()

    def _render_health_error(self, health: DataHealthReport) -> str:
        parts = [
            "## Data unavailable",
            "We could not access required data sources for this analysis.",
        ]
        if health.failed_sources:
            parts.append(f"Failed sources: {', '.join(health.failed_sources)}.")
        if health.user_action_required:
            parts.append(f"Action: {health.user_action_required}.")
        return "\n\n".join(parts)

    def _render_onboarding(self, health: DataHealthReport) -> str:
        parts = [
            "## No financial data yet",
            "Connect your accounts or import transactions to get started.",
        ]
        if health.user_action_required:
            parts.append(f"Action: {health.user_action_required}.")
        return "\n\n".join(parts)

    def _record_step(self, steps: list[dict[str, Any]], step_type: str, **payload: Any) -> None:
        steps.append({"type": step_type, **payload})

    async def _resolve_orchestrator_stream(
        self,
        *,
        query: str,
        account_schema: list[str],
        memory_context: MemoryContext | None,
        model: str,
    ) -> Any:
        stream_or_awaitable = self._orchestrator.run(
            query,
            account_schema=account_schema,
            memory_context=memory_context,
            model=model,
        )
        if hasattr(stream_or_awaitable, "__aiter__"):
            return stream_or_awaitable
        return await stream_or_awaitable

    async def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
        model: Literal["fast", "reasoning"] | None = None,
        transport: Literal["ndjson", "sse"] = "ndjson",
    ) -> AsyncGenerator[str, None]:
        start_time = time.perf_counter()
        thinking_steps: list[dict[str, Any]] = []
        thinking_start_ms = int(time.time() * 1000)

        if session_id is None:
            session_id = str(uuid.uuid4())

        if provider and provider != "xai":
            logger.warning(
                "pipeline_provider_override_ignored",
                requested_provider=provider,
                effective_provider="xai",
            )
        settings = get_settings()
        selected_model = settings.xai_model if model == "fast" else settings.xai_reasoning_model

        try:
            memory_context: MemoryContext | None = None
            if self._memory:
                try:
                    memory_context = await self._memory.retrieve_context(session_id, query)
                except Exception as mem_err:
                    logger.warning("memory_retrieval_failed", error=str(mem_err))

            account_schema = await self._sql_repo.get_expense_category_names()

            facts: list[FactRow] = []
            fact_ids: set[str] = set()
            parts: list[dict[str, Any]] = []
            source_rows: list[SourceRow] = []
            approval_rows: list[SseApprovalPayload] = []
            source_urls: list[str] = []
            formulas: dict[str, str] = {}
            formula_fact_ids: dict[str, list[str]] = {}
            tool_calls: list[ToolCallRecord] = []
            parser = ReferenceStreamParser(known_fact_ids=fact_ids)
            health: DataHealthReport | None = None
            response_id = ""
            usage = {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}

            orchestrator_stream = await self._resolve_orchestrator_stream(
                query=query,
                account_schema=account_schema,
                memory_context=memory_context,
                model=selected_model,
            )

            async for event in orchestrator_stream:
                if isinstance(event, RuntimeReasoningDelta):
                    if transport == "sse":
                        yield to_sse(
                            "thinking",
                            SseThinkingPayload(text=event.text),
                        )
                    continue

                if isinstance(event, RuntimeReasoning):
                    self._record_step(
                        thinking_steps,
                        "thinking",
                        reasoning_tokens=event.reasoning_tokens,
                    )
                    if transport == "sse":
                        yield to_sse(
                            "thinking",
                            SseThinkingPayload(reasoning_tokens=event.reasoning_tokens),
                        )
                    else:
                        yield LogChunk(
                            agent="orchestrator",
                            action=f"Reasoning ({event.reasoning_tokens} tokens)",
                            timestamp=time.time() * 1000,
                            elapsed_ms=int((time.perf_counter() - start_time) * 1000),
                            phase="synthesis",
                        ).model_dump_json(exclude_none=True) + "\n"
                    continue

                if isinstance(event, RuntimeToolStart):
                    self._record_step(
                        thinking_steps,
                        "tool_start",
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                        is_native=event.is_native,
                    )
                    if transport == "sse":
                        yield to_sse(
                            "tool_start",
                            SseToolStartPayload(
                                call_id=event.call_id,
                                tool_name=event.tool_name,
                                is_native=event.is_native,
                            ),
                        )
                    else:
                        yield LogChunk(
                            agent="orchestrator",
                            action=f"Running tool: {event.tool_name}",
                            timestamp=time.time() * 1000,
                            elapsed_ms=int((time.perf_counter() - start_time) * 1000),
                            phase="tools",
                            metadata={"call_id": event.call_id, "is_native": event.is_native},
                        ).model_dump_json(exclude_none=True) + "\n"
                    continue

                if isinstance(event, RuntimeToolEnd):
                    output = event.output if isinstance(event.output, dict) else None
                    tool_calls.append(
                        ToolCallRecord(
                            name=event.tool_name,
                            ok=True,
                            output=output,
                        )
                    )

                    evidence_rows: list[FactRow] = []
                    for raw_fact in event.facts or []:
                        fact = FactRow.model_validate(raw_fact)
                        facts.append(fact)
                        fact_ids.add(fact.id)
                        evidence_rows.append(fact)

                    if output:
                        formulas.update(_extract_formulas(output))
                        maybe_health = _coerce_health(output)
                        if maybe_health is not None:
                            health = maybe_health
                        approval = _extract_approval(output)
                        if approval is not None:
                            approval_rows.append(approval)

                    self._record_step(
                        thinking_steps,
                        "tool_end",
                        call_id=event.call_id,
                        tool_name=event.tool_name,
                        summary=event.summary,
                        duration_ms=event.duration_ms,
                        evidence=[fact.model_dump(mode="json") for fact in evidence_rows],
                    )
                    if transport == "sse":
                        yield to_sse(
                            "tool_end",
                            SseToolEndPayload(
                                call_id=event.call_id,
                                tool_name=event.tool_name,
                                summary=event.summary,
                                duration_ms=event.duration_ms,
                                evidence=evidence_rows or None,
                            ),
                        )
                        if output:
                            approval = _extract_approval(output)
                            if approval is not None:
                                yield to_sse("approval", approval)
                    else:
                        yield LogChunk(
                            agent="orchestrator",
                            action=event.summary,
                            timestamp=time.time() * 1000,
                            elapsed_ms=int((time.perf_counter() - start_time) * 1000),
                            phase="tools",
                            metadata={
                                "tool_name": event.tool_name,
                                "duration_ms": event.duration_ms,
                                "evidence_count": len(evidence_rows),
                            },
                        ).model_dump_json(exclude_none=True) + "\n"
                    continue

                if isinstance(event, RuntimeSource):
                    source = SourceRow(
                        url=event.url,
                        title=event.title,
                        source_type=event.source_type,
                    )
                    if source.url not in source_urls:
                        source_rows.append(source)
                        source_urls.append(source.url)
                    self._record_step(
                        thinking_steps,
                        "source",
                        url=source.url,
                        title=source.title,
                        source_type=source.source_type,
                    )
                    if transport == "sse":
                        yield to_sse("source", SseSourcePayload.model_validate(source.model_dump()))
                    continue

                if isinstance(event, RuntimeTextDelta):
                    emitted_parts = parser.feed(event.text)
                    for part in emitted_parts:
                        parts.append(part)
                        if transport == "sse":
                            if part["type"] == "text":
                                yield to_sse("text", SseTextPayload(text=part["text"]))
                            elif part["type"] == "ref":
                                yield to_sse("ref", SseRefPayload(fact_id=part["fact_id"]))
                        elif part["type"] == "text":
                            yield TextStreamChunk(content=part["text"]).model_dump_json() + "\n"
                    continue

                if isinstance(event, RuntimeCompleted):
                    response_id = event.response_id
                    usage = dict(event.usage)

            trailing_parts = parser.finish()
            for part in trailing_parts:
                parts.append(part)
                if transport == "sse":
                    if part["type"] == "text":
                        yield to_sse("text", SseTextPayload(text=part["text"]))
                    elif part["type"] == "ref":
                        yield to_sse("ref", SseRefPayload(fact_id=part["fact_id"]))
                elif part["type"] == "text":
                    yield TextStreamChunk(content=part["text"]).model_dump_json() + "\n"

            if not parts:
                fallback_markdown = "Analysis complete."
                if health and health.is_critical():
                    fallback_markdown = self._render_health_error(health)
                elif health and health.needs_onboarding():
                    fallback_markdown = self._render_onboarding(health)
                parts = [{"type": "text", "text": fallback_markdown}]
                if transport == "sse":
                    yield to_sse("text", SseTextPayload(text=fallback_markdown))
                else:
                    yield TextStreamChunk(content=fallback_markdown).model_dump_json() + "\n"

            markdown = _render_parts_markdown_compat(parts, facts) or "Analysis complete."
            total_duration_ms = int((time.perf_counter() - start_time) * 1000)
            stream_version = "sse_v3" if transport == "sse" else "ndjson_v2"
            facts_payload = [
                fact.model_dump(mode="json", exclude_none=True)
                for fact in facts
            ]
            stored_document = list(parts)

            interaction_id = str(uuid.uuid4())
            if self._memory:
                await self._store_interaction(
                    interaction_id=interaction_id,
                    session_id=session_id,
                    query=query,
                    output_schema="general_advice",
                    tool_calls=tool_calls,
                    markdown=markdown,
                    source_urls=source_urls,
                    thinking_steps=thinking_steps if thinking_steps else None,
                    thinking_start_ms=thinking_start_ms,
                    references=None,
                    formulas=formulas if formulas else None,
                    document=stored_document,
                    facts=facts_payload if facts_payload else None,
                    formula_fact_ids=formula_fact_ids if formula_fact_ids else None,
                    approvals=(
                        [approval.model_dump(mode="json", exclude_none=True) for approval in approval_rows]
                        if approval_rows
                        else None
                    ),
                    markdown_compat=markdown,
                    stream_version=stream_version,
                    success=True,
                )

            if self._entity_extractor and self._memory:
                try:
                    entities = await self._entity_extractor.extract_from_pipeline_result(
                        session_id=session_id,
                        interaction_id=interaction_id,
                        query=query,
                        quant_report=None,
                        scout_payload=None,
                    )
                    upsert_entity = getattr(self._memory, "upsert_entity", None)
                    if upsert_entity is not None:
                        for entity in entities:
                            await upsert_entity(entity)
                except Exception as ent_err:
                    logger.warning("entity_extraction_failed", error=str(ent_err))

            if self._digest_service:
                try:
                    await self._digest_service.maybe_digest_session(session_id)
                except Exception as dig_err:
                    logger.warning("session_digest_failed", error=str(dig_err))

            if self._rag_store and tool_calls:
                try:
                    success_confidence = (
                        1.0 if health is None or health.status == DataHealthStatus.HEALTHY else 0.85
                    )
                    await self._store_success_case(
                        session_id=session_id,
                        query=query,
                        output_schema="general_advice",
                        tool_calls=tool_calls,
                        confidence=success_confidence,
                    )
                except Exception as success_case_err:
                    logger.warning(
                        "success_case_store_failed",
                        error=str(success_case_err),
                    )

            if transport == "sse":
                yield to_sse(
                    "done",
                    build_done_event(
                        response_id=response_id or "",
                        parts=parts,
                        facts=facts,
                        sources=source_rows,
                        approvals=approval_rows,
                        usage=usage,
                        duration_ms=total_duration_ms,
                        formulas=formulas,
                        formula_fact_ids=formula_fact_ids,
                        stream_version=stream_version,
                        markdown_compat=markdown,
                    ),
                )
            else:
                yield _terminal_result_chunk_ndjson(
                    markdown,
                    source_urls=source_urls,
                    facts=facts,
                    parts=parts,
                    sources=source_rows,
                    approvals=approval_rows,
                    usage=usage,
                    duration_ms=total_duration_ms,
                    stream_version=stream_version,
                )

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            if transport == "sse":
                yield to_sse(
                    "error",
                    SseErrorPayload(
                        detail=self._render_health_error(health),
                        code="PIPELINE_FAILURE",
                        recoverable=True,
                    ),
                )
            else:
                yield _terminal_result_chunk_ndjson(
                    self._render_health_error(health),
                    source_urls=[],
                    facts=[],
                    parts=[{"type": "text", "text": self._render_health_error(health)}],
                    sources=[],
                    approvals=[],
                    usage={},
                    duration_ms=int((time.perf_counter() - start_time) * 1000),
                )

    async def deep_scan_sse(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
        model: Literal["fast", "reasoning"] | None = None,
    ) -> AsyncGenerator[str, None]:
        async for line in self.deep_scan_stream(
            query=query,
            session_id=session_id,
            provider=provider,
            model=model,
            transport="sse",
        ):
            yield line

    async def get_sessions(self, limit: int = 100) -> list[str]:
        if not self._memory:
            return []

        try:
            return await self._memory.get_session_ids(limit=limit)
        except Exception as e:
            logger.warning("session_list_failed", error=str(e))
            return []

    async def get_session_history(
        self,
        session_id: str,
        limit: int = 50,
    ) -> list[dict]:
        if not self._memory:
            return []

        try:
            interactions = await self._memory.retrieve_session_history(
                session_id=session_id,
                limit=limit,
            )
            return [
                {
                    "id": i.interaction_id,
                    "query": i.query,
                    "response_summary": i.response_summary,
                    "tools_used": i.tools_used,
                    "output_schema": i.output_schema,
                    "markdown": i.markdown,
                    "source_urls": i.source_urls,
                    "thinking_steps": i.thinking_steps,
                    "thinking_start_ms": i.thinking_start_ms,
                    "references": i.references,
                    "formulas": i.formulas,
                    "document": i.document,
                    "facts": i.facts,
                    "formula_fact_ids": i.formula_fact_ids,
                    "approvals": i.approvals,
                    "stream_version": i.stream_version,
                    "markdown_compat": i.markdown_compat,
                    "created_at": i.created_at.isoformat(),
                }
                for i in reversed(interactions)
            ]
        except Exception as e:
            logger.warning("session_history_failed", error=str(e), session_id=session_id)
            return []

    async def _store_interaction(
        self,
        interaction_id: str,
        session_id: str,
        query: str,
        output_schema: str,
        tool_calls: list[Any],
        markdown: str,
        source_urls: list[str] | None = None,
        thinking_steps: list[dict[str, Any]] | None = None,
        thinking_start_ms: int | None = None,
        references: list[dict[str, Any]] | None = None,
        formulas: dict[str, str] | None = None,
        document: dict[str, Any] | list[dict[str, Any]] | None = None,
        facts: list[dict[str, Any]] | None = None,
        formula_fact_ids: dict[str, list[str]] | None = None,
        approvals: list[dict[str, Any]] | None = None,
        markdown_compat: str | None = None,
        stream_version: str | None = None,
        success: bool = True,
    ) -> None:
        if not self._memory:
            return

        try:
            from vestry.infrastructure.rag import Interaction

            tools_used = [tc.name for tc in tool_calls if hasattr(tc, "name")]
            summary_text = markdown.strip() or "Analysis complete."
            if len(summary_text) > 300:
                summary_text = summary_text[:297] + "..."

            interaction = Interaction(
                interaction_id=interaction_id,
                session_id=session_id,
                query=query,
                response_summary=summary_text,
                tools_used=tools_used,
                output_schema=output_schema,
                markdown=markdown,
                source_urls=source_urls or [],
                thinking_steps=thinking_steps,
                thinking_start_ms=thinking_start_ms,
                references=references,
                formulas=formulas,
                document=document,
                facts=facts,
                formula_fact_ids=formula_fact_ids,
                approvals=approvals,
                markdown_compat=markdown_compat,
                stream_version=stream_version,
                success=success,
            )

            await self._memory.store_interaction(interaction)
        except Exception as e:
            logger.warning("interaction_storage_failed", error=str(e))

    async def _store_success_case(
        self,
        session_id: str,
        query: str,
        output_schema: str,
        tool_calls: list[Any],
        confidence: float,
    ) -> None:
        if not self._rag_store:
            return
        if confidence < self.SUCCESS_CASE_CONFIDENCE_THRESHOLD:
            return

        try:
            tools_used = [
                tc.name
                for tc in tool_calls
                if hasattr(tc, "name") and getattr(tc, "ok", True)
            ]
            if not tools_used:
                return

            tools_str = ", ".join(tools_used) if tools_used else "none"
            document = f"Query: {query}\nTools: {tools_str}\nOutput Schema: {output_schema}"

            interaction_id = str(uuid.uuid4())[:8]
            doc_id = f"case:{session_id[:8]}:{interaction_id}"

            await self._rag_store.upsert(
                collection_name="success_cases",
                documents=[document],
                metadatas=[{
                    "tools_used": tools_used,
                    "session_id": session_id,
                    "output_schema": output_schema,
                    "confidence": confidence,
                    "query_preview": query[:100],
                }],
                ids=[doc_id],
            )
        except Exception as e:
            logger.warning("success_case_storage_failed", error=str(e))

    async def _cleanup(self) -> None:
        cleanup_tasks = [self._orchestrator.close()]
        if self._memory:
            cleanup_tasks.append(self._memory.close())
        if self._rag_store:
            cleanup_tasks.append(self._rag_store.close())

        results = await __import__("asyncio").gather(*cleanup_tasks, return_exceptions=True)
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.warning("cleanup_task_failed", task_index=i, error=str(result))
