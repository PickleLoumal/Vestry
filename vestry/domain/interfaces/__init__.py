"""
Domain Interfaces.

Abstract interfaces (Protocols) that define contracts for infrastructure implementations.
These interfaces follow the Dependency Inversion Principle (DIP).
"""

from vestry.domain.interfaces.repositories import (
    IBeancountRepository,
    ITransactionRepository,
)
from vestry.domain.interfaces.clients import IMarketDataClient, ILLMClient
from vestry.domain.interfaces.agents import (
    IGuardianAgent,
    IOrchestrator,
    IPipelineService,
    IQuantAgent,
    IScoutAgent,
    IStrategistAgent,
)

__all__ = [
    # Repositories
    "IBeancountRepository",
    "ITransactionRepository",
    # Clients
    "ILLMClient",
    "IMarketDataClient",
    # Agents
    "IGuardianAgent",
    "IOrchestrator",
    "IPipelineService",
    "IQuantAgent",
    "IScoutAgent",
    "IStrategistAgent",
]

