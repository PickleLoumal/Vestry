"""
Analysis Service.

Orchestrates multi-agent analysis pipelines with Dependency Injection.

v4.0 Architecture:
- deep_scan(): Returns WidgetResponse with intent-driven routing
- deep_scan_stream(): Streaming analysis with progress events
"""

from __future__ import annotations

from typing import TYPE_CHECKING, AsyncGenerator

from vestry.domain.interfaces import IPipelineService

if TYPE_CHECKING:
    from vestry.presentation.schemas.widgets import WidgetResponse


class AnalysisService:
    """
    Service for orchestrating analysis operations.

    Coordinates Scout, Quant, Guardian, and Strategist agents
    via the injected PipelineService.

    Design Note:
    - This service depends on the IPipelineService interface
    - Concrete implementation is injected via constructor (DIP)
    - This enables easy mocking for unit tests
    """

    def __init__(self, pipeline_service: IPipelineService) -> None:
        """
        Initialize with injected dependencies.

        Args:
            pipeline_service: The analysis pipeline to use.
        """
        self._pipeline = pipeline_service

    async def deep_scan(
        self,
        query: str | None = None,
    ) -> WidgetResponse:
        """
        Run deep scan analysis with intent-driven routing.

        v4.0 Architecture:
        - Uses taxonomy.required_agents to skip unnecessary agents
        - Uses taxonomy.output_schema to route to correct Presenter
        - Returns WidgetResponse with layout and widgets

        Args:
            query: User query for analysis.

        Returns:
            WidgetResponse with layout and widgets.
        """
        return await self._pipeline.deep_scan(
            query=query or "Financial overview",
        )

    def deep_scan_stream(
        self,
        query: str | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Run deep scan with streaming events.

        Args:
            query: User query for analysis.

        Returns:
            AsyncGenerator[str, None]: NDJSON stream of events and final result.
        """
        return self._pipeline.deep_scan_stream(
            query=query or "Financial overview",
        )


# =====================================================
# Factory Function
# =====================================================


def create_analysis_service() -> AnalysisService:
    """
    Factory function to create AnalysisService with default implementations.

    This function exists for quick setup and testing.
    For production, prefer explicit DI via constructor.

    Returns:
        AnalysisService with concrete agent implementations.
    """
    from vestry.agents.guardian import GuardianAgent
    from vestry.agents.quant import QuantAgent
    from vestry.agents.scout import ScoutAgent
    from vestry.agents.strategist import StrategistAgent
    from vestry.application.services.pipeline import PipelineService
    from vestry.orchestrator import Orchestrator

    pipeline = PipelineService(
        orchestrator=Orchestrator(),
        scout_agent=ScoutAgent(),
        quant_agent=QuantAgent(),
        guardian_agent=GuardianAgent(),
        strategist_agent=StrategistAgent(),
    )

    return AnalysisService(pipeline_service=pipeline)
