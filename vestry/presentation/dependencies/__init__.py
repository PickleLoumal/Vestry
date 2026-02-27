"""
FastAPI Dependencies - Dependency Injection Setup.

Provides factory functions for injecting services and agents into route handlers.
Uses FastAPI's `Depends()` mechanism for lazy instantiation and lifecycle management.

Authentication:
    verify_bearer_token:
        Validates Bearer token from Authorization header.
        Raises 401 if token is missing or invalid.

Service Providers:
    get_analysis_service:
        Returns configured AnalysisService instance.

    get_pipeline_service:
        Returns PipelineService with all agents wired up.

Agent Providers:
    get_scout_agent, get_quant_agent, get_guardian_agent, get_strategist_agent:
        Individual agent factory functions.

    get_orchestrator:
        Returns Orchestrator for intent classification and routing.

Type Aliases:
    For cleaner route handler signatures::

        ScoutAgentDep = Annotated[ScoutAgent, Depends(get_scout_agent)]
        QuantAgentDep = Annotated[QuantAgent, Depends(get_quant_agent)]
        # etc.

Usage:
    In route handlers::

        @router.post("/analyze/stream")
        async def analyze_stream(
            request: AnalyzeRequest,
            service: PipelineServiceDep  # Type alias with Depends
        ) -> Response:
            return service.deep_scan_stream(request.query)

Design:
    Dependencies are singletons per request by default. For true
    singletons across requests, use `@lru_cache` on provider functions.
"""

from vestry.presentation.dependencies.auth import (
    verify_bearer_token,
    verify_strict_bearer_token,
)
from vestry.presentation.dependencies.providers import (
    # Type aliases for cleaner signatures
    GuardianAgentDep,
    OrchestratorDep,
    PipelineServiceDep,
    QuantAgentDep,
    ScoutAgentDep,
    StrategistAgentDep,
    get_analysis_service,
    get_guardian_agent,
    get_memory_service,
    get_orchestrator,
    get_pipeline_service,
    get_quant_agent,
    get_scout_agent,
    get_strategist_agent,
)

__all__ = [
    # Auth
    "verify_bearer_token",
    "verify_strict_bearer_token",
    # Provider functions
    "get_analysis_service",
    "get_guardian_agent",
    "get_memory_service",
    "get_orchestrator",
    "get_pipeline_service",
    "get_quant_agent",
    "get_scout_agent",
    "get_strategist_agent",
    # Type aliases
    "GuardianAgentDep",
    "OrchestratorDep",
    "PipelineServiceDep",
    "QuantAgentDep",
    "ScoutAgentDep",
    "StrategistAgentDep",
]
