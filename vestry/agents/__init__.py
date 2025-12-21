"""
Vestry AI Agents - Multi-Agent Intelligence System.

A collaborative multi-agent architecture for personal finance analysis.
Each agent specializes in a specific domain and contributes to a unified response.

Pipeline Flow:
    ```
    User Query → Orchestrator → Scout → Quant → Guardian → Strategist → Response
                     ↓
              Intent Classification
                     ↓
              Directive Building
    ```

Agents:
    scout/:
        The Disciplined Falcon - External intelligence gathering.
        Searches the web for market data, news, and research.
        Uses x.ai Agent Tools or DuckDuckGo for grounded search.

    quant/:
        The Gatekeeper - Ledger analysis and financial metrics.
        Analyzes Beancount/Firefly data for net worth, burn rate,
        expense patterns, and Monte Carlo simulations.

    guardian/:
        The Skeptical Auditor - Quality assurance and validation.
        Audits agent outputs for accuracy, flags inconsistencies,
        and ensures regulatory/tax rule compliance.

    strategist/:
        The CFO Orchestrator - Synthesis and advice generation.
        Combines all agent outputs into actionable advice with
        semantic intents for SDUI rendering.

Supporting Modules:
    pipeline:
        Agent pipeline executor. Manages agent lifecycle,
        parallel execution, caching, and result aggregation.

Design Principles:
    1. **Directive-Based Execution**: Agents receive explicit directives
       from the Orchestrator, not raw user queries.
    2. **Cost Control**: Early return when data is unavailable;
       caching to avoid redundant API calls.
    3. **Graceful Degradation**: Return partial results with health
       status instead of throwing exceptions.

Example:
    Running the full pipeline::

        from vestry.application.services.pipeline import PipelineService
        from vestry.domain.interfaces import (
            IOrchestrator, IScoutAgent, IQuantAgent,
            IGuardianAgent, IStrategistAgent
        )

        service = PipelineService(
            orchestrator=my_orchestrator,
            scout_agent=my_scout,
            quant_agent=my_quant,
            guardian_agent=my_guardian,
            strategist_agent=my_strategist,
        )
        result = await service.run(query="How's my spending this month?")
"""

from vestry.agents.guardian import GuardianAgent
from vestry.agents.quant import QuantAgent
from vestry.agents.scout import ScoutAgent
from vestry.agents.strategist import StrategistAgent

__all__ = [
    "GuardianAgent",
    "QuantAgent",
    "ScoutAgent",
    "StrategistAgent",
]
