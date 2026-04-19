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

from vestry.application.services.session_history import SessionHistoryBackend
from vestry.domain.interfaces import (
    IGuardianAgent,
    IQuantAgent,
    IScoutAgent,
)
from vestry.logging import get_logger
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    build_langgraph_tool_pool_request,
)

if TYPE_CHECKING:
    from vestry.infrastructure.rag import MemoryService, RagStore
    from vestry.infrastructure.rag.digest import SessionDigestService
    from vestry.infrastructure.rag.entity_extractor import EntityExtractor
    from vestry.infrastructure.rag.knowledge_store import KnowledgeStore
    from vestry.orchestrator.langgraph.retrieval import LangGraphRetrievalService
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.chat_service import LangGraphChatService
    from vestry.runtime.graph_service import GraphRuntimeService

logger = get_logger(__name__)

# =====================================================
# Agent Factories (Singletons via lru_cache)
# =====================================================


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
def get_quant_tools():
    """
    Get singleton Quant tool list (closure-bound to the Quant agent singleton).
    """
    from vestry.agents.quant.tools import create_quant_tools

    return tuple(create_quant_tools(get_quant_agent()))


@lru_cache(maxsize=1)
def get_scout_tools():
    """
    Get singleton Scout tool list (closure-bound to the Scout agent singleton).
    """
    from vestry.agents.scout.tools import create_scout_tools

    return tuple(create_scout_tools(get_scout_agent()))


@lru_cache(maxsize=1)
def get_proposal_service():
    """
    Get the proposal lifecycle service singleton.
    """
    from vestry.agents.ledger.tools import create_default_proposal_service

    return create_default_proposal_service()


@lru_cache(maxsize=1)
def get_guardian_agent() -> IGuardianAgent:
    """
    Get the Guardian Agent singleton.

    Guardian is stateless and performs deterministic fact-id verification only.
    """
    from vestry.agents.guardian import GuardianAgent

    return GuardianAgent()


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
def get_entity_extractor() -> EntityExtractor | None:
    """
    Get the EntityExtractor singleton.

    Returns None if tiered memory is not enabled.
    """
    from vestry.config import get_settings

    settings = get_settings()
    if not settings.use_tiered_memory:
        return None
    try:
        from vestry.infrastructure.rag.entity_extractor import EntityExtractor

        extractor = EntityExtractor()
        logger.info("entity_extractor_created")
        return extractor
    except Exception as e:
        logger.warning("entity_extractor_init_failed", error=str(e))
        return None


@lru_cache(maxsize=1)
def get_digest_service() -> SessionDigestService | None:
    """
    Get the SessionDigestService singleton.

    Returns None if tiered memory is not enabled or memory service unavailable.
    """
    from vestry.config import get_settings

    settings = get_settings()
    if not settings.use_tiered_memory:
        return None

    memory = get_memory_service()
    if memory is None:
        return None
    try:
        from vestry.infrastructure.rag.digest import SessionDigestService

        service = SessionDigestService(memory_service=memory)
        logger.info("digest_service_created")
        return service
    except Exception as e:
        logger.warning("digest_service_init_failed", error=str(e))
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


@lru_cache(maxsize=1)
def get_knowledge_store() -> KnowledgeStore | None:
    """
    Get the KnowledgeStore singleton for LangGraph retrieval.

    Returns None when semantic knowledge retrieval is unavailable.
    """
    try:
        from vestry.infrastructure.rag.knowledge_store import KnowledgeStore

        store = KnowledgeStore()
        if getattr(store, "_embedder", None) is None:
            logger.warning("knowledge_store_disabled", reason="embedder_unavailable")
            return None
        logger.info("knowledge_store_created")
        return store
    except Exception as e:
        logger.warning("knowledge_store_init_failed", error=str(e))
        return None


@lru_cache(maxsize=1)
def get_langgraph_retrieval_service() -> LangGraphRetrievalService:
    """
    Get the LangGraph retrieval service with runtime-aware source availability.
    """
    from vestry.orchestrator.langgraph.nodes import (
        AvailableSourceRetrievalQueryRewriter,
    )
    from vestry.orchestrator.langgraph.retrieval import LangGraphRetrievalService

    memory_service = get_memory_service()
    knowledge_store = get_knowledge_store()
    rag_store = get_rag_store()

    return LangGraphRetrievalService(
        memory_service=memory_service,
        knowledge_store=knowledge_store,
        rag_store=rag_store,
        query_rewriter=AvailableSourceRetrievalQueryRewriter(
            memory_enabled=memory_service is not None,
            knowledge_enabled=knowledge_store is not None,
            success_cases_enabled=rag_store is not None,
            domain_knowledge_enabled=rag_store is not None,
        ),
    )


@lru_cache(maxsize=1)
def _get_tool_definition_registry():
    """Build the immutable tool definition registry once per process."""
    from vestry.orchestrator.tools import create_tool_registry

    quant = get_quant_agent()
    scout = get_scout_agent()
    proposal = get_proposal_service()
    return create_tool_registry(
        quant_agent=quant,
        scout_agent=scout,
        proposal_service=proposal,
    )


@lru_cache(maxsize=32)
def _get_tool_registry(*, request_ctx: ToolPoolRequest) -> ResponseToolRegistry:
    """Assemble a request-scoped Responses-native tool registry."""
    from vestry.orchestrator.tool_pool import assemble_tool_pool
    from vestry.orchestrator.tools import ResponseToolRegistry

    definition_registry = _get_tool_definition_registry()
    tool_pool = assemble_tool_pool(definition_registry, request_ctx)
    custom_tool_handlers = {
        tool_def.name: handler
        for tool_def in definition_registry.tool_defs
        if (handler := tool_def.custom_handler) is not None
    }
    return ResponseToolRegistry(
        tools=list(tool_pool.rendered_tools),
        custom_tool_handlers=custom_tool_handlers,
        tool_defs=definition_registry.tool_defs,
        request_ctx=tool_pool.request,
    )


