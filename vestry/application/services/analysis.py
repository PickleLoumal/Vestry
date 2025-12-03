"""
Analysis Service.

Orchestrates multi-agent analysis pipelines.
"""

from __future__ import annotations

from typing import Any

from vestry.agents.pipeline import run_pipeline


class AnalysisService:
    """
    Service for orchestrating analysis operations.

    Coordinates Scout, Quant, Guardian, and Strategist agents.
    """

    async def deep_scan(
        self,
        portfolio: list[str] | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        """
        Run a comprehensive deep scan analysis.

        Args:
            portfolio: Optional list of portfolio tickers.
            query: User query for Scout to determine intent.

        Returns:
            Analysis results from the agent pipeline.
        """
        return await run_pipeline(
            portfolio=portfolio or [],
            query=query or "Portfolio and macro watch",
        )

