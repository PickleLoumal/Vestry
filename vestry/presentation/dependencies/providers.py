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
from typing import Annotated

from fastapi import Depends

from vestry.domain.interfaces import (
    IGuardianAgent,
    IOrchestrator,
    IPipelineService,
    IQuantAgent,
    IScoutAgent,
    IStrategistAgent,
)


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
    """
    from vestry.agents.guardian import GuardianAgent

    return GuardianAgent()


@lru_cache(maxsize=1)
def get_strategist_agent() -> IStrategistAgent:
    """
    Get the Strategist Agent singleton.

    Strategist maintains LLM client state.
    """
    from vestry.agents.strategist import StrategistAgent

    return StrategistAgent()


# =====================================================
# Service Factories
# =====================================================


def get_pipeline_service(
    orchestrator: Annotated[IOrchestrator, Depends(get_orchestrator)],
    scout: Annotated[IScoutAgent, Depends(get_scout_agent)],
    quant: Annotated[IQuantAgent, Depends(get_quant_agent)],
    guardian: Annotated[IGuardianAgent, Depends(get_guardian_agent)],
    strategist: Annotated[IStrategistAgent, Depends(get_strategist_agent)],
) -> IPipelineService:
    """
    Get the PipelineService with all dependencies injected.

    This is the composition root for the analysis pipeline.
    All agent dependencies are resolved via FastAPI's DI system.
    """
    from vestry.application.services.pipeline import PipelineService

    return PipelineService(
        orchestrator=orchestrator,
        scout_agent=scout,
        quant_agent=quant,
        guardian_agent=guardian,
        strategist_agent=strategist,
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

