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

# Fixed, number-free qualitative phrases. These become the model-visible summary
# once these tools are projected to facts-only, so they must contain zero
# extractable numbers (verified via number_extraction.extract_numbers).
_MARKET_SUMMARY_TEXT_BASE: dict[str, str] = {
    "market_snapshot": (
        "Latest market quote snapshot retrieved for the requested tickers."
    ),
    "market_fx_rates": (
        "Foreign exchange cross-rates retrieved for the requested base currency."
    ),
    "market_macro_indicators": (
        "Macroeconomic context indicators retrieved from the market-data stack."
    ),
    "market_historical_returns": (
        "Historical return series retrieved for the requested tickers."
    ),
}


def _market_summary_text(tool_name: str) -> str:
    """Return a SHORT, qualitative, number-free summary for a market tool.

    Pure and deterministic: never interpolates a numeric field, so the phrase
    stays safe to surface once the tool output is projected to facts-only.
    """
    return _MARKET_SUMMARY_TEXT_BASE.get(
        tool_name, "Market data retrieved from the market-data stack."
    )


def build_market_handlers(quant_agent, scout_agent) -> dict[str, Any]:
    async def market_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await scout_market_snapshot_impl(agent=scout_agent, **arguments)
        if not isinstance(result, dict):
            result = {"market_data": result}
        enriched = _attach_facts("market_snapshot", result)
        enriched["summary_text"] = _market_summary_text("market_snapshot")
        return enriched

    async def market_fx_rates(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_fx_rates_impl(agent=quant_agent, **arguments)
        enriched = _attach_facts("market_fx_rates", result)
        enriched["summary_text"] = _market_summary_text("market_fx_rates")
        return enriched

    async def market_macro_indicators(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_macro_indicators_impl(agent=quant_agent)
        if not isinstance(result, dict):
            result = {"result": result}
        enriched = _attach_facts("market_macro_indicators", result)
        enriched["summary_text"] = _market_summary_text("market_macro_indicators")
        return enriched

    async def market_historical_returns(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_historical_returns_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"data": result}
        enriched = _attach_facts("market_historical_returns", result)
        enriched["summary_text"] = _market_summary_text("market_historical_returns")
        return enriched

    return {
        "market_snapshot": market_snapshot,
        "market_fx_rates": market_fx_rates,
        "market_macro_indicators": market_macro_indicators,
        "market_historical_returns": market_historical_returns,
    }
