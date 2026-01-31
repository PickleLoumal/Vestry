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
import json
import time
import uuid
from typing import TYPE_CHECKING, Any, AsyncGenerator

from langfuse import observe

from vestry.domain.health import DataHealthReport
from vestry.domain.interfaces import IGuardianAgent, IOrchestrator, IStrategistAgent
from vestry.logging import get_logger
from vestry.presentation.builders import SimulationContractBuilder
from vestry.presentation.presenters.router import PresenterRouter
from vestry.presentation.schemas.contracts import ResponseType
from vestry.presentation.schemas.streaming import ResultChunk
from vestry.presentation.schemas.widgets import WidgetResponse

if TYPE_CHECKING:
    from vestry.infrastructure.rag import Interaction, MemoryContext, MemoryService, RagStore

logger = get_logger(__name__)


class PipelineService:
    """Tool-driven analysis pipeline with Dependency Injection and Memory."""

    # Confidence threshold for success case learning
    SUCCESS_CASE_CONFIDENCE_THRESHOLD = 0.8

    def __init__(
        self,
        orchestrator: IOrchestrator,
        guardian_agent: IGuardianAgent,
        strategist_agent: IStrategistAgent,
        presenter_router: PresenterRouter | None = None,
        memory_service: MemoryService | None = None,
        rag_store: RagStore | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._guardian = guardian_agent
        self._strategist = strategist_agent
        self._presenter_router = presenter_router or PresenterRouter()
        self._memory = memory_service
        self._rag_store = rag_store

    def _parse_output_schema(self, value: str) -> ResponseType:
        try:
            return ResponseType(value)
        except Exception:
            return ResponseType.GENERAL_ADVICE

    @observe(name="pipeline_deep_scan")
    async def deep_scan(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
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

            # 2. Run orchestration with memory context
            result = await self._orchestrator.run(query, memory_context=memory_context)
            output_schema = self._parse_output_schema(result.output_schema)
            health = result.health or DataHealthReport.healthy()
            quant_report = result.quant_report
            strategist_output = result.strategist_output

            if health.is_critical():
                logger.info("pipeline_route_error")
                rendered = self._presenter_router.render_system_error(health)
                return ResultChunk(
                    response_type=ResponseType.GENERAL_ADVICE.value,
                    data=rendered.model_dump(),
                    contract_response=None,
                )

            if health.needs_onboarding():
                logger.info("pipeline_route_onboarding")
                rendered = self._presenter_router.render_onboarding(health)
                return ResultChunk(
                    response_type=ResponseType.GENERAL_ADVICE.value,
                    data=rendered.model_dump(),
                    contract_response=None,
                )

            if not strategist_output:
                raise RuntimeError("Strategist output missing from orchestrator result")

            widget_response: WidgetResponse | None = None
            contract_response: dict[str, Any] | None = None

            if output_schema == ResponseType.SIMULATION_MATRIX:
                from vestry.agents.quant.models import SpendingSimulationReport

                if not isinstance(quant_report, SpendingSimulationReport):
                    raise RuntimeError(
                        "Simulation output requires SpendingSimulationReport"
                    )

                contract = SimulationContractBuilder(
                    report=quant_report,
                    item_name="the item",
                ).build()
                contract_response = contract.model_dump(mode="json")
            else:
                widget_response = self._presenter_router.route_by_schema(
                    output_schema=output_schema,
                    quant_data=quant_report,
                    strategist_output=strategist_output,
                    health=health,
                )

            total_duration = time.perf_counter() - start_time

            # 3. Store interaction to memory (if memory service available)
            if self._memory:
                await self._store_interaction(
                    session_id=session_id,
                    query=query,
                    output_schema=output_schema.value,
                    tool_calls=result.tool_calls,
                    strategist_output=strategist_output,
                    widget_response=widget_response,
                    contract_response=contract_response,
                    success=True,
                )

            # 4. Success case learning: store high-confidence responses
            confidence = strategist_output.get("confidence")
            if isinstance(confidence, (int, float)) and confidence >= self.SUCCESS_CASE_CONFIDENCE_THRESHOLD:
                await self._store_success_case(
                    session_id=session_id,
                    query=query,
                    output_schema=output_schema.value,
                    tool_calls=result.tool_calls,
                    strategist_output=strategist_output,
                    confidence=float(confidence),
                )

            logger.info(
                "pipeline_complete",
                duration_s=round(total_duration, 2),
                output_schema=output_schema.value,
                widget_count=len(widget_response.layout.sections) if widget_response else 0,
                has_contract_response=contract_response is not None,
                session_id=session_id,
                confidence=confidence,
            )

            return ResultChunk(
                response_type=output_schema.value,
                data=widget_response.model_dump() if widget_response else {},
                contract_response=contract_response,
            )

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            rendered = self._presenter_router.render_system_error(health)
            return ResultChunk(
                response_type=ResponseType.GENERAL_ADVICE.value,
                data=rendered.model_dump(),
                contract_response=None,
            )

    async def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
        session_id: str | None = None,
    ) -> AsyncGenerator[str, None]:
        start_time = time.perf_counter()

        # Generate session_id if not provided
        if session_id is None:
            session_id = str(uuid.uuid4())

        def emit_event(
            event: str,
            agent: str,
            message: str,
            duration_ms: int | None = None,
            progress: float | None = None,
            metadata: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            elapsed = time.perf_counter() - start_time
            if progress is None:
                progress = min(1.0, elapsed / 8.0)

            return {
                "type": "event",
                "event": event,
                "agent": agent,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.%fZ", time.gmtime()),
                "duration_ms": duration_ms,
                "elapsed_ms": int(elapsed * 1000),
                "message": message,
                "progress": min(1.0, max(0.0, progress)),
                "metadata": metadata or {},
            }

        try:
            emit_start = time.perf_counter()
            yield json.dumps(
                emit_event(
                    "pipeline_start",
                    "System",
                    f"Starting analysis pipeline for: {query[:50]}...",
                    progress=0.0,
                    metadata={"query": query, "session_id": session_id},
                )
            ) + "\n"

            # Retrieve memory context (if available)
            memory_context: MemoryContext | None = None
            if self._memory:
                try:
                    memory_context = await self._memory.retrieve_context(session_id, query)
                    if not memory_context.is_empty:
                        yield json.dumps(
                            emit_event(
                                "memory_loaded",
                                "Memory",
                                f"Loaded {memory_context.total_interactions} past interactions",
                                progress=0.05,
                                metadata={
                                    "session_count": len(memory_context.session_interactions),
                                    "similar_count": len(memory_context.similar_interactions),
                                },
                            )
                        ) + "\n"
                except Exception as mem_err:
                    logger.warning("memory_retrieval_failed", error=str(mem_err))

            result = await self._orchestrator.run(query, memory_context=memory_context)
            plan_duration = int((time.perf_counter() - emit_start) * 1000)
            output_schema = self._parse_output_schema(result.output_schema)

            yield json.dumps(
                emit_event(
                    "pipeline_tools_complete",
                    "Orchestrator",
                    "Tool execution complete",
                    duration_ms=plan_duration,
                    progress=0.3,
                    metadata={"tool_calls": len(result.tool_calls)},
                )
            ) + "\n"

            health = result.health or DataHealthReport.healthy()
            quant_report = result.quant_report
            strategist_output = result.strategist_output

            if health.is_critical():
                yield json.dumps(
                    emit_event(
                        "pipeline_route_error",
                        "System",
                        "Data unavailable - rendering error state",
                        progress=1.0,
                    )
                ) + "\n"
                rendered = self._presenter_router.render_system_error(health)
                yield ResultChunk(
                    response_type=ResponseType.GENERAL_ADVICE.value,
                    data=rendered.model_dump(),
                    contract_response=None,
                ).model_dump_json() + "\n"
                return

            if health.needs_onboarding():
                yield json.dumps(
                    emit_event(
                        "pipeline_route_onboarding",
                        "System",
                        "New user detected - rendering onboarding",
                        progress=1.0,
                    )
                ) + "\n"
                rendered = self._presenter_router.render_onboarding(health)
                yield ResultChunk(
                    response_type=ResponseType.GENERAL_ADVICE.value,
                    data=rendered.model_dump(),
                    contract_response=None,
                ).model_dump_json() + "\n"
                return

            if not strategist_output:
                raise RuntimeError("Strategist output missing from orchestrator result")

            assemble_start = time.perf_counter()
            yield json.dumps(
                emit_event(
                    "pipeline_response_start",
                    "Strategist",
                    "Finalizing response...",
                    progress=0.6,
                )
            ) + "\n"

            widget_response: WidgetResponse | None = None
            contract_response: dict[str, Any] | None = None

            if output_schema == ResponseType.SIMULATION_MATRIX:
                from vestry.agents.quant.models import SpendingSimulationReport

                if not isinstance(quant_report, SpendingSimulationReport):
                    raise RuntimeError(
                        "Simulation output requires SpendingSimulationReport"
                    )

                contract = SimulationContractBuilder(
                    report=quant_report,
                    item_name="the item",
                ).build()
                contract_response = contract.model_dump(mode="json")
            else:
                widget_response = self._presenter_router.route_by_schema(
                    output_schema=output_schema,
                    quant_data=quant_report,
                    strategist_output=strategist_output,
                    health=health,
                )

            assemble_duration = int((time.perf_counter() - assemble_start) * 1000)
            yield json.dumps(
                emit_event(
                    "pipeline_response_complete",
                    "Strategist",
                    "Response ready",
                    duration_ms=assemble_duration,
                    progress=0.8,
                    metadata={"output_schema": output_schema.value},
                )
            ) + "\n"

            total_duration = time.perf_counter() - start_time

            # Store interaction to memory
            if self._memory:
                await self._store_interaction(
                    session_id=session_id,
                    query=query,
                    output_schema=output_schema.value,
                    tool_calls=result.tool_calls,
                    strategist_output=strategist_output,
                    widget_response=widget_response,
                    contract_response=contract_response,
                    success=True,
                )

            # Success case learning: store high-confidence responses
            confidence = strategist_output.get("confidence")
            if isinstance(confidence, (int, float)) and confidence >= self.SUCCESS_CASE_CONFIDENCE_THRESHOLD:
                await self._store_success_case(
                    session_id=session_id,
                    query=query,
                    output_schema=output_schema.value,
                    tool_calls=result.tool_calls,
                    strategist_output=strategist_output,
                    confidence=float(confidence),
                )

            yield json.dumps(
                emit_event(
                    "pipeline_complete",
                    "System",
                    f"Pipeline complete in {total_duration:.2f}s",
                    duration_ms=int(total_duration * 1000),
                    progress=1.0,
                    metadata={
                        "total_duration_s": round(total_duration, 2),
                        "widget_count": len(widget_response.layout.sections) if widget_response else 0,
                        "output_schema": output_schema.value,
                        "session_id": session_id,
                        "confidence": confidence,
                        "has_contract_response": contract_response is not None,
                    },
                )
            ) + "\n"

            yield ResultChunk(
                response_type=output_schema.value,
                data=widget_response.model_dump() if widget_response else {},
                contract_response=contract_response,
            ).model_dump_json() + "\n"

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            yield json.dumps(
                emit_event(
                    "pipeline_error",
                    "System",
                    f"Pipeline failed: {str(e)}",
                    progress=1.0,
                    metadata={"error": str(e), "error_type": type(e).__name__},
                )
            ) + "\n"
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            rendered = self._presenter_router.render_system_error(health)
            yield ResultChunk(
                response_type=ResponseType.GENERAL_ADVICE.value,
                data=rendered.model_dump(),
                contract_response=None,
            ).model_dump_json() + "\n"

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
        limit: int = 20,
    ) -> list[dict]:
        """
        Get conversation history for a specific session.

        Args:
            session_id: The session identifier.
            limit: Maximum number of interactions to return.

        Returns:
            List of interaction dicts with query, response_summary, and widget_response.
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
                    "widget_response": i.widget_response,
                    "contract_response": i.contract_response,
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
        strategist_output: dict[str, Any],
        widget_response: WidgetResponse | None = None,
        contract_response: dict[str, Any] | None = None,
        success: bool = True,
    ) -> None:
        """
        Store an interaction to memory for future context.

        Args:
            session_id: The session identifier
            query: Original user query
            output_schema: The output schema used
            tool_calls: List of tools that were called
            strategist_output: The strategist's synthesized output
            widget_response: The full WidgetResponse for UI restoration
            contract_response: The full Contract JSON for UI restoration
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
            tools_str = ", ".join(tools_used) if tools_used else "no tools"
            summary = f"Query: {query[:100]}\nTools used: {tools_str}\nOutput type: {output_schema}"

            # Convert WidgetResponse to dict for storage
            widget_response_dict = widget_response.model_dump() if widget_response else None

            interaction = Interaction(
                interaction_id=str(uuid.uuid4()),
                session_id=session_id,
                query=query,
                response_summary=summary,
                tools_used=tools_used,
                output_schema=output_schema,
                widget_response=widget_response_dict,
                contract_response=contract_response,
                success=success,
            )

            await self._memory.store_interaction(interaction)

            logger.debug(
                "interaction_stored",
                session_id=session_id,
                tools_used=tools_used,
                query_preview=query[:50],
                has_widget_response=widget_response is not None,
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
        strategist_output: dict[str, Any],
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
            strategist_output: The strategist's synthesized output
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


