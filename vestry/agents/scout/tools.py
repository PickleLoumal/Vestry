"""
Scout tools factory for LangGraph/LangChain tool calling.

This module mirrors ScoutMcpServer behavior with:
- Explicit *_impl functions reusable by non-LLM callers
- @tool closures that bind a ScoutAgent instance via factory injection
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel

from vestry.orchestrator.models import ScoutDirectives

if TYPE_CHECKING:
    from vestry.agents.scout import ScoutAgent


def _normalize_output(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__dict__"):
        return value.__dict__
    return value


async def scout_web_search_impl(
    agent: "ScoutAgent",
    query: str,
) -> Any:
    directives = ScoutDirectives(
        should_search=True,
        search_topic=query,
    )
    payload = await agent.execute(directives)
    return _normalize_output(payload)


async def scout_x_search_impl(
    agent: "ScoutAgent",
    query: str,
    x_focus: str = "",
) -> Any:
    directives = ScoutDirectives(
        should_search=True,
        search_topic=query,
        use_x_search=True,
        x_search_focus=x_focus,
    )
    payload = await agent.execute(directives)
    return _normalize_output(payload)


async def scout_market_snapshot_impl(
    agent: "ScoutAgent",
    tickers: list[str],
) -> Any:
    directives = ScoutDirectives(
        should_search=False,
        search_topic="",
        target_tickers=tickers,
    )
    payload = await agent.execute(directives)
    return _normalize_output(payload)


async def scout_macro_data_impl(agent: "ScoutAgent") -> Any:
    directives = ScoutDirectives(
        should_search=False,
        search_topic="",
        fetch_macro=True,
    )
    payload = await agent.execute(directives)
    return _normalize_output(payload)


async def scout_full_intelligence_impl(
    agent: "ScoutAgent",
    query: str = "",
    tickers: list[str] | None = None,
    fetch_macro: bool = False,
    use_x_search: bool = False,
    x_focus: str = "",
    use_agentic_mode: bool = False,
    max_turns: int = 5,
    should_search: bool | None = None,
) -> Any:
    if should_search is None:
        should_search = bool(query)

    directives = ScoutDirectives(
        should_search=should_search,
        search_topic=query,
        target_tickers=tickers or [],
        fetch_macro=fetch_macro,
        use_x_search=use_x_search,
        x_search_focus=x_focus,
        use_agentic_mode=use_agentic_mode,
        max_turns=max_turns,
    )
    payload = await agent.execute(directives)
    return _normalize_output(payload)


def create_scout_tools(agent: "ScoutAgent") -> list[BaseTool]:
    """Create all Scout tools with the provided agent instance bound by closure."""

    @tool
    async def scout_web_search(query: str) -> Any:
        """Search the web for real-time information, news, and pricing signals."""
        return await scout_web_search_impl(agent=agent, query=query)

    @tool
    async def scout_x_search(query: str, x_focus: str = "") -> Any:
        """Search X/Twitter for sentiment and social market signals."""
        return await scout_x_search_impl(agent=agent, query=query, x_focus=x_focus)

    @tool
    async def scout_market_snapshot(tickers: list[str]) -> Any:
        """Fetch real-time market data snapshot for one or more tickers."""
        return await scout_market_snapshot_impl(agent=agent, tickers=tickers)

    @tool
    async def scout_macro_data() -> Any:
        """Fetch macroeconomic indicators such as CPI, GDP, and rates."""
        return await scout_macro_data_impl(agent=agent)

    @tool
    async def scout_full_intelligence(
        query: str = "",
        tickers: list[str] | None = None,
        fetch_macro: bool = False,
        use_x_search: bool = False,
        x_focus: str = "",
        use_agentic_mode: bool = False,
        max_turns: int = 5,
        should_search: bool | None = None,
    ) -> Any:
        """Run combined intelligence gathering (search, market, macro) in one tool call."""
        return await scout_full_intelligence_impl(
            agent=agent,
            query=query,
            tickers=tickers,
            fetch_macro=fetch_macro,
            use_x_search=use_x_search,
            x_focus=x_focus,
            use_agentic_mode=use_agentic_mode,
            max_turns=max_turns,
            should_search=should_search,
        )

    return [
        scout_web_search,
        scout_x_search,
        scout_market_snapshot,
        scout_macro_data,
        scout_full_intelligence,
    ]

