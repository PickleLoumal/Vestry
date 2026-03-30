"""
Vestry Application Layer - Use Cases and Orchestration.

The application layer contains use cases (services) that orchestrate business logic.
It coordinates domain entities and calls repository/client interfaces, but does NOT
know about HTTP, databases, or external API details.

Services:
    AnalysisService:
        Session/history application service used by the agents router.

    LangGraph chat runtime:
        The live analysis path is routed through `vestry.runtime.*` and the
        LangGraph composition root in `vestry.presentation.dependencies`.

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
            return await service.get_session_history("session-id")
"""

from vestry.application.services.analysis import AnalysisService

__all__ = [
    "AnalysisService",
]
