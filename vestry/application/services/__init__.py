"""
Application Services - Business Use Cases.

Concrete service implementations that orchestrate domain logic.
Each service represents a high-level use case of the application.

Services:
    AnalysisService:
        Financial metrics computation. Calculates net worth, burn rate,
        runway projections, and expense breakdowns.

    BeancountService:
        Beancount ledger interface. Hydrates ledger, runs BQL queries,
        and extracts account balances.

    ChatAnalysisService:
        Main entry point for chat-based analysis. Coordinates the
        Orchestrator and PipelineService for end-to-end query processing.

    PipelineService:
        Agent pipeline executor. Runs Scout, Quant, Guardian, and Strategist
        agents in sequence with proper error handling and caching.

Factory Functions:
    get_chat_service():
        Returns a configured ChatAnalysisService singleton with all
        required dependencies injected.

Usage:
    Services should be obtained via dependency injection in FastAPI::

        from vestry.application.services import ChatAnalysisService

        @router.post("/analyze")
        async def analyze(
            request: AnalyzeRequest,
            service: ChatAnalysisService = Depends(get_chat_service)
        ):
            return await service.analyze(request.query)
"""

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.beancount import BeancountService
from vestry.application.services.chat import ChatAnalysisService, get_chat_service
from vestry.application.services.pipeline import PipelineService

__all__ = [
    "AnalysisService",
    "BeancountService",
    "ChatAnalysisService",
    "get_chat_service",
    "PipelineService",
]
