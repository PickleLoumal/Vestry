"""
FastAPI Dependencies.

Dependency injection functions for authentication, services, etc.
"""

from vestry.presentation.dependencies.auth import verify_bearer_token
from vestry.presentation.dependencies.providers import (
    get_analysis_service,
    get_guardian_agent,
    get_orchestrator,
    get_pipeline_service,
    get_quant_agent,
    get_scout_agent,
    get_strategist_agent,
    # Type aliases for cleaner signatures
    GuardianAgentDep,
    OrchestratorDep,
    PipelineServiceDep,
    QuantAgentDep,
    ScoutAgentDep,
    StrategistAgentDep,
)

__all__ = [
    # Auth
    "verify_bearer_token",
    # Provider functions
    "get_analysis_service",
    "get_guardian_agent",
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

