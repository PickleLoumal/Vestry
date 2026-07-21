"""
Quant Agent - The Gatekeeper.

Ledger analysis agent for financial metrics, simulations, and health reporting.

Architecture (v3.0 - SDUI):
    - **Data Health System**: Returns status instead of throwing on failures
    - **Security-First**: CategorySanitizer for input validation
    - **Directive-Based**: Executes specific analysis modes
    - **Graceful Degradation**: Partial results when some queries fail

Components:
    QuantAgent:
        Main agent class. Orchestrates analysis and returns QuantReport.

    analytics:
        Core calculation functions:
        - `query_net_worth()`: Total assets - liabilities
        - `calculate_burn_stats()`: Monthly burn rate
        - `monthly_cash_flow()`: Income vs expenses timeline
        - `detect_monthly_anomalies()`: Unusual spending detection
        - `calculate_rebalancing()`: Portfolio allocation advice

    models:
        Output models: QuantReport, QuantMetrics, SimulationResult.

    reports:
        Report builder. Transforms raw data into structured reports.

    engines:
        Canonical typed runway, spending simulation, and risk analysis.

Data Health States:
    - `HEALTHY`: Full data available, all metrics computed
    - `PARTIAL`: Some queries failed, partial metrics available
    - `EMPTY`: No transaction data found (onboarding state)
    - `UNAVAILABLE`: Database/ledger connection failed

Example:
    Running analysis with health reporting::

        from vestry.agents.quant import QuantAgent
        from vestry.orchestrator.models import QuantDirectives

        agent = QuantAgent()
        result, health = await agent.execute_with_health(
            QuantDirectives(
                mode="deep_scan",
                limit=500,
                target_currency="USD"
            )
        )
        if health.status == DataHealthStatus.PARTIAL:
            logger.warning("Some metrics unavailable", issues=health.issues)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agent import QuantAgent


def __getattr__(name: str) -> Any:
    if name == "QuantAgent":
        from .agent import QuantAgent

        return QuantAgent
    raise AttributeError(name)

__all__ = ["QuantAgent"]
