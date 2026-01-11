"""
Vestry Application Layer - Use Cases and Orchestration.

The application layer contains use cases (services) that orchestrate business logic.
It coordinates domain entities and calls repository/client interfaces, but does NOT
know about HTTP, databases, or external API details.

Services:
    AnalysisService:
        Core financial analysis use case. Main entry point for SDUI-based analysis.
        Routes queries through the multi-agent pipeline via PipelineService.

    BeancountService:
        Beancount ledger operations. Handles account queries, balance checks,
        and ledger hydration.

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

        from vestry.application import AnalysisService
        from vestry.presentation.dependencies import get_analysis_service

        @router.post("/analyze")
        async def analyze(
            service: AnalysisService = Depends(get_analysis_service)
        ):
            return await service.deep_scan_sdui(query)
"""

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.beancount import BeancountService

__all__ = [
    "AnalysisService",
    "BeancountService",
]
