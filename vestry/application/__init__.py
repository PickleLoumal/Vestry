"""
Vestry Application Layer - Use Cases and Orchestration.

The application layer contains use cases (services) that orchestrate business logic.
It coordinates domain entities and calls repository/client interfaces, but does NOT
know about HTTP, databases, or external API details.

Services:
    AnalysisService:
        Core financial analysis use case. Aggregates data from repositories
        and produces analysis reports.

    BeancountService:
        Beancount ledger operations. Handles account queries, balance checks,
        and ledger hydration.

    ChatAnalysisService:
        Chat-based analysis orchestration. Routes user queries through the
        multi-agent pipeline (Scout → Quant → Guardian → Strategist).

    PipelineService:
        Multi-agent pipeline execution. Manages agent lifecycle, caching,
        and result aggregation.

Dependency Rules:
    - ✅ Can import: Domain layer (entities, interfaces)
    - ❌ Cannot import: Infrastructure (concrete implementations)
    - ❌ Cannot import: Presentation (FastAPI, Pydantic schemas)

Design Pattern:
    Services receive repository/client interfaces via constructor injection.
    The Presentation layer (DI setup) provides concrete implementations.

Example:
    Using a service with dependency injection::

        from vestry.application import ChatAnalysisService
        from vestry.domain.interfaces import ITransactionRepository

        class MyRouter:
            def __init__(self, repo: ITransactionRepository):
                self.service = ChatAnalysisService(repo)

            async def handle_query(self, query: str) -> dict:
                return await self.service.analyze(query)
"""

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.beancount import BeancountService
from vestry.application.services.chat import ChatAnalysisService

__all__ = [
    "AnalysisService",
    "BeancountService",
    "ChatAnalysisService",
]
