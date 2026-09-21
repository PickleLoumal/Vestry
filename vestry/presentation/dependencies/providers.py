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

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends

from vestry.analysis_runtime import AnalysisExecutionPolicy, AnalysisWorkspaceService
from vestry.application.services.proposals import ProposalService
from vestry.application.services.session_history import SessionHistoryBackend
from vestry.application.services.session_read_state import SessionReadStateStore
from vestry.domain.interfaces import (
    IGuardianAgent,
    IQuantAgent,
)
from vestry.logging import get_logger
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    build_vestry_loop_tool_pool_request,
)

if TYPE_CHECKING:
    from vestry.infrastructure.clients.typesafe import TypeSafeClient
    from vestry.infrastructure.rag import MemoryService, RagStore
    from vestry.infrastructure.rag.attribution_evaluations import (
        RagAttributionEvaluationStore,
    )
    from vestry.infrastructure.rag.curated import CuratedMemoryService
    from vestry.infrastructure.rag.digest import SessionDigestService
    from vestry.infrastructure.rag.entity_extractor import EntityExtractor
    from vestry.infrastructure.rag.knowledge_store import KnowledgeStore
    from vestry.market.engine import MarketDataEngine
    from vestry.onboarding.service import OnboardingService
    from vestry.orchestrator.tool_pool import ToolExecutionSnapshot
    from vestry.orchestrator.tools_web import WebSearchClient
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.model_routing import ModelPreferencesRepository
    from vestry.runtime.post_turn.memory_extractor import PostTurnMemoryExtractor
    from vestry.runtime.providers import ProviderRegistry
    from vestry.runtime.retrieval import ContextRetrievalService
    from vestry.runtime.turn_coordinator import TurnCoordinator

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _MemoryServices:
    memory: MemoryService | None
    curated: CuratedMemoryService | None


# =====================================================
# Agent Factories (Singletons via lru_cache)
# =====================================================


@lru_cache(maxsize=1)
def get_quant_agent() -> IQuantAgent:
    """
    Get the Quant Agent singleton.

    Quant is stateless (ledger data is fetched fresh each call).
    """
    from vestry.agents.quant import QuantAgent

    return QuantAgent(market_data_provider=get_market_data_engine())


@lru_cache(maxsize=1)
def get_market_data_engine() -> MarketDataEngine:
    """Return the process-owned canonical market data engine."""

    from vestry.market.engine import MarketDataEngine

    return MarketDataEngine()


