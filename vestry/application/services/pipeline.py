"""
Pipeline Service (v6.0 - Tool-Driven Architecture).

Flow: User Query -> Orchestrator (RAG + MCP tools) -> Response Assembly

v5.1 Memory Integration:
- Session-based conversation memory for context continuity
- Stores interactions for learning and follow-up handling

v5.2 Success Case Learning:
- High-confidence responses (>= threshold) stored to success_cases collection
- Enables RAG to learn from successful query-tool mappings
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import TYPE_CHECKING, Any, AsyncGenerator, Literal

from langfuse import observe

from vestry.config import settings
from vestry.domain.health import DataHealthReport
from vestry.domain.interfaces import IGuardianAgent, IOrchestrator, IStrategistAgent
from vestry.logging import get_logger
from vestry.presentation.schemas.streaming import DataReference, LogChunk, ResultChunk, TextStreamChunk
from vestry.infrastructure.repositories.firefly_db import FireflySQLRepository
from vestry.application.services.references import ReferenceCollector

if TYPE_CHECKING:
    from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
    from vestry.infrastructure.rag import Interaction, MemoryContext, MemoryService, RagStore

logger = get_logger(__name__)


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
    ) -> None:
        
        
        self._orchestrator = orchestrator
        self._guardian = guardian_agent
        self._strategist = strategist_agent
        self._memory = memory_service
        self._rag_store = rag_store
        self._sql_repo = FireflySQLRepository()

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

    @observe(name="pipeline_deep_scan")
    async def deep_scan(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
    ) -> ResultChunk:
        start_time = time.perf_counter()

        # Generate session_id if not provided
        if session_id is None:
            session_id = str(uuid.uuid4())

        logger.info(
            "pipeline_deep_scan_start",
            query=query,
            session_id=session_id,
            code_version="v5.1_memory",
        )

        try:
            # 1. Retrieve memory context (if memory service available)
            memory_context: MemoryContext | None = None
            if self._memory:
                try:
                    memory_context = await self._memory.retrieve_context(session_id, query)
                    logger.debug(
                        "memory_context_loaded",
                        session_id=session_id,
                        session_count=len(memory_context.session_interactions),
                        similar_count=len(memory_context.similar_interactions),
                    )
                except Exception as mem_err:
                    logger.warning("memory_retrieval_failed", error=str(mem_err))

            # 2. Get account schema for LLM planner context
            account_schema = await self._sql_repo.get_expense_category_names()

            # 3. Run orchestration with memory context and account schema
            def ignore_event(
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
                return None

            result = await self._orchestrator.run(
                query,
                ignore_event,
                account_schema=account_schema,
                memory_context=memory_context,
            )
            
            output_schema = result.output_schema or "general_advice"
            health = result.health or DataHealthReport.healthy()
            strategist_output = result.strategist_output
            
            # If provider is specified, re-synthesize with the specified provider
            if provider and strategist_output:
                from vestry.agents.strategist import StrategistAgent
                temp_strategist = StrategistAgent(provider=provider)
                strategist_output = await temp_strategist.synthesize(
                    scout=result.scout_payload,
                    quant=result.quant_payload,
                    issues=result.quant_payload.get("issues", []) if isinstance(result.quant_payload, dict) else [],
                    user_query=query,
                    memory_context=memory_context,
                    cfo_knowledge=result.cfo_knowledge or None,
                )
                strategist_output = strategist_output.model_dump()

            if health.is_critical():
                logger.info("pipeline_route_error")
                markdown = self._render_health_error(health)
                return ResultChunk(
                    markdown=markdown,
                    source_urls=[],
                )

            if health.needs_onboarding():
                logger.info("pipeline_route_onboarding")
                markdown = self._render_onboarding(health)
                return ResultChunk(
                    markdown=markdown,
                    source_urls=[],
                )

            if not strategist_output:
                raise RuntimeError("Strategist output missing from orchestrator result")

            markdown = strategist_output.get("markdown") or "Analysis complete."
            source_urls = strategist_output.get("source_urls") or []
            if not isinstance(source_urls, list):
                source_urls = []

            warning = health.get_warning_message()
            if warning:
                markdown = f"> {warning}\n\n{markdown}"

            total_duration = time.perf_counter() - start_time

            # Extract LaTeX formulas from Quant risk assessment
            formulas: dict[str, str] = {}
            if result.quant_report:
                from vestry.agents.quant.models import SpendingSimulationReport
                if isinstance(result.quant_report, SpendingSimulationReport):
                    if result.quant_report.risk_assessment:
                        formulas = result.quant_report.risk_assessment.formulas or {}

            # Build references for citation provenance tracking
            references = self._build_references(
                quant_report=result.quant_report,
                scout_payload=result.scout_payload,
            )
            
            # Serialize references to dicts for storage
            references_dicts = [ref.model_dump() for ref in references]

            # 3. Store interaction to memory (if memory service available)
            if self._memory:
                await self._store_interaction(
                    session_id=session_id,
                    query=query,
                    output_schema=output_schema,
                    tool_calls=result.tool_calls,
                    markdown=markdown,
                    source_urls=source_urls,
                    references=references_dicts,
                    formulas=formulas if formulas else None,
                    success=True,
                )

                # Store verification context for later /agents/verify calls
                quant_report_dict = (
                    result.quant_report.model_dump() if result.quant_report else None
                )
                try:
                    await self._memory.store_verification_context(
                        session_id=session_id,
                        quant_data=quant_report_dict,
                        scout_data=result.scout_payload,
                        references=references_dicts,
                        markdown=markdown,
                    )
                except Exception as vc_err:
                    logger.warning("verification_context_store_failed", error=str(vc_err))

            # 4. Success case learning: store high-confidence responses
            confidence = strategist_output.get("confidence")
            if isinstance(confidence, (int, float)) and confidence >= self.SUCCESS_CASE_CONFIDENCE_THRESHOLD:
                await self._store_success_case(
                    session_id=session_id,
                    query=query,
                    output_schema=output_schema,
                    tool_calls=result.tool_calls,
                    confidence=float(confidence),
                )

            logger.info(
                "pipeline_complete",
                duration_s=round(total_duration, 2),
                output_schema=output_schema,
                markdown_len=len(markdown),
                source_url_count=len(source_urls),
                session_id=session_id,
                confidence=confidence,
            )

            return ResultChunk(
                markdown=markdown,
                source_urls=source_urls,
                formulas=formulas,
                references=references,
            )

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            return ResultChunk(
                markdown=self._render_health_error(health),
                source_urls=[],
            )

    async def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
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
            # Phase 1: Orchestrator - data tools + output planning
            # skip_strategist=True → Strategist LLM deferred to streaming
            # ═══════════════════════════════════════════════════════════

            # Use provider-specific orchestrator if requested
            orchestrator_to_use = self._orchestrator
            if provider:
                from vestry.infrastructure.clients.langchain_llm import get_langchain_llm
                from vestry.orchestrator.agent import Orchestrator
                provider_llm = get_langchain_llm(provider)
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
                    skip_strategist=True,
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
                yield ResultChunk(
                    markdown=self._render_health_error(health),
                    source_urls=[],
                ).model_dump_json(exclude_none=True) + "\n"
                return

            if health.needs_onboarding():
                yield emit_log(
                    agent="orchestrator",
                    action="New user detected - rendering onboarding",
                    phase="complete",
                )
                yield ResultChunk(
                    markdown=self._render_onboarding(health),
                    source_urls=[],
                ).model_dump_json(exclude_none=True) + "\n"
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

            # Stream Strategist output token-by-token
            # Use provider-specific strategist if specified
            strategist_to_use = self._strategist
            if provider:
                from vestry.agents.strategist import StrategistAgent
                strategist_to_use = StrategistAgent(provider=provider)
            
            full_markdown = ""
            token_count = 0

            async for token in strategist_to_use.synthesize_stream(
                scout=scout_payload,
                quant=quant_payload,
                issues=quant_payload.get("issues", []),
                user_query=query,
                memory_context=memory_context,
                cfo_knowledge=result.cfo_knowledge or None,
            ):
                full_markdown += token
                token_count += 1
                yield TextStreamChunk(content=token).model_dump_json() + "\n"

            markdown = full_markdown.strip() or "Analysis complete."

            warning = health.get_warning_message()
            if warning:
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

            # Build references for citation provenance tracking
            references = self._build_references(
                quant_report=result.quant_report,
                scout_payload=result.scout_payload,
            )
            
            # Serialize references to dicts for storage
            references_dicts = [ref.model_dump() for ref in references]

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

            # Store interaction to memory
            if self._memory:
                await self._store_interaction(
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
                    success=True,
                )

                # Store verification context for later /agents/verify calls
                try:
                    await self._memory.store_verification_context(
                        session_id=session_id,
                        quant_data=quant_payload,
                        scout_data=scout_payload,
                        references=references_dicts,
                        markdown=markdown,
                    )
                except Exception as vc_err:
                    logger.warning("verification_context_store_failed", error=str(vc_err))

            yield complete_line

            # Final ResultChunk with complete markdown + citations + formulas
            # Frontend replaces streamed text with this authoritative version
            yield ResultChunk(
                markdown=markdown,
                source_urls=source_urls,
                formulas=formulas,
                references=references,
            ).model_dump_json(exclude_none=True) + "\n"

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
            yield ResultChunk(
                markdown=self._render_health_error(health),
                source_urls=[],
            ).model_dump_json(exclude_none=True) + "\n"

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
                    "created_at": i.created_at.isoformat(),
                }
                for i in reversed(interactions)
            ]
        except Exception as e:
            logger.warning("session_history_failed", error=str(e), session_id=session_id)
            return []

    async def _store_interaction(
        self,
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
        success: bool = True,
    ) -> None:
        """
        Store an interaction to memory for future context.

        Args:
            session_id: The session identifier
            query: Original user query
            output_schema: The output schema used
            tool_calls: List of tools that were called
            markdown: The markdown response content
            source_urls: Reference URLs for the response
            thinking_steps: Serialized LogChunk list for session history
            thinking_start_ms: Unix timestamp in milliseconds for thinking start
            references: DataReference list for citation provenance tracking
            formulas: LaTeX formulas from Quant calculations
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
                interaction_id=str(uuid.uuid4()),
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

        try:
            # Extract tool names from tool call records
            tools_used = [tc.name for tc in tool_calls if hasattr(tc, "name")]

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

    def _build_references(
        self,
        quant_report: QuantReport | SpendingSimulationReport | None,
        scout_payload: dict[str, Any] | None,
    ) -> list[DataReference]:
        """
        Build data references from orchestration result for citation provenance.
        
        Extracts key financial metrics from Quant reports and market data from Scout
        to enable frontend citation matching by (label, value, source) tuple.
        """
        collector = ReferenceCollector()
        
        # Import here to avoid circular imports at module level
        from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
        
        if isinstance(quant_report, SpendingSimulationReport):
            sim = quant_report.simulation
            
            # Simulation results
            if sim.liquid_assets_pre:
                collector.add_quant(
                    label="Liquid Assets",
                    value=f"HKD {sim.liquid_assets_pre:,.0f}",
                    api_endpoint="quant_simulate_spending",
                    raw_fields=["liquid_assets_pre"],
                )
            
            if sim.runway_pre_months != "Inf" and isinstance(sim.runway_pre_months, (int, float)):
                collector.add_calc(
                    label="Runway",
                    value=f"{sim.runway_pre_months:.1f} months",
                    calculation_method="Cashflow projection",
                )
            
            # Risk assessment metrics
            risk = quant_report.risk_assessment
            if risk:
                if risk.opportunity_cost_10yr:
                    collector.add_calc(
                        label="Opportunity Cost",
                        value=f"HKD {risk.opportunity_cost_10yr:,.0f}",
                        calculation_method="10-year compound growth at 7% annual return",
                    )
                if risk.concentration_ratio:
                    collector.add_calc(
                        label="Concentration Ratio",
                        value=f"{risk.concentration_ratio:.1%}",
                        calculation_method="Single expense / liquid assets",
                    )
                    
        elif isinstance(quant_report, QuantReport):
            metrics = quant_report.metrics
            
            # Net worth data
            if metrics.net_worth:
                nw = metrics.net_worth
                collector.add_quant(
                    label="Net Worth",
                    value=f"HKD {nw.net_worth:,.0f}",
                    api_endpoint="firefly_sql/get_net_worth",
                    raw_fields=["total_assets", "total_liabilities"],
                )
                collector.add_quant(
                    label="Total Assets",
                    value=f"HKD {nw.total_assets:,.0f}",
                    api_endpoint="firefly_sql/get_net_worth",
                    raw_fields=["total_assets"],
                )
                collector.add_quant(
                    label="Total Liabilities",
                    value=f"HKD {nw.total_liabilities:,.0f}",
                    api_endpoint="firefly_sql/get_net_worth",
                    raw_fields=["total_liabilities"],
                )
            
            # Runway
            if metrics.survival_runway:
                runway = metrics.survival_runway
                collector.add_calc(
                    label="Runway",
                    value=f"{runway.months:.1f} months",
                    calculation_method="Liquid assets / average monthly burn rate",
                )
            
            # Burn rate
            if metrics.burn_rate:
                burn = metrics.burn_rate
                collector.add_quant(
                    label="Burn Rate",
                    value=f"HKD {burn.mean:,.0f}/mo",
                    api_endpoint="firefly_sql/get_monthly_cashflow",
                    raw_fields=["avg_monthly_expense"],
                )
        
        # Scout market data
        if scout_payload:
            market_data = scout_payload.get("market_data") or {}
            for ticker, data in market_data.items():
                if isinstance(data, dict):
                    price = data.get("price") or data.get("current_price")
                    if price:
                        currency = data.get("currency", "USD")
                        collector.add_scout(
                            label=f"{ticker} Price",
                            value=f"{currency} {price:,.2f}" if isinstance(price, (int, float)) else str(price),
                            url=data.get("source_url") or f"https://finance.yahoo.com/quote/{ticker}",
                        )
            
            # Extracted price from web search
            extracted_price = scout_payload.get("extracted_price")
            if extracted_price:
                collector.add_scout(
                    label="Extracted Price",
                    value=str(extracted_price),
                    url=scout_payload.get("source_urls", [""])[0] if scout_payload.get("source_urls") else "",
                )
        
        return collector.get_references()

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


