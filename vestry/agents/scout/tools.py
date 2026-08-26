"""
Scout tools factory for the Responses-native orchestrator.

This module exposes:
- Explicit `*_impl` helpers reusable by non-LLM callers
- `BaseTool` wrappers that bind a `ScoutAgent` via factory injection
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


async def scout_market_snapshot_impl(
    agent: ScoutAgent,
    tickers: list[str],
) -> Any:
    directives = ScoutDirectives(target_tickers=tickers)
    payload = await agent.execute(directives)
    return _normalize_output(payload)


async def scout_macro_data_impl(agent: ScoutAgent) -> Any:
    directives = ScoutDirectives(fetch_macro=True)
    payload = await agent.execute(directives)
    return _normalize_output(payload)


def create_scout_tools(agent: ScoutAgent) -> list[BaseTool]:
    """Create Scout's market-data tools with the agent bound by closure."""

    @tool
    async def scout_market_snapshot(tickers: list[str]) -> Any:
        """Fetch real-time market data snapshot for one or more tickers."""
        return await scout_market_snapshot_impl(agent=agent, tickers=tickers)

    @tool
    async def scout_macro_data() -> Any:
        """Fetch macroeconomic indicators such as CPI, GDP, and rates."""
        return await scout_macro_data_impl(agent=agent)

    return [
        scout_market_snapshot,
        scout_macro_data,
    ]
