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

Agent Providers:
    get_scout_agent, get_quant_agent, get_guardian_agent:
        Individual agent factory functions.

    Vestry Loop chat uses get_turn_coordinator / get_vestry_loop;
    the legacy ``Orchestrator`` class is not wired as a FastAPI dependency.

Type Aliases:
    For cleaner route handler signatures::

        ScoutAgentDep = Annotated[ScoutAgent, Depends(get_scout_agent)]
        QuantAgentDep = Annotated[QuantAgent, Depends(get_quant_agent)]
        # etc.

Usage:
    In route handlers::

        @router.get("/agents/sessions")
        async def get_sessions(
            service: AnalysisServiceDep
        ) -> list[str]:
            return await service.get_sessions()

Design:
    Dependencies are singletons per request by default. For true
    singletons across requests, use `@lru_cache` on provider functions.
"""

from typing import TYPE_CHECKING

from vestry.presentation.dependencies.auth import (
    AdminPrincipal,
    CurrentUser,
    get_current_user,
    require_csrf_header,
    verify_admin_principal,
    verify_bearer_token,
    verify_strict_bearer_token,
)

if TYPE_CHECKING:
    from vestry.presentation.dependencies.providers import (
        # Type aliases for cleaner signatures
        GuardianAgentDep,
        QuantAgentDep,
        ScoutAgentDep,
        TurnCoordinatorDep,
        close_vestry_runtime,
        get_analysis_service,
        get_attribution_evaluation_store,
        get_chat_run_event_store,
        get_context_retrieval_service,
        get_guardian_agent,
        get_knowledge_store,
        get_memory_service,
        get_proposal_service,
        get_provider_registry,
        get_quant_agent,
        get_rag_store,
        get_scout_agent,
        get_session_history_service,
        get_session_manager,
        get_session_read_state_service,
        get_tool_definition_registry,
        get_turn_coordinator,
        get_vestry_loop,
    )

__all__ = [
    "AdminPrincipal",
    "CurrentUser",
    "GuardianAgentDep",
    "QuantAgentDep",
    "ScoutAgentDep",
    "TurnCoordinatorDep",
    "close_vestry_runtime",
    "get_analysis_service",
    "get_attribution_evaluation_store",
    "get_chat_run_event_store",
    "get_context_retrieval_service",
    "get_current_user",
    "get_guardian_agent",
    "get_knowledge_store",
    "get_memory_service",
    "get_proposal_service",
    "get_provider_registry",
    "get_quant_agent",
    "get_rag_store",
    "get_scout_agent",
    "get_session_history_service",
    "get_session_manager",
    "get_session_read_state_service",
    "get_tool_definition_registry",
    "get_turn_coordinator",
    "get_vestry_loop",
    "require_csrf_header",
    "verify_admin_principal",
    "verify_bearer_token",
    "verify_strict_bearer_token",
]


def __getattr__(name: str):
    # Authentication-only hosts must not import the Chat composition root.
    if name not in __all__:
        raise AttributeError(name)
    from vestry.presentation.dependencies import providers

    value = getattr(providers, name)
    globals()[name] = value
    return value
