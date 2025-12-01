"""
Reporting helpers for QuantAgent.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple, Optional


def build_report(
    expenses: List[Tuple[str, str]],
    incomes: List[Tuple[str, str]],
    cash_flow: List[Dict[str, float]],
    burn_stats: Dict[str, Any],
    runway: Dict[str, Any],
    shock_case: Dict[str, Any],
    anomalies: Dict[str, Any],
    tx_count: int,
    net_worth: Optional[Dict[str, Any]] = None,
    monte_carlo: Optional[Dict[str, Any]] = None,
    rebalancing: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assemble a structured report for Strategist consumption."""
    metrics = {
        "top_expenses": expenses[:10],
        "income_summary": incomes[:10],
        "cash_flow": cash_flow,
        "burn_rate": burn_stats,
        "survival_runway": runway,
        "shock_case": shock_case,
        "anomalies": anomalies,
    }
    
    if net_worth:
        metrics["net_worth"] = net_worth
    if monte_carlo:
        metrics["monte_carlo"] = monte_carlo
    if rebalancing:
        metrics["rebalancing"] = rebalancing

    return {
        "focus": "Financial Health",
        "metrics": metrics,
        "meta": {"transactions_analyzed": tx_count},
    }
