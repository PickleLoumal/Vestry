"""
Analysis Service.

Orchestrates multi-agent analysis pipelines with Dependency Injection.

    Current architecture:
    - deep_scan_stream(): Streaming analysis with progress events
"""

from __future__ import annotations

from typing import Any, AsyncGenerator, Literal

from vestry.domain.interfaces import IPipelineService


def _normalize_session_history_item(item: dict[str, Any]) -> dict[str, Any]:
    """
    Stable API shape for mixed legacy (markdown + references) and structured rows.

    Ensures list/dict defaults and a single display markdown fallback.
    """
    facts = item.get("facts")
    formula_fact_ids = item.get("formula_fact_ids")
    markdown_compat = item.get("markdown_compat")
    markdown = item.get("markdown")
    display = markdown_compat if markdown_compat else (markdown or "")
    return {
        **item,
        "document": item.get("document"),
        "facts": facts if facts is not None else [],
        "formula_fact_ids": formula_fact_ids if formula_fact_ids is not None else {},
        "stream_version": item.get("stream_version"),
        "markdown_compat": markdown_compat,
        "display_markdown": display,
    }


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
        raw = await self._pipeline.get_session_history(
            session_id=session_id,
            limit=limit,
        )
        return [_normalize_session_history_item(dict(row)) for row in raw]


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
