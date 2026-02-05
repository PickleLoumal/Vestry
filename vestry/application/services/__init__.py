"""
Application Services - Business Use Cases.

Concrete service implementations that orchestrate domain logic.
Each service represents a high-level use case of the application.

Services:
    AnalysisService:
        Financial metrics computation and SDUI pipeline orchestration.
        Main entry point for chat-based analysis via /sdui/analyze endpoints.

    BeancountService:
        Beancount ledger interface. Hydrates ledger, runs BQL queries,
        and extracts account balances.

    PipelineService:
        Agent pipeline executor. Runs Scout, Quant, Guardian, and Strategist
        agents in sequence with proper error handling and caching.

    ReferenceCollector:
        Citation provenance tracking. Collects data references during pipeline
        execution for the citation reference system.

Usage:
    Services should be obtained via dependency injection in FastAPI::

        from vestry.application.services import AnalysisService

        @router.post("/analyze")
        async def analyze(
            request: AnalyzeRequest,
            service: AnalysisService = Depends(get_analysis_service)
        ):
            return await service.deep_scan_sdui(request.query)
"""

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.beancount import BeancountService
from vestry.application.services.pipeline import PipelineService
from vestry.application.services.references import ReferenceCollector

__all__ = [
    "AnalysisService",
    "BeancountService",
    "PipelineService",
    "ReferenceCollector",
]
