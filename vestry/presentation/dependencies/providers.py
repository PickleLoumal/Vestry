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

import asyncio
from functools import lru_cache
from pathlib import Path
from threading import Lock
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
    from vestry.infrastructure.runtime_store import RuntimeStore
    from vestry.infrastructure.runtime_store.attribution_evaluations import (
        AttributionEvaluationStore,
    )
    from vestry.market.engine import MarketDataEngine
    from vestry.orchestrator.tool_pool import ToolExecutionSnapshot
    from vestry.orchestrator.tools_web import WebSearchClient
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.model_routing import ModelPreferencesRepository
    from vestry.runtime.providers import ProviderRegistry
    from vestry.runtime.turn_coordinator import TurnCoordinator

logger = get_logger(__name__)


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

    from vestry.infrastructure.clients.inference_transport import inference_http_client
    from vestry.infrastructure.clients.typesafe import TypeSafeClient

    return TypeSafeClient(
        http=inference_http_client(
            "typesafe",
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
    from vestry.application.services.ledger_commands.service import (
        build_proposal_service,
    )

    return build_proposal_service(market_data_provider=get_market_data_engine())


@lru_cache(maxsize=1)
def get_guardian_agent() -> IGuardianAgent:
    """
    Get the Guardian Agent singleton.

    Guardian is stateless and performs deterministic fact-id verification only.
    """
    from vestry.agents.guardian import GuardianAgent

    return GuardianAgent()


@lru_cache(maxsize=1)
def get_runtime_store() -> RuntimeStore:
    from vestry.config import get_settings
    from vestry.infrastructure.runtime_store import RuntimeStore

    return RuntimeStore(default_user_id=get_settings().default_user_id)


async def initialize_runtime_store() -> None:
    await get_runtime_store().initialize()


@lru_cache(maxsize=1)
def get_memories():
    from vestry.config import get_settings
    from vestry.memories.service import Memories
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.chat_turn_control import PostgresChatTurnControl

    runtime = get_runtime_store()
    return Memories(
        root=Path(get_settings().memory_root).expanduser(),
        runtime=runtime,
        control=PostgresChatTurnControl(
            memory=runtime, event_store=ChatRunEventStore(memory=runtime)
        ),
        providers=get_provider_registry(),
        config=get_settings().memories,
        online_user_ids=get_app_update_bus().online_user_ids,
    )


def get_model_preferences_repository() -> ModelPreferencesRepository:
    """Return the process-owned model-preference repository."""

    memory = get_runtime_store()
    return memory


@lru_cache(maxsize=1)
def get_chat_suggestion_service():
    from vestry.application.services.chat_suggestions import ChatSuggestionService

    memory = get_runtime_store()
    memories = get_memories()
    return ChatSuggestionService(
        memory,
        memories,
        online_user_ids=get_app_update_bus().online_user_ids,
        foreground_active=memories.control.has_active_turns,
    )


def get_attribution_evaluation_store() -> AttributionEvaluationStore:
    """Return the user-scoped attribution evaluation repository."""

    from vestry.infrastructure.runtime_store.attribution_evaluations import (
        AttributionEvaluationStore,
    )

    memory = get_runtime_store()
    return AttributionEvaluationStore(memory_service=memory)


@lru_cache(maxsize=1)
def get_dream_profile_service():
    """Return ordinary profile storage used by public profile tools."""
    from vestry.infrastructure.runtime_store.dream_profile import DreamProfileService

    memory = get_runtime_store()
    return DreamProfileService(memory_service=memory)


@lru_cache(maxsize=1)
def get_dream_consolidation_service():
    """Return the single evidence/evaluation/commit Dream application service."""
    from vestry.application.services.dream_consolidation import (
        DreamConsolidationService,
    )

    memory = get_runtime_store()
    profiles = get_dream_profile_service()
    return DreamConsolidationService(
        market_data_provider=get_market_data_engine(),
        memory_service=memory,
        profile_service=profiles,
    )


@lru_cache(maxsize=1)
def get_analysis_workspace_service() -> AnalysisWorkspaceService:
    """Return the process-owned persistent code analysis workspace."""

    from vestry.config import get_settings
    from vestry.orchestrator.runtime_context import (
        get_runtime_user_id,
        get_suggestion_sources,
    )

    def read_roots():
        user_id = get_runtime_user_id()
        if not user_id:
            return ()
        sources = get_suggestion_sources()
        if sources is not None:
            if "memory" not in sources:
                return ()
            # Research sees only selected knowledge, not raw chat exports,
            # maintenance SQLite or historical Git objects through Python.
            root = get_memories().files(user_id).root / "knowledge"
            return (root,) if root.exists() else ()
        home = get_memories().home(user_id)
        return (home,) if home.exists() else ()

    settings = get_settings()
    from vestry.application.services.vql import build_domain_engine
    from vestry.application.services.vql_commands import build_command_executor
    from vestry.vql.catalog import describe_catalog

    async def query(arguments):
        from vestry.orchestrator.vql_runtime import (
            current_vql_context,
            prepare_vql,
            publish_vql_result,
        )

        sources = get_suggestion_sources()
        if sources is not None and "ledger" not in sources:
            raise PermissionError("Ledger is not selected for this suggestion run")
        context = current_vql_context()
        prepared = await prepare_vql(arguments, context, engine=query_engine)
        bundle = await query_engine.execute_prepared(
            prepared.handler_arguments["query"]
        )
        return await publish_vql_result(arguments, bundle, context)

    async def write(arguments):
        from vestry.orchestrator.vql_runtime import (
            current_vql_context,
            publish_vql_result,
            write_reference_value,
        )

        context = current_vql_context()
        bundle = await command_engine.execute(
            arguments, resolve_reference=lambda ref: write_reference_value(ref, context)
        )
        return await publish_vql_result(arguments, bundle, current_vql_context())

    def catalog(*, writable, **selectors):
        from vestry.application.services.ledger_commands.approval_catalog import (
            PROPOSAL_COMMANDS,
        )

        return describe_catalog(
            query_engine.catalog,
            command_engine.commands.values() if writable else PROPOSAL_COMMANDS,
            **selectors,
        )

    workspace = AnalysisWorkspaceService(
        Path(settings.analysis_workspace_root).expanduser(),
        read_roots=read_roots,
        domain_query=query,
        domain_write=write,
        domain_catalog=catalog,
        execution_policy=AnalysisExecutionPolicy(
            terminate_grace_seconds=settings.analysis_terminate_grace_seconds,
        ),
    )

    query_engine = build_domain_engine(get_market_data_engine(), workspace)
    command_engine = build_command_executor(get_market_data_engine())
    return workspace


_tool_definition_registry_build_lock = Lock()


@lru_cache(maxsize=1)
def _build_tool_definition_registry():
    """Build the immutable tool definition registry once per process."""
    from vestry.orchestrator.tools import create_tool_registry

    market_data_provider = get_market_data_engine()
    proposal = get_proposal_service()
    dream_consolidation_service = get_dream_consolidation_service()
    automation_service = get_automation_service()
    financial_mission_service = get_financial_mission_service()
    if dream_consolidation_service is None:
        raise RuntimeError("Dream profile tool owner is unavailable")
    if automation_service is None:
        raise RuntimeError("Automation tool owner is unavailable")
    return create_tool_registry(
        market_data_provider=market_data_provider,
        proposal_service=proposal,
        memory_tools=get_memories(),
        dream_consolidation_service=dream_consolidation_service,
        automation_service=automation_service,
        financial_mission_service=financial_mission_service,
        analysis_workspace_service=get_analysis_workspace_service(),
        web_search_client=get_web_search_client(),
    )


def _get_tool_definition_registry():
    # The background preparer and sync API dependencies can arrive together.
    # lru_cache keeps entries coherent but does not serialize a cache miss.
    with _tool_definition_registry_build_lock:
        return _build_tool_definition_registry()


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


def _build_vestry_loop() -> VestryLoop:
    """Build the framework-free Vestry Loop from production services."""
    from vestry.attribution.evaluation import ShadowEvaluationRunner
    from vestry.attribution.semantic_checker import LLMSemanticChecker
    from vestry.infrastructure.runtime_store.attribution_evaluations import (
        AttributionEvaluationStore,
    )
    from vestry.orchestrator.prompts.system import build_unified_system_prompt
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.chat_turn_control import PostgresChatTurnControl
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.loop.execution import build_loop_services

    tool_registry = _compile_tool_snapshot(
        request_ctx=build_vestry_loop_tool_pool_request(),
    )
    guardian_agent = get_guardian_agent()
    from vestry.config import settings

    memory_service = get_runtime_store()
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
            AttributionEvaluationStore(memory_service=memory_service)
            if memory_service is not None
            else None
        ),
        max_concurrency=4,
    )

    return VestryLoop(
        services=build_loop_services(
            tool_registry=tool_registry,
            system_prompt_builder=build_unified_system_prompt,
            proposal_service=get_proposal_service(),
            memory_service=memory_service,
            memories=get_memories(),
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


@lru_cache(maxsize=1)
def get_execution_runtime():
    from vestry.runtime.execution_runtime import ExecutionRuntime

    return ExecutionRuntime(_build_vestry_loop)


async def prepare_execution_runtime():
    return await get_execution_runtime().prepare()


def get_vestry_loop() -> VestryLoop:
    return get_execution_runtime().get_ready()


@lru_cache(maxsize=1)
def get_runtime_background_tasks() -> set[asyncio.Task]:
    return set()


async def close_vestry_runtime() -> None:
    """Close the process-owned Vestry Loop and every resource it owns."""

    async def close_cached(factory, method):
        # A failed startup may never acquire this owner. Shutdown must not
        # construct a new service just to close it.
        if factory.cache_info().currsize:
            await getattr(factory(), method)()
            factory.cache_clear()

    try:
        try:
            await close_cached(get_memories, "close")
        finally:
            await close_cached(get_execution_runtime, "close")
    finally:
        try:
            await close_cached(get_typesafe_client, "aclose")
        finally:
            await close_cached(get_analysis_workspace_service, "aclose")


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
        loop=get_vestry_loop,
        execution_ready=prepare_execution_runtime,
        background_tasks=get_runtime_background_tasks(),
        memory_service=get_runtime_store(),
        tool_permission_store=get_tool_permission_store(),
        tool_result_store=get_tool_result_store(),
        tool_registry_factory=lambda request_ctx: _compile_tool_snapshot(
            request_ctx=request_ctx
        ),
        memories=get_memories(),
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
    """Provider for the unified ``chat_run_events`` store (VES-168)."""
    from vestry.runtime.chat_run_events import ChatRunEventStore

    memory = get_runtime_store()
    return ChatRunEventStore(memory=memory)


@lru_cache(maxsize=1)
def get_app_update_bus():
    """Return the shared PostgreSQL application update bus."""
    from vestry.config import settings
    from vestry.ledger.db import ledger_notification_connection
    from vestry.runtime.app_updates import AppUpdateBus

    memory = get_runtime_store()

    runtime_factory = memory.notification_connection
    ledger_dsn = settings.ledger_db_notification_dsn or settings.ledger_db_dsn
    # Identical endpoints need just one session listening on both channels.
    ledger_factory = (
        runtime_factory
        if ledger_dsn == memory._notification_dsn
        else ledger_notification_connection
    )
    return AppUpdateBus(
        connection_factory=runtime_factory,
        ledger_connection_factory=ledger_factory,
    )


@lru_cache(maxsize=1)
def get_automation_service():
    """Return the durable Automation service backed by runtime persistence."""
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

    memory = get_runtime_store()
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
    """Return the durable FinancialMission service backed by runtime PostgreSQL."""

    from vestry.config import get_settings

    if not get_settings().financial_missions_enabled:
        return None

    from vestry.mission.postgres import PostgresFinancialMissionStore
    from vestry.mission.service import FinancialMissionService

    memory = get_runtime_store()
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
    from vestry.application.services.session_history import RuntimeSessionHistoryBackend

    return RuntimeSessionHistoryBackend(
        runtime_store=get_runtime_store(), memories=get_memories()
    )


@lru_cache(maxsize=1)
def get_session_read_state_store() -> SessionReadStateStore:
    """Get the PostgreSQL read-cursor store for event-sourced chat sessions."""
    from vestry.infrastructure.runtime_store.session_read_state import (
        PostgresSessionReadStateStore,
    )

    memory = get_runtime_store()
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
