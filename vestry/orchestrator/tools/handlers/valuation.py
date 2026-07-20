"""Valuation tool handlers (per-domain factory)."""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.tools import (
    valuation_debt_score_impl,
    valuation_prepay_vs_invest_impl,
)
from vestry.orchestrator.tools.evidence import _attach_evidence


def build_valuation_handlers(quant_agent) -> dict[str, Any]:
    async def valuation_debt_score(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await valuation_debt_score_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("valuation_debt_score", result)

    async def valuation_prepay_vs_invest(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await valuation_prepay_vs_invest_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("valuation_prepay_vs_invest", result)

    return {
        "valuation_debt_score": valuation_debt_score,
        "valuation_prepay_vs_invest": valuation_prepay_vs_invest,
    }
