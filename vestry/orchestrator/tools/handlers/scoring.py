"""Scoring tool handlers (per-domain factory)."""

from __future__ import annotations

from typing import Any

from vestry.orchestrator.tools.evidence import _attach_evidence


def _quant_tools():
    from vestry.agents.quant import tools

    return tools


def build_scoring_handlers(quant_agent) -> dict[str, Any]:
    async def scoring_anomaly_detection(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().scoring_anomaly_detection_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"anomalies": result}
        return _attach_evidence("scoring_anomaly_detection", result)

    async def scoring_burn_stats(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await _quant_tools().scoring_burn_stats_impl(
            agent=quant_agent, **arguments
        )
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_evidence("scoring_burn_stats", result)

    return {
        "scoring_anomaly_detection": scoring_anomaly_detection,
        "scoring_burn_stats": scoring_burn_stats,
    }