@lru_cache(maxsize=1)
def get_typesafe_client() -> TypeSafeClient:
    """Reuse connections for typing suggestions; credentials resolve per call."""
    import httpx

    from vestry.infrastructure.clients.typesafe import TypeSafeClient

    return TypeSafeClient(
        http=httpx.AsyncClient(
            timeout=httpx.Timeout(8.0, connect=5.0),
            follow_redirects=False,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
    )


@lru_cache(maxsize=1)
def get_web_search_client() -> WebSearchClient:
    """Return the process-owned provider-neutral web-search client."""

    from vestry.infrastructure.clients.deepseek_web_search import (
        DeepSeekWebSearchClient,
    )

    return DeepSeekWebSearchClient()


@lru_cache(maxsize=1)
def get_proposal_service() -> ProposalService:
    """
    Get the proposal lifecycle service singleton.
    """
    from vestry.agents.ledger.tools import create_default_proposal_service

    return create_default_proposal_service(
        market_data_provider=get_market_data_engine()
    )


@lru_cache(maxsize=1)
def get_goal_prompt_service():
    """
    Get the active-goal prompt context service singleton.
    """
    from vestry.application.services.goal_prompt import GoalPromptService

    return GoalPromptService(market_data_provider=get_market_data_engine())


@lru_cache(maxsize=1)
def get_guardian_agent() -> IGuardianAgent:
    """
    Get the Guardian Agent singleton.

    Guardian is stateless and performs deterministic fact-id verification only.
    """
    from vestry.agents.guardian import GuardianAgent

    return GuardianAgent()


@lru_cache(maxsize=1)
def _get_memory_services() -> _MemoryServices:
    """Build the process-owned memory and curated-memory services together."""

    try:
        from vestry.config import get_settings
        from vestry.infrastructure.rag import MemoryService

        settings = get_settings()
        curated_enabled = settings.use_curated_memory and settings.use_tiered_memory
        memory = MemoryService(
            default_user_id=settings.default_user_id,
            use_curated_memory=curated_enabled,
        )
        curated = None
        if curated_enabled:
            curated = _build_curated_for(memory)
            if curated is not None:
                memory.attach_curated_memory_service(curated)
                logger.info("curated_memory_service_attached")
        logger.info("memory_service_created")
        return _MemoryServices(memory=memory, curated=curated)
    except Exception as e:
        logger.warning("memory_service_init_failed", error=str(e))
        return _MemoryServices(memory=None, curated=None)


def get_memory_service() -> MemoryService | None:
    """Return the process-owned conversation memory service."""

    return _get_memory_services().memory


def get_model_preferences_repository() -> ModelPreferencesRepository:
    """Return the process-owned model-preference repository."""

    memory = get_memory_service()
    if memory is None:
        raise RuntimeError("model preferences repository is unavailable")
    return memory


def get_attribution_evaluation_store() -> RagAttributionEvaluationStore | None:
    """Return the user-scoped attribution evaluation repository when RAG is on."""

    from vestry.infrastructure.rag.attribution_evaluations import (
        RagAttributionEvaluationStore,
    )

    memory = get_memory_service()
    if memory is None:
        return None
    return RagAttributionEvaluationStore(memory_service=memory)


def _build_curated_for(memory: MemoryService) -> CuratedMemoryService | None:
    """Construct a ``CuratedMemoryService`` bound to ``memory``.

    Isolated so failures here do not knock out the whole memory service —
    a missing curated layer just means ``MemoryContext.curated_memories``
    stays empty.
    """
    try:
        from vestry.infrastructure.rag.curated import CuratedMemoryService

        return CuratedMemoryService(memory_service=memory)
    except Exception as exc:
        logger.warning("curated_memory_service_init_failed", error=str(exc))
        return None


def get_curated_memory_service() -> CuratedMemoryService | None:
    """Return the curated service owned by the memory composition."""

    return _get_memory_services().curated


@lru_cache(maxsize=1)
def get_dream_profile_service():
    """Return ordinary profile storage used by public profile tools."""
    from vestry.infrastructure.rag.dream_profile import DreamProfileService

    memory = get_memory_service()
    return DreamProfileService(memory_service=memory) if memory is not None else None


@lru_cache(maxsize=1)
def get_dream_consolidation_service():
    """Return the single evidence/evaluation/commit Dream application service."""
    from vestry.application.services.dream_consolidation import (
        DreamConsolidationService,
    )

    memory = get_memory_service()
    profiles = get_dream_profile_service()
    if memory is None or profiles is None:
        return None
    return DreamConsolidationService(
        market_data_provider=get_market_data_engine(),
        memory_service=memory,
        profile_service=profiles,
    )


@lru_cache(maxsize=1)
def get_memory_extractor() -> PostTurnMemoryExtractor | None:
    """Provider for the post-turn ``PostTurnMemoryExtractor``.

    Returns ``None`` when curated memory is off, when the extractor
    feature flag is off, or when the curated service or xAI client
    couldn't initialize. The turn coordinator tolerates a ``None`` and
    silently skips post-turn extraction in that case.
    """
    from vestry.config import get_settings

    settings = get_settings()
    if not settings.use_curated_memory or not settings.extract_memories_enabled:
        return None

    curated = get_curated_memory_service()
    if curated is None:
        return None

    try:
        from vestry.runtime.post_turn.memory_extractor import (
            PostTurnMemoryExtractor,
        )

        provider_registry = get_provider_registry()
        extractor = PostTurnMemoryExtractor(
            curated=curated,
            provider_registry=provider_registry,
            settings=settings,
        )
        logger.info("memory_extractor_created")
        return extractor
    except Exception as exc:
        logger.warning("memory_extractor_init_failed", error=str(exc))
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


async def initialize_required_rag_services() -> None:
    """Eagerly establish every schema required by chat and session history."""
    memory = get_memory_service()
    rag_store = get_rag_store()
    if memory is None or rag_store is None:
        raise RuntimeError("required RAG services are unavailable")
    await memory.initialize()
    await rag_store.initialize()


@lru_cache(maxsize=1)
def get_knowledge_store() -> KnowledgeStore | None:
    """
    Get the KnowledgeStore singleton for Vestry Loop context retrieval.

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
def get_context_retrieval_service() -> ContextRetrievalService:
    """Get context retrieval with runtime-aware source availability."""
    from vestry.runtime.loop.execution import (
        AvailableSourceRetrievalQueryRewriter,
    )
    from vestry.runtime.retrieval import ContextRetrievalService

    memory_service = get_memory_service()
    knowledge_store = get_knowledge_store()
    rag_store = get_rag_store()

    return ContextRetrievalService(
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
def get_analysis_workspace_service() -> AnalysisWorkspaceService:
    """Return the process-owned persistent code analysis workspace."""

    from vestry.config import get_settings

    settings = get_settings()
    return AnalysisWorkspaceService(
        Path(settings.analysis_workspace_root).expanduser(),
        execution_policy=AnalysisExecutionPolicy(
            terminate_grace_seconds=settings.analysis_terminate_grace_seconds,
        ),
    )


@lru_cache(maxsize=1)
def _get_tool_definition_registry():
    """Build the immutable tool definition registry once per process."""
    from vestry.orchestrator.tools import create_tool_registry

    quant = get_quant_agent()
    market_data_provider = get_market_data_engine()
    proposal = get_proposal_service()
    curated = get_curated_memory_service()
    dream_consolidation_service = get_dream_consolidation_service()
    automation_service = get_automation_service()
    financial_mission_service = get_financial_mission_service()
    if dream_consolidation_service is None:
        raise RuntimeError("Dream profile tool owner is unavailable")
    if automation_service is None:
        raise RuntimeError("Automation tool owner is unavailable")
    return create_tool_registry(
        quant_agent=quant,
        market_data_provider=market_data_provider,
        proposal_service=proposal,
        curated=curated,
        dream_consolidation_service=dream_consolidation_service,
        automation_service=automation_service,
        financial_mission_service=financial_mission_service,
        analysis_workspace_service=get_analysis_workspace_service(),
        web_search_client=get_web_search_client(),
    )


def get_tool_definition_registry():
    """Return the process-wide tool definition registry for read-only introspection."""

    return _get_tool_definition_registry()


def _compile_tool_snapshot(*, request_ctx: ToolPoolRequest) -> ToolExecutionSnapshot:
    """Compile the request-scoped provider and execution contract."""
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot

    definition_registry = _get_tool_definition_registry()
    return compile_tool_execution_snapshot(definition_registry, request_ctx)


@lru_cache(maxsize=1)
def get_tool_permission_store():
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore

    return InMemoryToolPermissionStore()


@lru_cache(maxsize=1)
def get_tool_result_store():
    from vestry.orchestrator.tool_result_store import FileToolResultStore

    return FileToolResultStore()


@lru_cache(maxsize=1)
def get_provider_registry() -> ProviderRegistry:
    """Return the process-wide registry of provider-native adapters."""
    from vestry.runtime.providers import get_runtime_provider_registry

    return get_runtime_provider_registry()


@lru_cache(maxsize=1)
def get_bookkeeping_schema_provider():
    async def _provider() -> list[str]:
        from vestry.ledger.repositories.transaction import LedgerTransactionRepository
        from vestry.ledger.tag_query import bookkeeping_tag_schema_lines

        repo = LedgerTransactionRepository(
            market_data_provider=get_market_data_engine()
        )
        accounts = await repo.get_all_accounts()
        categories = await repo.get_categories()

        tag_lines = bookkeeping_tag_schema_lines()
        account_lines = [
            f"Account: {name}"
            for account in accounts
            if isinstance((name := account.get("name")), str) and name.strip()
        ]
        category_lines = [
            f"Category [{category_type}]: {path}"
            for category in categories
            if isinstance(
                (path := category.get("full_path") or category.get("name")), str
            )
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
def get_vestry_loop() -> VestryLoop:
    """Build the framework-free Vestry Loop from production services."""
    from vestry.attribution.evaluation import ShadowEvaluationRunner
    from vestry.attribution.semantic_checker import LLMSemanticChecker
    from vestry.infrastructure.rag.attribution_evaluations import (
        RagAttributionEvaluationStore,
    )
    from vestry.orchestrator.prompts.system import build_unified_system_prompt
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.chat_turn_control import PostgresChatTurnControl
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.loop.execution import build_loop_services

    retrieval_service = get_context_retrieval_service()
    tool_registry = _compile_tool_snapshot(
        request_ctx=build_vestry_loop_tool_pool_request(),
    )
    guardian_agent = get_guardian_agent()
    from vestry.config import settings

    memory_service = get_memory_service()
    chat_turn_control = (
        PostgresChatTurnControl(
            memory=memory_service,
            event_store=ChatRunEventStore(memory=memory_service),
        )
        if memory_service is not None
        else None
    )
    provider_registry = get_provider_registry()
    shadow_runner = ShadowEvaluationRunner(
        checker=LLMSemanticChecker(provider_registry=provider_registry),
        store=(
            RagAttributionEvaluationStore(memory_service=memory_service)
            if memory_service is not None
            else None
        ),
        max_concurrency=4,
    )

    return VestryLoop(
        services=build_loop_services(
            retrieval_service=retrieval_service,
            tool_registry=tool_registry,
            system_prompt_builder=build_unified_system_prompt,
            bookkeeping_schema_provider=get_bookkeeping_schema_provider(),
            active_goal_provider=get_goal_prompt_service().active_goal_summaries,
            memory_service=memory_service,
            chat_turn_control=chat_turn_control,
            guardian_agent=guardian_agent,
            tool_permission_store=get_tool_permission_store(),
            tool_result_store=get_tool_result_store(),
            provider_image_projector=get_analysis_workspace_service(),
            parallel_tool_calls=settings.parallel_tool_calls,
        ),
        provider_registry=provider_registry,
        shadow_evaluation_runner=shadow_runner,
    )


async def close_vestry_runtime() -> None:
    """Close the process-owned Vestry Loop and every resource it owns."""

    try:
        await get_vestry_loop().close()
    finally:
        try:
            if get_typesafe_client.cache_info().currsize:
                await get_typesafe_client().aclose()
                get_typesafe_client.cache_clear()
        finally:
            await get_analysis_workspace_service().aclose()


@lru_cache(maxsize=1)
def get_turn_coordinator() -> TurnCoordinator:
    """Get the process-wide coordinator around the Vestry Loop."""
    from vestry.application.services.session_titles import (
        ProviderSessionTitleGenerator,
        SessionTitleService,
    )
    from vestry.runtime.turn_coordinator import TurnCoordinator

    def provider_resolver(*, provider, provider_model):
        return get_provider_registry().resolve(
            provider=provider,
            provider_model=provider_model,
        )

    return TurnCoordinator(
        loop=get_vestry_loop(),
        memory_service=get_memory_service(),
        tool_permission_store=get_tool_permission_store(),
        tool_result_store=get_tool_result_store(),
        tool_registry_factory=lambda request_ctx: _compile_tool_snapshot(
            request_ctx=request_ctx
        ),
        memory_extractor=get_memory_extractor(),
        model_preferences_repository=get_model_preferences_repository(),
        # No provider/provider_model here: the session_title model slot
        # (settings page) owns the binding per actor.
        session_title_service=SessionTitleService(
            generator=ProviderSessionTitleGenerator(
                provider_resolver=provider_resolver,
            )
        ),
    )


@lru_cache(maxsize=1)
def get_chat_run_event_store():
    """Provider for the unified ``chat_run_events`` store (VES-168).

    Returns ``None`` when the memory service is unavailable, in which case
    the WS session-actor path is disabled (the endpoint rejects connections).
    """
    from vestry.runtime.chat_run_events import ChatRunEventStore

    memory = get_memory_service()
    if memory is None:
        logger.warning("chat_run_event_store_unavailable", reason="memory_service_none")
        return None
    return ChatRunEventStore(memory=memory)


@lru_cache(maxsize=1)
def get_automation_update_bus():
    """Return the shared PostgreSQL Automation notification bus."""
    from vestry.automation.updates import AutomationUpdateBus

    memory = get_memory_service()
    return (
        AutomationUpdateBus(connection_factory=memory.notification_connection)
        if memory is not None
        else None
    )


@lru_cache(maxsize=1)
def get_automation_service():
    """Return the durable Automation service backed by the memory database."""
    from vestry.automation.memory_store import AutomationMemoryStore
    from vestry.automation.postgres import PostgresAutomationStore
    from vestry.automation.service import AutomationService
    from vestry.config import get_settings

    def capability_catalog():
        from vestry.orchestrator.automation_capabilities import (
            build_automation_capability_catalog,
        )

        return build_automation_capability_catalog(
            get_tool_definition_registry().tool_defs
        )

    memory = get_memory_service()
    if memory is None:
        return None
    return AutomationService(
        store=PostgresAutomationStore(memory=memory),
        session_read_store=get_session_read_state_store(),
        memory_store=AutomationMemoryStore(root=get_settings().automation_root),
        capability_catalog_provider=capability_catalog,
    )


@lru_cache(maxsize=1)
def get_ledger_revision_service():
    """Return the Ledger mutation-frontier reader used to pin Mission reads."""

    from vestry.ledger.revision import LedgerRevisionService

    return LedgerRevisionService()


@lru_cache(maxsize=1)
def get_financial_mission_service():
    """Return the durable FinancialMission service backed by RAG PostgreSQL."""

    from vestry.mission.postgres import PostgresFinancialMissionStore
    from vestry.mission.service import FinancialMissionService

    memory = get_memory_service()
    if memory is None:
        return None
    return FinancialMissionService(
        store=PostgresFinancialMissionStore(memory=memory),
        revision_service=get_ledger_revision_service(),
    )


@lru_cache(maxsize=1)
def get_session_manager():
    """Provider for the resident WS :class:`SessionManager` (VES-168).

    Returns ``None`` when the event store is unavailable. The eviction loop
    is started from the app lifespan, not here.
    """
    from vestry.config import get_settings
    from vestry.mission.turn_finalizer import (
        build_financial_mission_terminal_participant,
    )
    from vestry.runtime.session_actor import SessionManager

    event_store = get_chat_run_event_store()
    if event_store is None:
        return None
    financial_mission_service = get_financial_mission_service()
    settings = get_settings()
    return SessionManager(
        coordinator=get_turn_coordinator(),
        event_store=event_store,
        proposal_service=get_proposal_service(),
        attachment_workspace=get_analysis_workspace_service(),
        terminal_commit_participant=(
            build_financial_mission_terminal_participant(
                service=financial_mission_service,
                event_store=event_store,
            )
            if financial_mission_service is not None
            else None
        ),
        grace_seconds=getattr(settings, "ws_session_grace_seconds", 30 * 60),
    )


@lru_cache(maxsize=1)
def get_session_history_service() -> SessionHistoryBackend:
    """
    Get the narrow session/history backend used by AnalysisService.
    """
    from vestry.application.services.session_history import MemorySessionHistoryBackend

    return MemorySessionHistoryBackend(memory_service=get_memory_service())


@lru_cache(maxsize=1)
def get_session_read_state_store() -> SessionReadStateStore | None:
    """Get the PostgreSQL read-cursor store for event-sourced chat sessions."""
    from vestry.infrastructure.rag.session_read_state import (
        PostgresSessionReadStateStore,
    )

    memory = get_memory_service()
    if memory is None:
        return None
    return PostgresSessionReadStateStore(memory=memory)


def get_analysis_service(
    history_service: Annotated[
        SessionHistoryBackend,
        Depends(get_session_history_service),
    ],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
    session_read_store: Annotated[
        SessionReadStateStore | None,
        Depends(get_session_read_state_store),
    ],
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
        session_read_store=session_read_store,
    )


# =====================================================
# Type Aliases for FastAPI Dependency Injection
# =====================================================

# These can be used in router function signatures for cleaner code.
QuantAgentDep = Annotated[IQuantAgent, Depends(get_quant_agent)]
GuardianAgentDep = Annotated[IGuardianAgent, Depends(get_guardian_agent)]
TurnCoordinatorDep = Annotated["TurnCoordinator", Depends(get_turn_coordinator)]
