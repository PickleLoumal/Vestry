"""
Financial Modeling Engines for QuantAgent.

This package contains professional-grade financial calculation engines
that replace hardcoded mathematical formulas with industry-standard libraries.

Architecture:
- ValuationEngine: Debt analysis, DSCR, amortization (numpy-financial, mortgage)
- MarketDataEngine: Real-time FX rates, macro data (OpenBB bridge)
- RiskModelEngine: Portfolio risk, CVaR, stress testing (Riskfolio-Lib)
- CashFlowEngine: Multi-scenario projections, runway modeling (Cashflower)
- ScoringEngine: Sigmoid mapping, geometric mean confidence (scipy)
"""

from vestry.agents.quant.engines.cashflow import CashFlowEngine
from vestry.agents.quant.engines.market_data import MarketDataEngine
from vestry.agents.quant.engines.risk_model import RiskModelEngine
from vestry.agents.quant.engines.scoring import (
    ScoringEngine,
    calculate_burn_stats,
    detect_anomalies,
)
from vestry.agents.quant.engines.valuation import ValuationEngine

__all__ = [
    "ValuationEngine",
    "MarketDataEngine",
    "RiskModelEngine",
    "CashFlowEngine",
    "ScoringEngine",
    # Convenience re-exports for backward compatibility
    "calculate_burn_stats",
    "detect_anomalies",
]

