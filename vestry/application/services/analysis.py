"""
Analysis Service.

Orchestrates multi-agent analysis pipelines with Dependency Injection.

    v6.0 Architecture:
    - deep_scan(): Returns ResultChunk with markdown payload
    - deep_scan_stream(): Streaming analysis with progress events
"""

from __future__ import annotations

from typing import TYPE_CHECKING, AsyncGenerator, Literal

from vestry.domain.interfaces import IPipelineService

if TYPE_CHECKING:
    from vestry.presentation.schemas.streaming import ResultChunk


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
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
    ) -> ResultChunk:
        """
        Run deep scan analysis with intent-driven routing.

        v6.0 Architecture:
        - Orchestrator selects tools dynamically
        - Returns ResultChunk with markdown payload
        - Session-based conversation memory for context continuity

        Args:
            query: User query for analysis.
            session_id: Optional session identifier for conversation memory.
            provider: Optional LLM provider override ('xai' or 'gemini').

        Returns:
            ResultChunk with markdown content and source URLs.
        """
        return await self._pipeline.deep_scan(
            query=query or "Financial overview",
            session_id=session_id,
            provider=provider,
        )

    def deep_scan_stream(
        self,
        query: str | None = None,
        session_id: str | None = None,
        provider: Literal["xai", "gemini"] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Run deep scan with streaming events.

        Args:
            query: User query for analysis.
            session_id: Optional session identifier for conversation memory.
            provider: Optional LLM provider override ('xai' or 'gemini').

        Returns:
            AsyncGenerator[str, None]: NDJSON stream of events and final result.
        """
        return self._pipeline.deep_scan_stream(
            query=query or "Financial overview",
            session_id=session_id,
            provider=provider,
        )

    async def get_sessions(self, limit: int = 100) -> list[str]:
        """
        Get list of active session IDs.

        Args:
            limit: Maximum number of sessions to return.

        Returns:
            List of session IDs.
        """
        return await self._pipeline.get_sessions(limit=limit)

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
            List of interaction dicts with query and response_summary.
        """
        return await self._pipeline.get_session_history(
            session_id=session_id,
            limit=limit,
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
    from vestry.agents.strategist import StrategistAgent
    from vestry.application.services.pipeline import PipelineService
    from vestry.orchestrator import Orchestrator

    pipeline = PipelineService(
        orchestrator=Orchestrator(),
        guardian_agent=GuardianAgent(),
        strategist_agent=StrategistAgent(),
    )

    return AnalysisService(pipeline_service=pipeline)
