"""
Financial Modeling Engines for QuantAgent.

This package contains professional-grade financial calculation engines
that replace hardcoded mathematical formulas with industry-standard libraries.

Architecture:
- ValuationEngine: Debt analysis, DSCR, amortization (numpy-financial, mortgage)
- MarketDataEngine: Real-time FX rates, macro data (OpenBB bridge)
- RiskModelEngine: Portfolio risk, CVaR, stress testing (Riskfolio-Lib)
- CashFlowEngine: Deterministic runway projections and stochastic risk metrics
- ScoringEngine: Sigmoid mapping, geometric mean confidence (scipy)
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.agents.quant.engines.cashflow import CashFlowEngine
    from vestry.agents.quant.engines.market_data import MarketDataEngine
    from vestry.agents.quant.engines.risk_model import RiskModelEngine
    from vestry.agents.quant.engines.scoring import (
        ScoringEngine,
        calculate_burn_stats,
        detect_anomalies,
    )
    from vestry.agents.quant.engines.valuation import ValuationEngine

_EXPORTS = {
    "CashFlowEngine": ("vestry.agents.quant.engines.cashflow", "CashFlowEngine"),
    "MarketDataEngine": (
        "vestry.agents.quant.engines.market_data",
        "MarketDataEngine",
    ),
    "RiskModelEngine": (
        "vestry.agents.quant.engines.risk_model",
        "RiskModelEngine",
    ),
    "ScoringEngine": ("vestry.agents.quant.engines.scoring", "ScoringEngine"),
    "calculate_burn_stats": (
        "vestry.agents.quant.engines.scoring",
        "calculate_burn_stats",
    ),
    "detect_anomalies": (
        "vestry.agents.quant.engines.scoring",
        "detect_anomalies",
    ),
    "ValuationEngine": (
        "vestry.agents.quant.engines.valuation",
        "ValuationEngine",
    ),
}


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attribute_name = target
    value = getattr(import_module(module_name), attribute_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted((*globals(), *_EXPORTS))

__all__ = [
    "CashFlowEngine",
    "MarketDataEngine",
    "RiskModelEngine",
    "ScoringEngine",
    "ValuationEngine",
    # Convenience re-exports for backward compatibility
    "calculate_burn_stats",
    "detect_anomalies",
]
