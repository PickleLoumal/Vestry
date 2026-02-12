"""
Vestry AI Agents - Multi-Agent Intelligence System.

A collaborative multi-agent architecture for personal finance analysis.
Each agent specializes in a specific domain and contributes to a unified response.

Pipeline Flow:
    ```
    User Query → Orchestrator (RAG + MCP) → Quant MCP → Guardian → Strategist → Presenter
    ```

Agents:
    scout/:
        The Disciplined Falcon - External intelligence gathering.
        Searches the web for market data, news, and research.
        Uses x.ai Agent Tools or DuckDuckGo for grounded search.

    quant/:
        The Gatekeeper - Ledger analysis and financial metrics.
        Analyzes PostgreSQL ledger data for net worth, burn rate,
        expense patterns, and Monte Carlo simulations.

    guardian/:
        The Skeptical Auditor - Quality assurance and validation.
        Audits agent outputs for accuracy, flags inconsistencies,
        and ensures regulatory/tax rule compliance.

    strategist/:
        The CFO Orchestrator - Synthesis and advice generation.
        Combines agent outputs into actionable advice.
        Generates content based on output_schema from the orchestrator.

Design Principles:
    1. **Tool-Driven Execution**: Orchestrator selects tools dynamically
    2. **Cost Control**: Limit tool calls per query
    3. **Graceful Degradation**: Return partial results with health status

Example:
    Running the analysis pipeline::

        from vestry.application.services.pipeline import PipelineService
        from vestry.domain.interfaces import (
            IOrchestrator, IGuardianAgent, IStrategistAgent
        )

        service = PipelineService(
            orchestrator=my_orchestrator,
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
