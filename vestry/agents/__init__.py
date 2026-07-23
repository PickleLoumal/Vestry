"""
Vestry AI Agents - Multi-Agent Intelligence System.

A collaborative multi-agent architecture for personal finance analysis.
Each agent specializes in a specific domain and contributes to a unified response.

Pipeline Flow:
    ```
    User Query → Vestry Loop → retrieval/model-tools → verification/finalization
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

Design Principles:
    1. **Retrieval First**: Ground the run before synthesis
    2. **Separation of Concerns**: Quant/Scout/Guardian stay specialized
    3. **Graceful Degradation**: Return partial results with explicit runtime events
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.agents.guardian import GuardianAgent
    from vestry.agents.quant import QuantAgent
    from vestry.agents.scout import ScoutAgent


def __getattr__(name: str) -> Any:
    if name == "GuardianAgent":
        from vestry.agents.guardian import GuardianAgent

        return GuardianAgent
    if name == "QuantAgent":
        from vestry.agents.quant import QuantAgent

        return QuantAgent
    if name == "ScoutAgent":
        from vestry.agents.scout import ScoutAgent

        return ScoutAgent
    raise AttributeError(name)

__all__ = [
    "GuardianAgent",
    "QuantAgent",
    "ScoutAgent",
]
