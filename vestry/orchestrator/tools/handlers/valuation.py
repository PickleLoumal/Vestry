"""Valuation tool handlers (per-domain factory)."""

from __future__ import annotations

from typing import Any

from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.handlers.financial import (
    contractualize_financial_tool_result,
    resolve_financial_tool_context,
)


def _quant_tools():
    from vestry.agents.quant import tools

    return tools


def build_valuation_handlers(quant_agent) -> dict[str, Any]:
    async def valuation_debt_score(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().valuation_debt_score_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("valuation_debt_score", result)

    async def valuation_prepay_vs_invest(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
            require_as_of=True,
        )
        result = await _quant_tools().valuation_prepay_vs_invest_impl(
            agent=quant_agent,
            reporting_currency=context.reporting_currency,
            **arguments,
        )
        contracted = contractualize_financial_tool_result(
            tool_name="valuation_prepay_vs_invest",
            arguments=arguments,
            result=result,
            context=context,
        )
        return _attach_evidence("valuation_prepay_vs_invest", contracted)

    return {
        "valuation_debt_score": valuation_debt_score,
        "valuation_prepay_vs_invest": valuation_prepay_vs_invest,
    }