@lru_cache(maxsize=1)
def get_tool_permission_store():
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore

    return InMemoryToolPermissionStore()


@lru_cache(maxsize=1)
def get_tool_result_store():
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    return FileToolResultStore()


@lru_cache(maxsize=1)
def get_langgraph_provider_registry():
    from vestry.orchestrator.langgraph.providers.base import ProviderRegistry

    return ProviderRegistry()


@lru_cache(maxsize=1)
def get_bookkeeping_schema_provider():
    async def _provider() -> list[str]:
        from vestry.ledger.repositories.transaction import LedgerTransactionRepository
        from vestry.ledger.tag_query import bookkeeping_tag_schema_lines

        repo = LedgerTransactionRepository()
        accounts = await repo.get_all_accounts()
        categories = await repo.get_categories()

        tag_lines = bookkeeping_tag_schema_lines()
        account_lines = [
            f"Account: {name}"
            for account in accounts
            if isinstance((name := account.get('name')), str) and name.strip()
        ]
        category_lines = [
            f"Category [{category_type}]: {path}"
            for category in categories
            if isinstance((path := category.get("full_path") or category.get("name")), str)
            and path.strip()
            and isinstance((category_type := category.get("type") or "unknown"), str)
        ]
        # Prompt keeps first 120 lines; emit tags before accounts/categories.
        budget = 120 - len(tag_lines)
        ac_cap = min(40, max(0, budget // 2))
        cat_cap = max(0, budget - ac_cap)
        return [*tag_lines, *account_lines[:ac_cap], *category_lines[:cat_cap]]

    return _provider


@lru_cache(maxsize=1)
def get_graph_runtime_service() -> GraphRuntimeService:
    """
    Get the LangGraph runtime service for the new chat path.
    """
    from vestry.orchestrator.langgraph.nodes import (
        AiCriticNodeService,
        build_production_node_services,
    )
    from vestry.orchestrator.prompts.system import build_unified_system_prompt
    from vestry.runtime.graph_service import GraphRuntimeService

    retrieval_service = get_langgraph_retrieval_service()
    tool_registry = _get_tool_registry(
        request_ctx=build_langgraph_tool_pool_request(),
    )
    guardian_agent = get_guardian_agent()
    from vestry.config import settings

    ai_critic_service: AiCriticNodeService | None = None
    if settings.ai_critic_enabled:
        ai_critic_service = AiCriticNodeService(
            provider_registry=get_langgraph_provider_registry(),
            critic_model=settings.ai_critic_model,
            max_revisions=settings.ai_critic_max_revisions,
            temperature=settings.ai_critic_temperature,
            max_output_tokens=settings.ai_critic_max_output_tokens,
        )

    return GraphRuntimeService(
        node_services=build_production_node_services(
            retrieval_service=retrieval_service,
            tool_registry=tool_registry,
            system_prompt_builder=build_unified_system_prompt,
            bookkeeping_schema_provider=get_bookkeeping_schema_provider(),
            memory_service=get_memory_service(),
            guardian_agent=guardian_agent,
            tool_permission_store=get_tool_permission_store(),
            tool_result_store=get_tool_result_store(),
            parallel_tool_calls=settings.parallel_tool_calls,
            ai_critic_service=ai_critic_service,
        )
    )


@lru_cache(maxsize=1)
def get_langgraph_chat_service() -> LangGraphChatService:
    """
    Get the LangGraph-backed chat runtime service.
    """
    from vestry.runtime.chat_service import LangGraphChatService

    return LangGraphChatService(
        runtime_service=get_graph_runtime_service(),
        memory_service=get_memory_service(),
        tool_permission_store=get_tool_permission_store(),
        tool_result_store=get_tool_result_store(),
        tool_registry_factory=lambda request_ctx: _get_tool_registry(request_ctx=request_ctx),
        provider_resolver=lambda *, provider, provider_model: get_langgraph_provider_registry().resolve(
            provider=provider,
            provider_model=provider_model,
        ),
    )


@lru_cache(maxsize=1)
def get_session_history_service() -> SessionHistoryBackend:
    """
    Get the narrow session/history backend used by AnalysisService.
    """
    from vestry.application.services.session_history import MemorySessionHistoryBackend

    return MemorySessionHistoryBackend(memory_service=get_memory_service())


def get_analysis_service(
    history_service: Annotated[SessionHistoryBackend, Depends(get_session_history_service)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
):
    """
    Get the AnalysisService with session/history dependency injected.

    Usage in FastAPI routers:
        @router.post("/scan")
        async def scan(
            service: Annotated[AnalysisService, Depends(get_analysis_service)]
        ):
            return service.get_session_history(...)
    """
    from vestry.application.services.analysis import AnalysisService

    return AnalysisService(
        history_service=history_service,
        proposal_service=proposal_service,
    )


# =====================================================
# Type Aliases for FastAPI Dependency Injection
# =====================================================

# These can be used in router function signatures for cleaner code.
ScoutAgentDep = Annotated[IScoutAgent, Depends(get_scout_agent)]
QuantAgentDep = Annotated[IQuantAgent, Depends(get_quant_agent)]
GuardianAgentDep = Annotated[IGuardianAgent, Depends(get_guardian_agent)]
LangGraphChatServiceDep = Annotated["LangGraphChatService", Depends(get_langgraph_chat_service)]
