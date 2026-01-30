"""
Pipeline Service (v5.0 - Tool-Driven Architecture).

Flow: User Query -> Orchestrator (RAG + MCP tools) -> Strategist -> Presenter
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncGenerator

from langfuse import observe

from vestry.domain.health import DataHealthReport
from vestry.domain.interfaces import IGuardianAgent, IOrchestrator, IStrategistAgent
from vestry.logging import get_logger
from vestry.presentation.presenters.router import PresenterRouter
from vestry.presentation.schemas.contracts import ResponseType
from vestry.presentation.schemas.widgets import WidgetResponse

logger = get_logger(__name__)


class PipelineService:
    """Tool-driven analysis pipeline with Dependency Injection."""

    def __init__(
        self,
        orchestrator: IOrchestrator,
        guardian_agent: IGuardianAgent,
        strategist_agent: IStrategistAgent,
        presenter_router: PresenterRouter | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._guardian = guardian_agent
        self._strategist = strategist_agent
        self._presenter_router = presenter_router or PresenterRouter()

    def _parse_output_schema(self, value: str) -> ResponseType:
        try:
            return ResponseType(value)
        except Exception:
            return ResponseType.GENERAL_ADVICE

    @observe(name="pipeline_deep_scan")
    async def deep_scan(
        self,
        query: str = "Portfolio and macro watch",
    ) -> WidgetResponse:
        start_time = time.perf_counter()
        logger.info("pipeline_deep_scan_start", query=query, code_version="v5.0_tool_driven")

        try:
            result = await self._orchestrator.run(query)
            output_schema = self._parse_output_schema(result.output_schema)
            health = result.health or DataHealthReport.healthy()
            quant_report = result.quant_report
            scout_payload = result.scout_payload

            if health.is_critical():
                logger.info("pipeline_route_error")
                return self._presenter_router.render_system_error(health)

            if health.needs_onboarding():
                logger.info("pipeline_route_onboarding")
                return self._presenter_router.render_onboarding(health)

            quant_dict: dict[str, Any] = {}
            if quant_report:
                quant_dict = quant_report.model_dump()
                quant_dict = self._guardian.guard(quant_dict)

            strategist_result = await self._strategist.synthesize(
                scout=scout_payload,
                quant=quant_dict,
                output_schema=output_schema,
                issues=quant_dict.get("issues", []),
                user_query=query,
            )
            strategist_output = strategist_result.model_dump()

            response = self._presenter_router.route_by_schema(
                output_schema=output_schema,
                quant_data=quant_report,
                strategist_output=strategist_output,
                health=health,
            )

            total_duration = time.perf_counter() - start_time
            logger.info(
                "pipeline_complete",
                duration_s=round(total_duration, 2),
                output_schema=output_schema.value,
                widget_count=len(response.layout.sections),
            )

            return response

        except Exception as e:
            logger.exception("pipeline_critical_failure", error=str(e))
            health = DataHealthReport.unavailable(
                failed_sources=["pipeline"],
                error=str(e),
            )
            return self._presenter_router.render_system_error(health)

    async def deep_scan_stream(
        self,
        query: str = "Portfolio and macro watch",
    ) -> AsyncGenerator[str, None]:
        start_time = time.perf_counter()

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
                    metadata={"query": query},
                )
            ) + "\n"

            result = await self._orchestrator.run(query)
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
            scout_payload = result.scout_payload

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
                yield json.dumps({"type": "result", "data": rendered.model_dump()}) + "\n"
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
                yield json.dumps({"type": "result", "data": rendered.model_dump()}) + "\n"
                return

            quant_dict: dict[str, Any] = {}
            if quant_report:
                quant_dict = quant_report.model_dump()
                quant_dict = self._guardian.guard(quant_dict)

            strategist_start = time.perf_counter()
            yield json.dumps(
                emit_event(
                    "pipeline_strategist_start",
                    "Strategist",
                    "Synthesizing recommendations...",
                    progress=0.6,
                )
            ) + "\n"

            strategist_result = await self._strategist.synthesize(
                scout=scout_payload,
                quant=quant_dict,
                output_schema=output_schema,
                issues=quant_dict.get("issues", []),
                user_query=query,
            )
            strategist_output = strategist_result.model_dump()
            strategist_duration = int((time.perf_counter() - strategist_start) * 1000)

            yield json.dumps(
                emit_event(
                    "pipeline_strategist_complete",
                    "Strategist",
                    "Analysis complete",
                    duration_ms=strategist_duration,
                    progress=0.8,
                    metadata={"output_schema": output_schema.value},
                )
            ) + "\n"

            response = self._presenter_router.route_by_schema(
                output_schema=output_schema,
                quant_data=quant_report,
                strategist_output=strategist_output,
                health=health,
            )

            total_duration = time.perf_counter() - start_time
            yield json.dumps(
                emit_event(
                    "pipeline_complete",
                    "System",
                    f"Pipeline complete in {total_duration:.2f}s",
                    duration_ms=int(total_duration * 1000),
                    progress=1.0,
                    metadata={
                        "total_duration_s": round(total_duration, 2),
                        "widget_count": len(response.layout.sections),
                        "output_schema": output_schema.value,
                    },
                )
            ) + "\n"

            yield json.dumps({"type": "result", "data": response.model_dump()}) + "\n"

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
            yield json.dumps({"type": "result", "data": rendered.model_dump()}) + "\n"

    async def _cleanup(self) -> None:
        """Clean up agent resources with error handling."""
        cleanup_tasks = [
            self._orchestrator.close(),
            self._strategist.close(),
        ]
        results = await asyncio.gather(*cleanup_tasks, return_exceptions=True)
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.warning("cleanup_task_failed", task_index=i, error=str(result))


