"""
Vestry Infrastructure Layer - External System Adapters.

Concrete implementations of domain interfaces. This layer provides adapters
for external technologies: databases, APIs, file systems, and third-party services.

Submodules:
    repositories/:
        Data access implementations.
        - `BeancountRepository`: Beancount ledger file operations
        - `FireflyTransactionRepository`: Firefly III API integration
        - `FireflySQLRepository`: Direct MariaDB access for Firefly

    clients/:
        External service clients.
        - `AsyncLLMClient`: OpenAI/Anthropic API wrapper with retry logic
        - `MarketDataClient`: Yahoo Finance and Alpha Vantage integration
        - `XAIAgentClient`: x.ai Agent Tools for web search

Dependency Rules:
    - ✅ Can import: Domain layer (to implement interfaces)
    - ✅ Can import: External packages (httpx, sqlalchemy, etc.)
    - ❌ Cannot import: Application, Presentation layers

Design Pattern:
    Infrastructure classes implement domain interfaces using composition.
    They translate between external API formats and domain entities.

Example:
    Repository implementation::

        from vestry.domain import Transaction, ITransactionRepository
        import httpx

        class FireflyRepository(ITransactionRepository):
            def __init__(self, api_url: str, token: str):
                self.client = httpx.AsyncClient(base_url=api_url)
                self.token = token

            async def get_all(self) -> list[Transaction]:
                response = await self.client.get("/transactions")
                return [self._to_entity(t) for t in response.json()]
"""

from vestry.infrastructure.clients.market import MarketDataClient
from vestry.infrastructure.repositories.beancount import BeancountRepository
from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository

__all__ = [
    "BeancountRepository",
    "FireflyTransactionRepository",
    "MarketDataClient",
]
