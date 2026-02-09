"""
Dependency Providers for FastAPI.

This module wires together concrete implementations with interfaces.
It's the "composition root" where Dependency Injection happens.

Architecture Note:
- Only this module imports concrete agent implementations
- Services depend on interfaces (protocols), not concrete classes
- This enables:
  1. Easy unit testing (swap with mocks)
  2. Configuration-based agent selection
  3. Clear dependency graph
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from vestry.domain.interfaces import (
    IGuardianAgent,
    IOrchestrator,
    IPipelineService,
    IQuantAgent,
    IScoutAgent,
    IStrategistAgent,
)
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.infrastructure.rag import MemoryService, RagStore

logger = get_logger(__name__)

# =====================================================
# Agent Factories (Singletons via lru_cache)
# =====================================================


@lru_cache(maxsize=1)
def get_orchestrator() -> IOrchestrator:
    """
    Get the Orchestrator singleton.

    The Orchestrator is stateless and can be safely reused.
    """
    from vestry.orchestrator import Orchestrator

    return Orchestrator()


@lru_cache(maxsize=1)
def get_scout_agent() -> IScoutAgent:
    """
    Get the Scout Agent singleton.

    Scout maintains internal caches, so singleton pattern is appropriate.
    """
    from vestry.agents.scout import ScoutAgent

    return ScoutAgent()


@lru_cache(maxsize=1)
def get_quant_agent() -> IQuantAgent:
    """
    Get the Quant Agent singleton.

    Quant is stateless (ledger data is fetched fresh each call).
    """
    from vestry.agents.quant import QuantAgent

    return QuantAgent()


@lru_cache(maxsize=1)
def get_guardian_agent() -> IGuardianAgent:
    """
    Get the Guardian Agent singleton.

    Guardian is stateless (rule-based validation).
    Injects QuantMcpServer for Phase 3 secondary verification of derived claims.
    """
    from vestry.agents.guardian import GuardianAgent

    # Inject QuantMcpServer for secondary verification (optional)
    quant_server = None
    try:
        from vestry.mcp_servers.quant.server import QuantMcpServer

        quant_server = QuantMcpServer()
        logger.info("guardian_quant_server_injected")
    except Exception as e:
        logger.warning("guardian_quant_server_unavailable", error=str(e))

    return GuardianAgent(quant_server=quant_server)


@lru_cache(maxsize=1)
def get_strategist_agent() -> IStrategistAgent:
    """
    Get the Strategist Agent singleton.

    Strategist maintains LLM client state.
    """
    from vestry.agents.strategist import StrategistAgent

    return StrategistAgent()


@lru_cache(maxsize=1)
def get_memory_service() -> MemoryService | None:
    """
    Get the MemoryService singleton for conversation history.

    Returns None if memory service cannot be initialized (e.g., missing API key).
    The service initializes its connection pool lazily on first use.
    """
    try:
        from vestry.infrastructure.rag import MemoryService

        service = MemoryService()
        logger.info("memory_service_created")
        return service
    except Exception as e:
        logger.warning("memory_service_init_failed", error=str(e))
        return None


@lru_cache(maxsize=1)
def get_rag_store() -> RagStore | None:
    """
    Get the RagStore singleton for success case learning.

    Returns None if RagStore cannot be initialized (e.g., missing API key).
    The store initializes its connection pool lazily on first use.
    """
    try:
        from vestry.infrastructure.rag import RagStore

        store = RagStore()
        logger.info("rag_store_created")
        return store
    except Exception as e:
        logger.warning("rag_store_init_failed", error=str(e))
        return None


# =====================================================
# Service Factories
# =====================================================


def get_pipeline_service(
    orchestrator: Annotated[IOrchestrator, Depends(get_orchestrator)],
    guardian: Annotated[IGuardianAgent, Depends(get_guardian_agent)],
    strategist: Annotated[IStrategistAgent, Depends(get_strategist_agent)],
) -> IPipelineService:
    """
    Get the PipelineService with all dependencies injected.

    This is the composition root for the analysis pipeline.
    All agent dependencies are resolved via FastAPI's DI system.
    Memory service and RagStore are optional - pipeline works without them.
    """
    from vestry.application.services.pipeline import PipelineService

    memory_service = get_memory_service()
    rag_store = get_rag_store()

    return PipelineService(
        orchestrator=orchestrator,
        guardian_agent=guardian,
        strategist_agent=strategist,
        memory_service=memory_service,
        rag_store=rag_store,
    )


def get_analysis_service(
    pipeline: Annotated[IPipelineService, Depends(get_pipeline_service)],
):
    """
    Get the AnalysisService with pipeline dependency injected.

    Usage in FastAPI routers:
        @router.post("/scan")
        async def scan(
            service: Annotated[AnalysisService, Depends(get_analysis_service)]
        ):
            return await service.deep_scan(...)
    """
    from vestry.application.services.analysis import AnalysisService

    return AnalysisService(pipeline_service=pipeline)


# =====================================================
# Type Aliases for FastAPI Dependency Injection
# =====================================================

# These can be used in router function signatures for cleaner code:
# async def my_endpoint(service: AnalysisServiceDep): ...

OrchestratorDep = Annotated[IOrchestrator, Depends(get_orchestrator)]
ScoutAgentDep = Annotated[IScoutAgent, Depends(get_scout_agent)]
QuantAgentDep = Annotated[IQuantAgent, Depends(get_quant_agent)]
GuardianAgentDep = Annotated[IGuardianAgent, Depends(get_guardian_agent)]
StrategistAgentDep = Annotated[IStrategistAgent, Depends(get_strategist_agent)]
PipelineServiceDep = Annotated[IPipelineService, Depends(get_pipeline_service)]
