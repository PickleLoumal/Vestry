"""Composition-root tests for the framework-free Vestry Loop runtime."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, Mock, patch

import pytest

from vestry.config import Settings
from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
from vestry.presentation.dependencies import providers


def _clear_provider_caches() -> None:
    providers.get_runtime_store.cache_clear()
    providers.get_memories.cache_clear()
    providers.get_guardian_agent.cache_clear()
    providers._build_tool_definition_registry.cache_clear()
    providers.get_execution_runtime.cache_clear()
    providers.get_turn_coordinator.cache_clear()
    providers.get_chat_run_event_store.cache_clear()
    providers.get_session_manager.cache_clear()
    providers.get_tool_permission_store.cache_clear()
    providers.get_provider_registry.cache_clear()
    providers.get_session_history_service.cache_clear()
    providers.get_session_read_state_store.cache_clear()
    providers.get_analysis_workspace_service.cache_clear()
    providers.get_web_search_client.cache_clear()


def test_quant_provider_does_not_expose_shadow_langchain_registry() -> None:
    assert not hasattr(providers, "get_quant_tools")


def test_get_guardian_agent_builds_stateless_deterministic_guardian():
    _clear_provider_caches()
    try:
        with patch("vestry.agents.guardian.GuardianAgent") as mock_guardian_cls:
            _ = providers.get_guardian_agent()

        mock_guardian_cls.assert_called_once_with()
    finally:
        _clear_provider_caches()


def test_attribution_evaluator_is_disabled_by_default_for_chat_runtime():
    assert Settings.model_fields["attribution_evaluator_enabled"].default is False


def test_runtime_composition_has_one_owner_without_rag() -> None:
    _clear_provider_caches()
    runtime = SimpleNamespace()
    try:
        with (
            patch(
                "vestry.config.get_settings",
                return_value=SimpleNamespace(default_user_id="owner-1"),
            ),
            patch(
                "vestry.infrastructure.runtime_store.RuntimeStore", return_value=runtime
            ) as runtime_cls,
        ):
            assert providers.get_runtime_store() is runtime
            assert providers.get_runtime_store() is runtime
        runtime_cls.assert_called_once_with(default_user_id="owner-1")
    finally:
        _clear_provider_caches()


def test_web_search_client_is_process_owned() -> None:
    _clear_provider_caches()
    client = SimpleNamespace(name="web-search")
    try:
        with patch(
            "vestry.infrastructure.clients.deepseek_web_search.DeepSeekWebSearchClient",
            return_value=client,
        ) as client_cls:
            assert providers.get_web_search_client() is client
            assert providers.get_web_search_client() is client

        client_cls.assert_called_once_with()
    finally:
        _clear_provider_caches()


@pytest.mark.parametrize(
    ("dream_owner", "automation_owner", "message"),
    (
        (None, SimpleNamespace(), "Dream profile tool owner is unavailable"),
        (SimpleNamespace(), None, "Automation tool owner is unavailable"),
    ),
)
def test_production_tool_registry_requires_feature_owners(
    dream_owner: object | None,
    automation_owner: object | None,
    message: str,
) -> None:
    _clear_provider_caches()
    try:
        with (
            patch.multiple(
                providers,
                get_quant_agent=Mock(return_value=SimpleNamespace()),
                get_market_data_engine=Mock(return_value=SimpleNamespace()),
                get_proposal_service=Mock(return_value=SimpleNamespace()),
                get_memories=Mock(return_value=SimpleNamespace()),
                get_dream_consolidation_service=Mock(return_value=dream_owner),
                get_automation_service=Mock(return_value=automation_owner),
            ),
            pytest.raises(RuntimeError, match=message),
        ):
            providers._get_tool_definition_registry()
    finally:
        _clear_provider_caches()


def test_native_memory_composition_uses_canonical_history_and_configuration(
    tmp_path,
) -> None:
    _clear_provider_caches()
    from vestry.memories.config import MemoryConfig

    runtime, registry, native = SimpleNamespace(), SimpleNamespace(), SimpleNamespace()
    online_user_ids = Mock(return_value=())
    config = MemoryConfig()
    try:
        with (
            patch(
                "vestry.config.get_settings",
                return_value=SimpleNamespace(
                    memory_root=str(tmp_path), memories=config
                ),
            ),
            patch.object(providers, "get_runtime_store", return_value=runtime),
            patch.object(providers, "get_provider_registry", return_value=registry),
            patch.object(
                providers,
                "get_app_update_bus",
                return_value=SimpleNamespace(online_user_ids=online_user_ids),
            ),
            patch("vestry.memories.service.Memories", return_value=native) as owner,
        ):
            assert providers.get_memories() is native
            assert providers.get_memories() is native
        owner.assert_called_once_with(
            root=tmp_path,
            runtime=runtime,
            control=ANY,
            providers=registry,
            config=config,
            online_user_ids=online_user_ids,
        )
    finally:
        _clear_provider_caches()


def test_composition_root_exposes_no_legacy_graph_factories() -> None:
    for name in (
        "get_langgraph_provider_registry",
        "get_langgraph_retrieval_service",
        "get_graph_runtime_service",
        "get_langgraph_chat_service",
        "LangGraphChatServiceDep",
        "get_curated_memory_service",
        "get_memory_extractor",
        "get_context_retrieval_service",
        "get_knowledge_store",
    ):
        assert not hasattr(providers, name)


@pytest.mark.asyncio
async def test_get_vestry_loop_builds_runtime_from_production_services():
    _clear_provider_caches()
    try:
        runtime_store = SimpleNamespace(name="runtime-store")
        memories = SimpleNamespace(name="native-memories")
        guardian_agent = SimpleNamespace(name="guardian-agent")
        tool_registry = SimpleNamespace(name="tool-registry")
        tool_pool_request = SimpleNamespace(name="vestry-loop-tool-pool-request")
        loop_services = SimpleNamespace(name="loop-services")
        loop = SimpleNamespace(name="vestry-loop")
        provider_registry = SimpleNamespace(name="provider-registry")

        with (
            patch.object(providers, "get_memories", return_value=memories),
            patch.object(
                providers,
                "get_runtime_store",
                return_value=runtime_store,
            ),
            patch.object(
                providers,
                "get_guardian_agent",
                return_value=guardian_agent,
            ),
            patch.object(
                providers,
                "build_vestry_loop_tool_pool_request",
                return_value=tool_pool_request,
            ),
            patch.object(
                providers,
                "_compile_tool_snapshot",
                return_value=tool_registry,
            ) as mock_compile_tool_snapshot,
            patch.object(
                providers,
                "get_provider_registry",
                return_value=provider_registry,
            ),
            patch(
                "vestry.runtime.loop.execution.build_loop_services",
                return_value=loop_services,
            ) as mock_build_services,
            patch(
                "vestry.runtime.loop.engine.VestryLoop",
                return_value=loop,
            ) as mock_loop_cls,
        ):
            service = await providers.prepare_execution_runtime()
            assert providers.get_vestry_loop() is service

        assert service is loop
        build_kwargs = mock_build_services.call_args.kwargs
        assert build_kwargs["memory_service"] is runtime_store
        assert build_kwargs["memories"] is memories
        assert build_kwargs["guardian_agent"] is guardian_agent
        assert build_kwargs["tool_registry"] is tool_registry
        assert callable(build_kwargs["system_prompt_builder"])
        mock_compile_tool_snapshot.assert_called_once_with(
            request_ctx=tool_pool_request
        )
        mock_loop_cls.assert_called_once_with(
            services=loop_services,
            provider_registry=provider_registry,
            shadow_evaluation_runner=ANY,
        )
    finally:
        _clear_provider_caches()


def test_get_turn_coordinator_wires_loop_and_memory_services():
    _clear_provider_caches()
    try:
        loop = SimpleNamespace(name="vestry-loop")
        memory_service = SimpleNamespace(name="memory-service")
        coordinator = SimpleNamespace(name="turn-coordinator")

        with (
            patch.object(
                providers,
                "get_vestry_loop",
                return_value=loop,
            ) as loop_factory,
            patch.object(
                providers,
                "get_runtime_store",
                return_value=memory_service,
            ),
            patch.object(
                providers,
                "get_memories",
                return_value=SimpleNamespace(),
            ),
            patch(
                "vestry.runtime.turn_coordinator.TurnCoordinator",
                return_value=coordinator,
            ) as mock_coordinator_cls,
        ):
            service = providers.get_turn_coordinator()

        assert service is coordinator
        mock_coordinator_cls.assert_called_once_with(
            loop=loop_factory,
            execution_ready=providers.prepare_execution_runtime,
            background_tasks=ANY,
            memory_service=memory_service,
            tool_permission_store=ANY,
            tool_result_store=ANY,
            tool_registry_factory=ANY,
            memories=ANY,
            model_preferences_repository=ANY,
            session_title_service=ANY,
        )
    finally:
        _clear_provider_caches()


def test_get_session_manager_injects_the_turn_coordinator() -> None:
    _clear_provider_caches()
    try:
        coordinator = SimpleNamespace(name="turn-coordinator")
        event_store = SimpleNamespace(name="event-store")
        proposal_service = SimpleNamespace(name="proposal-service")
        session_manager = SimpleNamespace(name="session-manager")

        with (
            patch.object(
                providers,
                "get_turn_coordinator",
                return_value=coordinator,
            ),
            patch.object(
                providers,
                "get_chat_run_event_store",
                return_value=event_store,
            ),
            patch.object(
                providers,
                "get_proposal_service",
                return_value=proposal_service,
            ),
            patch(
                "vestry.runtime.session_actor.SessionManager",
                return_value=session_manager,
            ) as mock_manager_cls,
        ):
            service = providers.get_session_manager()

        assert service is session_manager
        mock_manager_cls.assert_called_once_with(
            coordinator=coordinator,
            event_store=event_store,
            proposal_service=proposal_service,
            attachment_workspace=ANY,
            terminal_commit_participant=ANY,
            grace_seconds=1800,
        )
    finally:
        _clear_provider_caches()


async def test_app_prewarm_uses_the_runtime_provider_registry() -> None:
    from vestry.presentation.app import _prewarm_provider_transports

    registry = SimpleNamespace(prewarm_transports=AsyncMock(return_value={"xai": "ok"}))
    with patch.object(providers, "get_provider_registry", return_value=registry):
        await _prewarm_provider_transports()

    registry.prewarm_transports.assert_awaited_once_with()


async def test_runtime_shutdown_closes_loop_and_analysis_workspace() -> None:
    runtime = SimpleNamespace(close=AsyncMock())
    workspace_service = SimpleNamespace(aclose=AsyncMock())

    with (
        patch.object(providers, "get_execution_runtime", return_value=runtime),
        patch.object(
            providers,
            "get_analysis_workspace_service",
            return_value=workspace_service,
        ),
    ):
        await providers.close_vestry_runtime()

    runtime.close.assert_awaited_once_with()
    workspace_service.aclose.assert_awaited_once_with()


async def test_app_shutdown_closes_the_vestry_runtime_owner() -> None:
    from vestry.presentation import app as app_module

    coordinator = SimpleNamespace()
    close_runtime = AsyncMock()
    close_ledger = AsyncMock()

    with (
        patch.object(
            providers,
            "get_turn_coordinator",
            return_value=coordinator,
        ),
        patch.object(
            providers,
            "close_vestry_runtime",
            close_runtime,
        ),
        patch.object(
            providers,
            "get_provider_registry",
            side_effect=AssertionError("shutdown must not bypass VestryLoop.close"),
        ),
        patch.object(app_module, "close_ledger_engine", close_ledger),
    ):
        application = app_module.create_app()
        await app_module._shutdown(application)

    close_runtime.assert_awaited_once_with()
    close_ledger.assert_awaited_once_with()


def test_compile_tool_snapshot_reuses_base_registry_across_request_contexts():
    _clear_provider_caches()
    try:
        quant_agent = SimpleNamespace(name="quant-agent")
        proposal_service = SimpleNamespace(name="proposal-service")
        base_registry = SimpleNamespace(name="base-tool-registry", tool_defs=())

        first_request = build_vestry_loop_tool_pool_request(
            provider="xai",
            model="grok-test",
        )
        second_request = build_vestry_loop_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        )

        def _assemble_pool(_base, request):
            tools = [
                {
                    "type": "function",
                    "name": f"tool-for-{request.provider}",
                    "description": "",
                    "parameters": {"type": "object", "properties": {}},
                    "strict": False,
                }
            ]
            return SimpleNamespace(
                request=request,
                tool_defs=(),
                provider_tools=lambda: tools,
            )

        with (
            patch.object(
                providers,
                "get_quant_agent",
                return_value=quant_agent,
            ),
            patch.object(
                providers,
                "get_proposal_service",
                return_value=proposal_service,
            ),
            patch(
                "vestry.orchestrator.tools.create_tool_registry",
                return_value=base_registry,
            ) as mock_create_registry,
            patch(
                "vestry.orchestrator.tool_pool.compile_tool_execution_snapshot",
                side_effect=_assemble_pool,
            ) as mock_assemble_pool,
        ):
            first_registry = providers._compile_tool_snapshot(request_ctx=first_request)
            second_registry = providers._compile_tool_snapshot(
                request_ctx=second_request
            )

        assert mock_create_registry.call_count == 1
        mock_assemble_pool.assert_any_call(base_registry, first_request)
        mock_assemble_pool.assert_any_call(base_registry, second_request)
        assert first_registry.request == first_request
        assert second_registry.request == second_request
        assert first_registry.provider_tools()[0]["name"] == "tool-for-xai"
        assert second_registry.provider_tools()[0]["name"] == "tool-for-gemini"
    finally:
        _clear_provider_caches()


def test_get_session_history_service_wraps_memory_service():
    _clear_provider_caches()
    try:
        memory_service = SimpleNamespace(name="memory-service")
        history_service = SimpleNamespace(name="session-history-service")

        with (
            patch.object(
                providers,
                "get_runtime_store",
                return_value=memory_service,
            ),
            patch(
                "vestry.application.services.session_history.RuntimeSessionHistoryBackend",
                return_value=history_service,
            ) as mock_history_cls,
        ):
            service = providers.get_session_history_service()

        assert service is history_service
        mock_history_cls.assert_called_once_with(
            runtime_store=memory_service, memories=ANY
        )
    finally:
        _clear_provider_caches()


def test_get_analysis_service_uses_session_history_backend():
    history_service = SimpleNamespace(name="session-history-service")
    proposal_service = SimpleNamespace(name="proposal-service")
    session_read_store = SimpleNamespace(name="session-read-service")
    analysis_service = SimpleNamespace(name="analysis-service")

    with patch(
        "vestry.application.services.analysis.AnalysisService",
        return_value=analysis_service,
    ) as mock_analysis_cls:
        service = providers.get_analysis_service(
            history_service=history_service,
            proposal_service=proposal_service,
            session_read_store=session_read_store,
        )

    assert service is analysis_service
    mock_analysis_cls.assert_called_once_with(
        history_service=history_service,
        proposal_service=proposal_service,
        session_read_store=session_read_store,
    )
