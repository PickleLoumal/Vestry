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

    loader:
        Beancount ledger hydration. Parses .beancount files into
        in-memory data structures for BQL queries.

    models:
        Output models: QuantReport, QuantMetrics, SimulationResult.

    reports:
        Report builder. Transforms raw data into structured reports.

    simulations:
        Monte Carlo and scenario analysis:
        - `run_monte_carlo()`: Future balance projections
        - `simulate_runway()`: Emergency fund exhaustion timeline
        - `simulate_shock()`: Impact of unexpected expenses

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

from .agent import QuantAgent

__all__ = ["QuantAgent"]
