"""Cashflow tool handlers (per-domain factory)."""

from __future__ import annotations

from typing import Any

from vestry.orchestrator.tools.evidence import _attach_evidence


def _quant_tools():
    from vestry.agents.quant import tools

    return tools


def build_cashflow_handlers(quant_agent) -> dict[str, Any]:
    async def cashflow_project_runway(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().cashflow_project_runway_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("cashflow_project_runway", result)

    async def cashflow_simulate_life_event(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().cashflow_simulate_life_event_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("cashflow_simulate_life_event", result)

    async def cashflow_bankruptcy_prob(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().cashflow_bankruptcy_prob_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("cashflow_bankruptcy_prob", result)

    return {
        "cashflow_project_runway": cashflow_project_runway,
        "cashflow_simulate_life_event": cashflow_simulate_life_event,
        "cashflow_bankruptcy_prob": cashflow_bankruptcy_prob,
    }
