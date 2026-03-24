"""
Pipeline Service (v6.2 - Streaming Tool-Driven Architecture).

Flow: User Query -> Orchestrator (LangGraph tools) -> Strategist streaming synthesis

v6.1 Memory Integration:
- Session-based conversation memory for context continuity
- Stores interactions for learning and follow-up handling

v6.2 Success-Case Learning:
- High-confidence responses (>= threshold) stored to success_cases collection
- Enables RAG to learn from successful query-tool mappings
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

from vestry.agents.quant.facts import extract_quant_facts
from vestry.agents.scout.facts import extract_scout_facts
from vestry.application.services.facts import FactCollector
from vestry.application.services.references import data_references_from_facts
from vestry.config import settings
from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.domain.interfaces import IGuardianAgent, IOrchestrator, IStrategistAgent
from vestry.infrastructure.clients.llm import TextDelta, ToolCallDelta
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.logging import get_logger
from vestry.presentation.schemas.streaming import (
    LogChunk,
    ResultChunk,
    SseDeltaPayload,
    SseDonePayload,
    SseErrorPayload,
    SseFactPayload,
    SseLogPayload,
    SseRefPayload,
    TextStreamChunk,
)

if TYPE_CHECKING:
    from vestry.infrastructure.rag import (
        MemoryContext,
        MemoryService,
        RagStore,
    )
    from vestry.infrastructure.rag.digest import SessionDigestService
    from vestry.infrastructure.rag.entity_extractor import EntityExtractor

logger = get_logger(__name__)


class SseProtocolOrderError(ValueError):
    """Raised when a streamed `ref` references a fact before `fact`."""


def to_sse(event: str, payload: BaseModel | dict[str, Any]) -> str:
    """Serialize one SSE event with compact JSON on a single `data:` line."""
    if isinstance(payload, BaseModel):
        data = payload.model_dump(mode="json", exclude_none=True)
    else:
        data = payload
    line = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    return f"event: {event}\ndata: {line}\n\n"

def ensure_fact_emitted_before_reference(
    seen_fact_ids: set[str],
    fact_id: str,
) -> None:
    if fact_id not in seen_fact_ids:
        raise SseProtocolOrderError(
            f"ref references fact_id {fact_id!r} before fact",
        )

def build_done_event(
    *,
    parts: list[dict[str, Any]],
    facts: list[Any],
    formulas: dict[str, str],
    formula_fact_ids: dict[str, list[str]],
    stream_version: str,
    markdown_compat: str | None = None,
) -> SseDonePayload:
    """Build terminal `done` payload (facts + flat parts)."""
    return SseDonePayload(
        parts=list(parts),
        facts=list(facts),
        formulas=dict(formulas),
        formula_fact_ids=dict(formula_fact_ids),
        stream_version=stream_version,
        markdown_compat=markdown_compat,
    )


def _build_formula_fact_ids(
    formulas: dict[str, str],
    facts: list[Any],
) -> dict[str, list[str]]:
    """Map Quant formula keys to fact ids using field_path / group / label heuristics."""
    if not formulas:
        return {}
    out: dict[str, list[str]] = {}
    for key in formulas:
        key_norm = key.lower().replace("-", "_")
        ids: list[str] = []
        for f in facts:
            fp = (getattr(f, "field_path", None) or "").lower()
            grp = (getattr(f, "group", None) or "").lower().replace("-", "_")
            lbl = (getattr(f, "label", None) or "").lower().replace(" ", "_")
            fid = getattr(f, "id", None)
            if fid is None:
                continue
            if grp == key_norm or key_norm in fp or key_norm in lbl:
                ids.append(str(fid))
        out[key] = ids
    return out


def _terminal_result_chunk_ndjson(
    markdown: str,
    *,
    source_urls: list[str] | None = None,
    formulas: dict[str, str] | None = None,
    references: list[Any] | None = None,
    facts: list[Any] | None = None,
    formula_fact_ids: dict[str, list[str]] | None = None,
    parts: list[dict[str, Any]] | None = None,
) -> str:
    """One NDJSON line for every terminal ResultChunk (aligned stream contract)."""
    return (
        ResultChunk(
            markdown=markdown,
            markdown_compat=markdown,
            source_urls=list(source_urls or []),
            formulas=dict(formulas or {}),
            references=list(references or []),
            facts=list(facts or []),
            formula_fact_ids=dict(formula_fact_ids or {}),
            parts=list(parts) if parts is not None else None,
            stream_version="ndjson_v1",
        ).model_dump_json(exclude_none=True)
        + "\n"
    )


def _render_parts_markdown_compat(
    parts: list[dict[str, Any]],
    facts: list[Any],
) -> str:
    fact_map = {getattr(fact, "id", ""): fact for fact in facts}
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
            if fact is not None:
                rendered.append(getattr(fact, "display_value", fact_id))
            else:
                rendered.append(f"[{fact_id}]")

    return "".join(rendered).strip()

class PipelineService:
    """Tool-driven analysis pipeline with Dependency Injection and Memory."""

    # Confidence threshold for success case learning
    SUCCESS_CASE_CONFIDENCE_THRESHOLD = 0.8
    # Cap stored thinking steps to avoid unbounded memory growth
    MAX_THINKING_STEPS_TO_STORE = 200

    def __init__(
        self,
        orchestrator: IOrchestrator,
        guardian_agent: IGuardianAgent,
        strategist_agent: IStrategistAgent,
        memory_service: MemoryService | None = None,
        rag_store: RagStore | None = None,
        digest_service: SessionDigestService | None = None,
        entity_extractor: EntityExtractor | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._guardian = guardian_agent
        self._strategist = strategist_agent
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

    async def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
        transport: Literal["ndjson", "sse"] = "ndjson",
    ) -> AsyncGenerator[str, None]:
        """
        Stream analysis pipeline with standard LogChunk events.

        Emits LogChunk objects for real-time UI updates (OpenAI-style thinking chain).
        Each chunk includes elapsed_ms and phase for collapsible UI rendering.
        """
        start_time = time.perf_counter()
        thinking_steps: list[dict[str, Any]] = []
        thinking_start_ms: int | None = None

        # Generate session_id if not provided
        if session_id is None:
            session_id = str(uuid.uuid4())

        def record_thinking_step(chunk: LogChunk) -> None:
            """Persist a bounded list of LogChunks for session history."""
            nonlocal thinking_start_ms
            step = chunk.model_dump(mode="json")
            if thinking_start_ms is None:
                timestamp = step.get("timestamp")
                if isinstance(timestamp, (int, float)):
                    thinking_start_ms = int(timestamp)
                else:
                    thinking_start_ms = int(time.time() * 1000)
            thinking_steps.append(step)
            if len(thinking_steps) > self.MAX_THINKING_STEPS_TO_STORE:
                thinking_steps[:] = thinking_steps[-self.MAX_THINKING_STEPS_TO_STORE :]

        def emit_log(
            agent: Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
            action: str,
            phase: Literal["init", "memory", "tools", "synthesis", "complete"],
            metadata: dict[str, Any] | None = None,
        ) -> str:
            """Create and serialize a standard LogChunk for streaming."""
            elapsed_ms = int((time.perf_counter() - start_time) * 1000)
            chunk = LogChunk(
                agent=agent,
                action=action,
                timestamp=time.time() * 1000,
                elapsed_ms=elapsed_ms,
                phase=phase,
                metadata=metadata,
            )
            record_thinking_step(chunk)
            if transport == "sse":
                return to_sse("log", SseLogPayload.model_validate(chunk.model_dump()))
            return chunk.model_dump_json(exclude_none=True) + "\n"

        try:
            emit_start = time.perf_counter()
            yield emit_log(
                agent="orchestrator",
                action="Starting analysis pipeline",
                phase="init",
                metadata={"query_preview": query[:50], "session_id": session_id},
            )

            # Retrieve memory context (if available)
            memory_context: MemoryContext | None = None
            if self._memory:
                try:
                    memory_context = await self._memory.retrieve_context(session_id, query)
                    if not memory_context.is_empty:
                        yield emit_log(
                            agent="orchestrator",
                            action=f"Loaded {memory_context.total_interactions} past interactions",
                            phase="memory",
                            metadata={
                                "session_count": len(memory_context.session_interactions),
                                "similar_count": len(memory_context.similar_interactions),
                            },
                        )
                except Exception as mem_err:
                    logger.warning("memory_retrieval_failed", error=str(mem_err))

            # Get account schema for LLM planner context
            account_schema = await self._sql_repo.get_expense_category_names()

            event_queue: asyncio.Queue[str] = asyncio.Queue()

            def emit_orchestrator_event(
                agent: Literal[
                    "orchestrator",
                    "scout",
                    "quant",
                    "guardian",
                    "strategist",
                ],
                action: str,
                phase: Literal["init", "memory", "tools", "synthesis", "complete"],
                metadata: dict[str, Any] | None,
            ) -> None:
                line = emit_log(
                    agent=agent,
                    action=action,
                    phase=phase,
                    metadata=metadata,
                )
                event_queue.put_nowait(line)

            # ═══════════════════════════════════════════════════════════
            # Phase 1: Orchestrator - data tool collection
            # ═══════════════════════════════════════════════════════════

            # Use provider-specific orchestrator if requested
            orchestrator_to_use = self._orchestrator
            if provider:
                from vestry.infrastructure.clients.langchain_llm import (
                    get_orchestrator_llm,
                )
                from vestry.orchestrator.agent import Orchestrator
                provider_llm = get_orchestrator_llm(provider)
                orchestrator_to_use = Orchestrator(llm=provider_llm)
                logger.info(
                    "pipeline_provider_selected",
                    provider=provider,
                    orchestrator_model=provider_llm.model_name,
                    strategist_model=settings.gemini_model if provider == "gemini" else settings.xai_model,
                    scope="orchestrator+strategist",
                )

            orchestrator_task = asyncio.create_task(
                orchestrator_to_use.run(
                    query,
                    emit_orchestrator_event,
                    account_schema=account_schema,
                    memory_context=memory_context,
                )
            )

            while True:
                if orchestrator_task.done() and event_queue.empty():
                    break
                try:
                    line = await asyncio.wait_for(event_queue.get(), timeout=0.05)
                    yield line
                    await asyncio.sleep(0)
                except asyncio.TimeoutError:
                    continue

            result = await orchestrator_task
            plan_duration = int((time.perf_counter() - emit_start) * 1000)
            output_schema = result.output_schema or "general_advice"

            yield emit_log(
                agent="orchestrator",
                action="Tool execution complete",
                phase="tools",
                metadata={"tool_calls": len(result.tool_calls), "duration_ms": plan_duration},
            )

            health = result.health or DataHealthReport.healthy()

            # Extract LaTeX formulas from Quant risk assessment
            formulas: dict[str, str] = {}
            if result.quant_report:
                from vestry.agents.quant.models import SpendingSimulationReport
                if isinstance(result.quant_report, SpendingSimulationReport):
                    if result.quant_report.risk_assessment:
                        formulas = result.quant_report.risk_assessment.formulas or {}

            if health.is_critical():
                yield emit_log(
                    agent="orchestrator",
                    action="Data unavailable - rendering error state",
                    phase="complete",
                )
                if transport == "sse":
                    yield to_sse(
                        "done",
                        build_done_event(
                            parts=[],
                            facts=[],
                            formulas={},
                            formula_fact_ids={},
                            stream_version="sse_v2",
                            markdown_compat=self._render_health_error(health),
                        ),
                    )
                else:
                    yield _terminal_result_chunk_ndjson(
                        self._render_health_error(health),
                        source_urls=[],
                    )
                return

            if health.needs_onboarding():
                yield emit_log(
                    agent="orchestrator",
                    action="New user detected - rendering onboarding",
                    phase="complete",
                )
                if transport == "sse":
                    yield to_sse(
                        "done",
                        build_done_event(
                            parts=[],
                            facts=[],
                            formulas={},
                            formula_fact_ids={},
                            stream_version="sse_v2",
                            markdown_compat=self._render_onboarding(health),
                        ),
                    )
                else:
                    yield _terminal_result_chunk_ndjson(
                        self._render_onboarding(health),
                        source_urls=[],
                    )
                return

            # ═══════════════════════════════════════════════════════════
            # Phase 2: Strategist STREAMING synthesis
            # Token-by-token output via OpenAI-compatible async API
            # ═══════════════════════════════════════════════════════════
            yield emit_log(
                agent="strategist",
                action="Streaming CFO synthesis",
                phase="synthesis",
            )

            # Prepare strategist inputs from orchestration result
            quant_payload = (
                result.quant_report.model_dump() if result.quant_report else {}
            )
            scout_payload = result.scout_payload


            # Extract scout citations (independent of streaming)
            source_urls: list[str] = []
            if scout_payload:
                raw_urls = scout_payload.get("source_urls", [])
                source_urls = raw_urls if isinstance(raw_urls, list) else []

            fact_collector = FactCollector()
            quant_facts_input: dict[str, Any] = (
                dict(quant_payload) if quant_payload else {}
            )
            if scout_payload:
                smd = scout_payload.get("market_data") or {}
                if isinstance(smd, dict) and smd:
                    qmd = quant_facts_input.get("market_data")
                    if isinstance(qmd, dict):
                        quant_facts_input["market_data"] = {**qmd, **smd}
                    else:
                        quant_facts_input["market_data"] = dict(smd)
            for _fact_kw in extract_quant_facts(quant_facts_input):
                fact_collector.add(**_fact_kw)
            for _fact_kw in extract_scout_facts(scout_payload or {}):
                fact_collector.add(**_fact_kw)

            fact_rows = fact_collector.get_facts()

            # Stream Strategist output.
            # - NDJSON keeps legacy markdown token deltas.
            # - Native SSE prefers flat parts via text/tool-call deltas.
            strategist_to_use = self._strategist
            if provider:
                from vestry.agents.strategist import StrategistAgent
                strategist_to_use = StrategistAgent(provider=provider)

            token_count = 0
            markdown = "Analysis complete."
            committed_parts: list[dict[str, Any]] = []
            structured_stream_succeeded = False

            if transport == "sse":
                seen_fact_ids: set[str] = set()
                for fact_row in fact_rows:
                    yield to_sse("fact", SseFactPayload(fact=fact_row))
                    seen_fact_ids.add(fact_row.id)

                try:
                    async for item in strategist_to_use.synthesize_stream(
                        scout=scout_payload,
                        quant=quant_payload,
                        issues=quant_payload.get("issues", []),
                        user_query=query,
                        memory_context=memory_context,
                        cfo_knowledge=result.cfo_knowledge or None,
                        facts=fact_rows,
                    ):
                        token_count += 1
                        if isinstance(item, TextDelta):
                            if not item.text:
                                continue
                            committed_parts.append({"type": "text", "text": item.text})
                            yield to_sse("delta", SseDeltaPayload(text=item.text))
                            continue

                        if isinstance(item, ToolCallDelta):
                            if item.name != "cite_fact":
                                raise ValueError(f"unsupported tool call {item.name!r}")
                            try:
                                arguments = json.loads(item.arguments)
                            except json.JSONDecodeError as exc:
                                raise ValueError("cite_fact arguments must be valid JSON") from exc
                            if not isinstance(arguments, dict):
                                raise ValueError("cite_fact arguments must be a JSON object")
                            fact_id = arguments.get("fact_id")
                            if not isinstance(fact_id, str) or not fact_id:
                                raise ValueError("cite_fact requires non-empty fact_id")
                            ensure_fact_emitted_before_reference(seen_fact_ids, fact_id)
                            committed_parts.append({"type": "ref", "fact_id": fact_id})
                            yield to_sse("ref", SseRefPayload(fact_id=fact_id))
                            continue

                        if isinstance(item, str):
                            raise TypeError(
                                "structured strategist stream must yield TextDelta or ToolCallDelta"
                            )

                        raise TypeError(
                            f"unsupported strategist stream item {type(item).__name__}"
                        )

                    markdown = _render_parts_markdown_compat(committed_parts, fact_rows)
                    structured_stream_succeeded = True
                except (
                    SseProtocolOrderError,
                    ValueError,
                    TypeError,
                ) as err:
                    logger.warning(
                        "strategist_tool_stream_fallback",
                        error=str(err),
                        error_type=type(err).__name__,
                    )
                    yield emit_log(
                        agent="strategist",
                        action="Structured tool stream invalid; using markdown fallback",
                        phase="synthesis",
                        metadata={"error": str(err), "error_type": type(err).__name__},
                    )
                    full_markdown = ""
                    async for token in strategist_to_use.synthesize_stream(
                        scout=scout_payload,
                        quant=quant_payload,
                        issues=quant_payload.get("issues", []),
                        user_query=query,
                        memory_context=memory_context,
                        cfo_knowledge=result.cfo_knowledge or None,
                        facts=fact_rows,
                        markdown_compat=True,
                    ):
                        if not isinstance(token, str):
                            raise TypeError(
                                "markdown_compat strategist stream must yield raw strings"
                            )
                        full_markdown += token
                        token_count += 1
                    markdown = full_markdown.strip() or "Analysis complete."
                    committed_parts = []
            else:
                full_markdown = ""
                async for token in strategist_to_use.synthesize_stream(
                    scout=scout_payload,
                    quant=quant_payload,
                    issues=quant_payload.get("issues", []),
                    user_query=query,
                    memory_context=memory_context,
                    cfo_knowledge=result.cfo_knowledge or None,
                    facts=fact_rows,
                    markdown_compat=True,
                ):
                    if not isinstance(token, str):
                        raise TypeError(
                            "markdown_compat strategist stream must yield raw strings"
                        )
                    full_markdown += token
                    token_count += 1
                    yield TextStreamChunk(content=token).model_dump_json() + "\n"
                markdown = full_markdown.strip() or "Analysis complete."

            warning = health.get_warning_message()
            if structured_stream_succeeded:
                if warning:
                    committed_parts = [
                        {"type": "text", "text": f"{warning} "},
                        *committed_parts,
                    ]
                    markdown = _render_parts_markdown_compat(committed_parts, fact_rows)
            elif warning:
                markdown = f"> {warning}\n\n{markdown}"

            yield emit_log(
                agent="strategist",
                action="Streaming synthesis complete",
                phase="synthesis",
                metadata={
                    "output_schema": output_schema,
                    "token_count": token_count,
                },
            )

            total_duration = time.perf_counter() - start_time

            # Legacy citation references: derived only from structured facts
            references = data_references_from_facts(fact_rows)

            # Serialize references to dicts for storage
            references_dicts = [ref.model_dump() for ref in references]
            facts_payload = [f.model_dump(mode="json") for f in fact_rows]
            formula_fact_ids = _build_formula_fact_ids(formulas, fact_rows)
            stream_version = "sse_v2" if transport == "sse" else "ndjson_v1"
            stored_document = list(committed_parts) if transport == "sse" else None

            # Include "Analysis complete" in persisted thinking steps
            complete_line = emit_log(
                agent="orchestrator",
                action="Analysis complete",
                phase="complete",
                metadata={
                    "total_duration_ms": int(total_duration * 1000),
                    "markdown_len": len(markdown),
                    "source_url_count": len(source_urls),
                    "output_schema": output_schema,
                    "session_id": session_id,
                    "streaming": True,
                    "token_count": token_count,
                },
            )

            # Store interaction to memory (same id as entity extraction provenance)
            interaction_id = str(uuid.uuid4())
            if self._memory:
                await self._store_interaction(
                    interaction_id=interaction_id,
                    session_id=session_id,
                    query=query,
                    output_schema=output_schema,
                    tool_calls=result.tool_calls,
                    markdown=markdown,
                    source_urls=source_urls,
                    thinking_steps=thinking_steps if thinking_steps else None,
                    thinking_start_ms=thinking_start_ms,
                    references=references_dicts,
                    formulas=formulas if formulas else None,
                    document=stored_document,
                    facts=facts_payload if facts_payload else None,
                    formula_fact_ids=formula_fact_ids if formula_fact_ids else None,
                    markdown_compat=(
                        None if structured_stream_succeeded else markdown
                    ),
                    stream_version=stream_version,
                    success=True,
                )

            # Extract entities from pipeline results (Dual-Core aware)
            if self._entity_extractor and self._memory:
                try:
                    entities = await self._entity_extractor.extract_from_pipeline_result(  # noqa: E501
                        session_id=session_id,
                        interaction_id=interaction_id,
                        query=query,
                        quant_report=result.quant_report,
                        scout_payload=result.scout_payload,
                    )
                    for entity in entities:
                        await self._memory.upsert_entity(entity)
                except Exception as ent_err:
                    logger.warning("entity_extraction_failed", error=str(ent_err))

            # Check if session should be auto-digested
            if self._digest_service:
                try:
                    await self._digest_service.maybe_digest_session(session_id)
                except Exception as dig_err:
                    logger.warning("session_digest_failed", error=str(dig_err))

            # Store high-confidence query -> tool mapping for future orchestration priors
            if self._rag_store and result.tool_calls:
                try:
                    success_confidence = (
                        1.0 if health.status == DataHealthStatus.HEALTHY else 0.85
                    )
                    await self._store_success_case(
                        session_id=session_id,
                        query=query,
                        output_schema=output_schema,
                        tool_calls=result.tool_calls,
                        confidence=success_confidence,
                    )
                except Exception as success_case_err:
                    logger.warning(
                        "success_case_store_failed",
                        error=str(success_case_err),
                    )

            yield complete_line

            # Final ResultChunk with complete markdown + citations + formulas
            # Frontend replaces streamed text with this authoritative version
            if transport == "sse":
                yield to_sse(
                    "done",
                    build_done_event(
                        parts=committed_parts,
                        facts=fact_rows,
                        formulas=formulas,
                        formula_fact_ids=formula_fact_ids,
                        stream_version=stream_version,
                        markdown_compat=(
                            None if structured_stream_succeeded else markdown
                        ),
                    ),
                )
            else:
                yield _terminal_result_chunk_ndjson(
                    markdown,
                    source_urls=source_urls,
                    formulas=formulas,
                    references=references,
                    facts=fact_rows,
                    formula_fact_ids=formula_fact_ids,
                    parts=None,
                )

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            yield emit_log(
                agent="orchestrator",
                action=f"Pipeline failed: {type(e).__name__}",
                phase="complete",
                metadata={"error": str(e), "error_type": type(e).__name__},
            )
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
                )

    async def deep_scan_sse(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
    ) -> AsyncGenerator[str, None]:
        """Run pipeline with native SSE frames (`text/event-stream` transport)."""
        async for line in self.deep_scan_stream(
            query=query,
            session_id=session_id,
            provider=provider,
            transport="sse",
        ):
            yield line

    async def get_sessions(self, limit: int = 100) -> list[str]:
        """
        Get list of active session IDs.

        Args:
            limit: Maximum number of sessions to return.

        Returns:
            List of session IDs.
        """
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
        """
        Get conversation history for a specific session.

        Args:
            session_id: The session identifier.
            limit: Maximum number of interactions to return.

        Returns:
            List of interaction dicts with query, response_summary, and markdown.
        """
        if not self._memory:
            return []

        try:
            interactions = await self._memory.retrieve_session_history(
                session_id=session_id,
                limit=limit,
            )
            # Return in chronological order (oldest first for chat display)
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
        document: dict[str, Any] | None = None,
        facts: list[dict[str, Any]] | None = None,
        formula_fact_ids: dict[str, list[str]] | None = None,
        markdown_compat: str | None = None,
        stream_version: str | None = None,
        success: bool = True,
    ) -> None:
        """
        Store an interaction to memory for future context.

        Args:
            interaction_id: Same id as entity extraction uses for provenance
            session_id: The session identifier
            query: Original user query
            output_schema: The output schema used
            tool_calls: List of tools that were called
            markdown: The markdown response content
            source_urls: Reference URLs for the response
            thinking_steps: Serialized LogChunk list for session history
            thinking_start_ms: Unix timestamp in milliseconds for thinking start
            references: Legacy DataReference dicts (from structured facts)
            formulas: LaTeX formulas from Quant calculations
            document: Optional structured narrative artifact
            facts: Serialized FactRow dicts
            formula_fact_ids: Maps formula keys to fact ids
            markdown_compat: Final markdown mirror for structured clients
            stream_version: Persistence / stream contract version
            success: Whether the pipeline completed successfully
        """
        if not self._memory:
            return

        try:
            # Import here to avoid circular imports
            from vestry.infrastructure.rag import Interaction

            # Extract tool names from tool call records
            tools_used = [tc.name for tc in tool_calls if hasattr(tc, "name")]

            # Create a summary for context injection (not the full response)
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
                markdown_compat=markdown_compat,
                stream_version=stream_version,
                success=success,
            )

            await self._memory.store_interaction(interaction)

            logger.debug(
                "interaction_stored",
                session_id=session_id,
                tools_used=tools_used,
                query_preview=query[:50],
                markdown_len=len(markdown),
            )
        except Exception as e:
            # Don't let memory storage failures break the pipeline
            logger.warning("interaction_storage_failed", error=str(e))

    async def _store_success_case(
        self,
        session_id: str,
        query: str,
        output_schema: str,
        tool_calls: list[Any],
        confidence: float,
    ) -> None:
        """
        Store a high-confidence interaction to success_cases for RAG learning.

        This enables the RAG system to learn from successful query-tool mappings,
        improving future tool selection accuracy.

        Args:
            session_id: The session identifier
            query: Original user query
            output_schema: The output schema used
            tool_calls: List of tools that were called
            confidence: The confidence score (must be >= SUCCESS_CASE_CONFIDENCE_THRESHOLD)
        """
        if not self._rag_store:
            return
        if confidence < self.SUCCESS_CASE_CONFIDENCE_THRESHOLD:
            return

        try:
            # Extract tool names from tool call records
            tools_used = [
                tc.name
                for tc in tool_calls
                if hasattr(tc, "name") and getattr(tc, "ok", True)
            ]
            if not tools_used:
                return

            # Build document text for RAG - DO NOT include specific financial values
            # Only store query → tools mapping to guide future tool selection
            tools_str = ", ".join(tools_used) if tools_used else "none"
            document = f"Query: {query}\nTools: {tools_str}\nOutput Schema: {output_schema}"

            # Generate unique ID for this success case
            interaction_id = str(uuid.uuid4())[:8]
            doc_id = f"case:{session_id[:8]}:{interaction_id}"

            # Store to success_cases collection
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

            logger.info(
                "success_case_stored",
                doc_id=doc_id,
                tools_used=tools_used,
                confidence=confidence,
                query_preview=query[:50],
            )
        except Exception as e:
            # Don't let success case storage failures break the pipeline
            logger.warning("success_case_storage_failed", error=str(e))

    async def _cleanup(self) -> None:
        """Clean up agent resources with error handling."""
        cleanup_tasks = [
            self._orchestrator.close(),
            self._strategist.close(),
        ]
        if self._memory:
            cleanup_tasks.append(self._memory.close())
        if self._rag_store:
            cleanup_tasks.append(self._rag_store.close())
        results = await asyncio.gather(*cleanup_tasks, return_exceptions=True)
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.warning("cleanup_task_failed", task_index=i, error=str(result))


