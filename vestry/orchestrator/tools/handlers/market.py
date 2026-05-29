"""Market tool handlers (per-domain factory).

``market_snapshot`` is backed by the scout agent; the remaining market tools are
backed by the quant agent.
"""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.tools import (
    market_fx_rates_impl,
    market_historical_returns_impl,
    market_macro_indicators_impl,
)
from vestry.agents.scout.tools import scout_market_snapshot_impl
from vestry.orchestrator.tools.facts import _attach_facts


def build_market_handlers(quant_agent, scout_agent) -> dict[str, Any]:
    async def market_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await scout_market_snapshot_impl(agent=scout_agent, **arguments)
        if not isinstance(result, dict):
            result = {"market_data": result}
        return _attach_facts("market_snapshot", result)

    async def market_fx_rates(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_fx_rates_impl(agent=quant_agent, **arguments)
        return _attach_facts("market_fx_rates", result)

    async def market_macro_indicators(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_macro_indicators_impl(agent=quant_agent)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("market_macro_indicators", result)

    async def market_historical_returns(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_historical_returns_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"data": result}
        return _attach_facts("market_historical_returns", result)

    return {
        "market_snapshot": market_snapshot,
        "market_fx_rates": market_fx_rates,
        "market_macro_indicators": market_macro_indicators,
        "market_historical_returns": market_historical_returns,
    }
