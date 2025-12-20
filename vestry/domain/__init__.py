"""
Vestry Domain Layer - Core Business Logic.

The innermost layer of the Clean Architecture. Contains pure Python code
with **ZERO external dependencies**. This layer defines the business rules
and data structures that are independent of any framework or technology.

Submodules:
    entities:
        Rich domain models representing core business concepts.
        Includes `Transaction`, `Portfolio`, `Asset`, `CashFlowItem`.

    interfaces:
        Abstract protocols (interfaces) following Dependency Inversion Principle.
        Infrastructure layer implements these to provide concrete adapters.
        Includes `ITransactionRepository`, `IMarketDataClient`, `ILLMClient`.

    health:
        Data health status models for graceful degradation.
        Reports `HEALTHY`, `PARTIAL`, `EMPTY`, or `UNAVAILABLE` states.

Dependency Rules:
    - ✅ Can import: Python standard library only
    - ❌ Cannot import: Application, Infrastructure, Presentation layers
    - ❌ Cannot import: External packages (pydantic, httpx, etc.)

Example:
    Domain entities are used across all layers::

        from vestry.domain import Transaction, Portfolio, Asset
        from vestry.domain import ITransactionRepository  # Interface

        class MyRepository(ITransactionRepository):
            async def get_all(self) -> list[Transaction]:
                ...  # Implement interface
"""

from vestry.domain.entities import (
    Asset,
    AssetClass,
    CashFlowItem,
    Portfolio,
    Transaction,
)
from vestry.domain.health import DataHealthReport, DataHealthStatus
from vestry.domain.interfaces import (
    IBeancountRepository,
    IMarketDataClient,
    ITransactionRepository,
)

__all__ = [
    # Entities
    "Asset",
    "AssetClass",
    "CashFlowItem",
    "Portfolio",
    "Transaction",
    # Health
    "DataHealthReport",
    "DataHealthStatus",
    # Interfaces
    "IBeancountRepository",
    "IMarketDataClient",
    "ITransactionRepository",
]
