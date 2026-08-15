"""Market tool handlers backed by the shared quant market-data seam."""

from __future__ import annotations

from typing import Any

from vestry.ledger.business_date import ledger_business_date
from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.handlers.financial import (
    contractualize_financial_tool_result,
    resolve_financial_tool_context,
)


def _quant_tools():
    from vestry.agents.quant import tools

    return tools

# Fixed, number-free qualitative phrases. These become the model-visible summary
# once these tools are projected to evidence-only, so they must contain no
# visible quantities under the attribution parser.
_MARKET_SUMMARY_TEXT_BASE: dict[str, str] = {
    "market_snapshot": (
        "Latest market quote snapshot retrieved for the requested tickers."
    ),
    "market_fx_rates": (
        "Foreign exchange cross-rates retrieved for the requested base currency."
    ),
    "market_quote_history": (
        "Latest quote and historical trend summary retrieved in one market-data request."
    ),
    "market_historical_returns": (
        "Historical return series retrieved for the requested tickers."
    ),
}


def _market_summary_text(tool_name: str) -> str:
    """Return a SHORT, qualitative, number-free summary for a market tool.

    Pure and deterministic: never interpolates a numeric field, so the phrase
    stays safe to surface once the tool output is projected to evidence-only.
    """
    return _MARKET_SUMMARY_TEXT_BASE.get(
        tool_name, "Market data retrieved from the market-data stack."
    )


def build_market_handlers(quant_agent) -> dict[str, Any]:
    async def market_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        # Keep the public quote-only contract while bypassing Scout/OpenBB's
        # slower provider chain. Quote and history tools now share the same
        # direct Yahoo request, cache, and single-flight mechanism.
        result = await _quant_tools().market_quote_history_impl(
            agent=quant_agent,
            tickers=arguments.get("tickers", []),
            period="1mo",
        )
        if not isinstance(result, dict):
            result = {"market_data": result}
        enriched = _attach_evidence("market_snapshot", result)
        if not enriched.get("evidence"):
            raise RuntimeError("Market snapshot returned no verifiable evidence")
        enriched["summary_text"] = _market_summary_text("market_snapshot")
        return enriched

    async def market_fx_rates(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().market_fx_rates_impl(
            agent=quant_agent, **arguments
        )
        enriched = _attach_evidence("market_fx_rates", result)
        enriched["summary_text"] = _market_summary_text("market_fx_rates")
        return enriched

    async def market_macro_indicators(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
            require_as_of=True,
        )
        if context.as_of != ledger_business_date().isoformat():
            raise ValueError(
                "market_macro_indicators only serves the current business date"
            )
        result = await _quant_tools().market_macro_indicators_impl(
            agent=quant_agent,
            reporting_currency=context.reporting_currency,
            **arguments,
        )
        contracted = contractualize_financial_tool_result(
            tool_name="market_macro_indicators",
            arguments=arguments,
            result=result,
            context=context,
        )
        enriched = _attach_evidence("market_macro_indicators", contracted)
        if not enriched.get("evidence"):
            raise RuntimeError("Macro indicators returned no verifiable evidence")
        return enriched

    async def market_quote_history(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().market_quote_history_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"market_data": result}
        enriched = _attach_evidence("market_quote_history", result)
        if not enriched.get("evidence"):
            raise RuntimeError("Market quote/history returned no verifiable evidence")
        enriched["summary_text"] = _market_summary_text("market_quote_history")
        return enriched

    async def market_historical_returns(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().market_historical_returns_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"data": result}
        payload = {
            "period": str(arguments.get("period") or "5y"),
            "returns": result,
        }
        enriched = _attach_evidence("market_historical_returns", payload)
        if not enriched.get("evidence"):
            raise RuntimeError("Historical returns returned no verifiable evidence")
        enriched["summary_text"] = _market_summary_text("market_historical_returns")
        return enriched

    return {
        "market_snapshot": market_snapshot,
        "market_fx_rates": market_fx_rates,
        "market_macro_indicators": market_macro_indicators,
        "market_quote_history": market_quote_history,
        "market_historical_returns": market_historical_returns,
    }
