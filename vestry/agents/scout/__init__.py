"""
Scout Agent - The Disciplined Falcon.

External intelligence gathering agent for real-time market data,
financial news, and research synthesis.

Architecture (v2.2 - x.ai Native):
    - **Directive-Based**: Receives explicit search directives from Orchestrator
    - **Cost-Controlled**: Early return if no search needed; TTL caching
    - **Multi-Source**: x.ai Agent Tools (primary) with DuckDuckGo fallback
    - **Grounded Search**: All claims backed by source citations

Components:
    ScoutAgent:
        Main agent class. Executes search directives and synthesizes results.

    ScoutTask:
        Task definition model specifying what to search for.

    cache:
        TTL-based cache to avoid redundant searches within sessions.

    llm:
        IntelligenceSynthesizer for combining search results into insights.

    memory:
        Session memory for context-aware follow-up queries.

    models:
        Pydantic models: ScoutTask, SearchResult, IntelligencePayload, Signal.

    sources:
        Search client implementations:
        - XAISearchClient: x.ai Agent Tools (grounded, cited)
        - DuckDuckGoSearchClient: Free fallback
        - AsyncMarketDataClient: Real-time stock quotes

Cost Control:
    Scout is expensive (API calls per search). The Orchestrator provides
    `skip_search=True` when the query can be answered from cached/local data.

Example:
    Directive-based execution::

        from vestry.agents.scout import ScoutAgent
        from vestry.orchestrator.models import ScoutDirectives

        agent = ScoutAgent()
        result = await agent.execute(
            ScoutDirectives(
                tickers=["AAPL", "MSFT"],
                research_queries=["Apple Q4 earnings outlook"],
                skip_search=False,
            )
        )
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agent import ScoutAgent
    from .models import ScoutTask


def __getattr__(name: str) -> Any:
    if name == "ScoutAgent":
        from .agent import ScoutAgent

        return ScoutAgent
    if name == "ScoutTask":
        from .models import ScoutTask

        return ScoutTask
    raise AttributeError(name)

__all__ = ["ScoutAgent", "ScoutTask"]
