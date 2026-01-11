"""
Vestry AI Agents - Multi-Agent Intelligence System.

A collaborative multi-agent architecture for personal finance analysis.
Each agent specializes in a specific domain and contributes to a unified response.

Pipeline Flow:
    ```
    User Query → Orchestrator → Scout → Quant → Guardian → Strategist → Presenter
                     ↓
              Intent Classification
                     ↓
              Taxonomy (output_schema, required_agents)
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
        Combines all agent outputs into actionable advice.
        Generates content based on taxonomy.output_schema.

Design Principles:
    1. **Intent-Driven Execution**: Agents execute based on taxonomy.required_agents
    2. **Cost Control**: Skip agents that aren't needed for the query type
    3. **Graceful Degradation**: Return partial results with health status

Example:
    Running the analysis pipeline::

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
        result = await service.deep_scan(query="How's my spending this month?")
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
