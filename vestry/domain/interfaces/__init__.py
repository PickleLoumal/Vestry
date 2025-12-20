"""
Domain Interfaces - Dependency Inversion Contracts.

Abstract protocols that define contracts for infrastructure implementations.
This follows the Dependency Inversion Principle (DIP) - high-level modules
(Domain, Application) depend on abstractions, not concrete implementations.

Repository Interfaces:
    ITransactionRepository:
        Contract for transaction data access. Implemented by FireflyRepository, etc.

    IBeancountRepository:
        Contract for Beancount ledger operations. Implemented by BeancountRepository.

Client Interfaces:
    ILLMClient:
        Contract for LLM API calls. Implemented by AsyncLLMClient (OpenAI/Anthropic).

    IMarketDataClient:
        Contract for market data fetching. Implemented by MarketDataClient (Yahoo/Alpha).

Agent Interfaces:
    IScoutAgent, IQuantAgent, IGuardianAgent, IStrategistAgent:
        Contracts for AI agent implementations.

    IOrchestrator:
        Contract for intent classification and agent routing.

    IPipelineService:
        Contract for multi-agent pipeline execution.

Design Pattern:
    These interfaces use Python's `Protocol` for structural subtyping (duck typing).
    Implementations don't need to explicitly inherit - they just need matching signatures.

Example:
    Implementing a repository interface::

        from vestry.domain.interfaces import ITransactionRepository
        from vestry.domain import Transaction

        class PostgresRepository:  # No explicit inheritance needed!
            async def get_all(self) -> list[Transaction]:
                # Implementation here
                ...

            async def get_by_id(self, id: str) -> Transaction | None:
                ...
"""

from vestry.domain.interfaces.agents import (
    IGuardianAgent,
    IOrchestrator,
    IPipelineService,
    IQuantAgent,
    IScoutAgent,
    IStrategistAgent,
)
from vestry.domain.interfaces.clients import ILLMClient, IMarketDataClient
from vestry.domain.interfaces.repositories import (
    IBeancountRepository,
    ITransactionRepository,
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
