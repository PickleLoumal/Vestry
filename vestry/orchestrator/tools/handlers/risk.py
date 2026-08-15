"""Risk tool handlers (per-domain factory)."""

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


def build_risk_handlers(quant_agent) -> dict[str, Any]:
    async def risk_portfolio_analysis(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().risk_portfolio_analysis_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("risk_portfolio_analysis", result)

    async def risk_optimize_allocation(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().risk_optimize_allocation_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("risk_optimize_allocation", result)

    async def risk_stress_test(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().risk_stress_test_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("risk_stress_test", result)

    async def risk_analyze_drawdown(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_financial_tool_context(
            quant_agent,
            as_of=arguments.get("as_of"),
            require_as_of=True,
        )
        result = await _quant_tools().risk_analyze_drawdown_impl(
            agent=quant_agent,
            reporting_currency=context.reporting_currency,
            **arguments,
        )
        contracted = contractualize_financial_tool_result(
            tool_name="risk_analyze_drawdown",
            arguments=arguments,
            result=result,
            context=context,
        )
        return _attach_evidence("risk_analyze_drawdown", contracted)

    return {
        "risk_portfolio_analysis": risk_portfolio_analysis,
        "risk_optimize_allocation": risk_optimize_allocation,
        "risk_stress_test": risk_stress_test,
        "risk_analyze_drawdown": risk_analyze_drawdown,
    }
