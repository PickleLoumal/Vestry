"""
Unit tests for dependency providers after MCP -> LangGraph migration.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import ANY, patch

from vestry.config import Settings
from vestry.orchestrator.tool_pool import (
    RequestScopedToolPool,
    build_langgraph_tool_pool_request,
)
from vestry.presentation.dependencies import providers


def _clear_provider_caches() -> None:
    providers.get_quant_tools.cache_clear()
    providers.get_scout_tools.cache_clear()
    providers.get_goal_prompt_service.cache_clear()
    providers.get_guardian_agent.cache_clear()
    providers.get_knowledge_store.cache_clear()
    providers.get_langgraph_retrieval_service.cache_clear()
    providers._get_tool_definition_registry.cache_clear()
    providers._get_tool_registry.cache_clear()
    providers.get_graph_runtime_service.cache_clear()
    providers.get_langgraph_chat_service.cache_clear()
    providers.get_tool_permission_store.cache_clear()
    providers.get_langgraph_provider_registry.cache_clear()
    providers.get_session_history_service.cache_clear()
    providers.get_session_read_state_service.cache_clear()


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


def test_get_graph_runtime_service_builds_langgraph_runtime_from_production_nodes():
    _clear_provider_caches()
    try:
        retrieval_service = SimpleNamespace(name="retrieval-service")
        guardian_agent = SimpleNamespace(name="guardian-agent")
        tool_registry = SimpleNamespace(name="tool-registry")
        tool_pool_request = SimpleNamespace(name="langgraph-tool-pool-request")
        node_services = SimpleNamespace(name="production-node-services")
        runtime_service = SimpleNamespace(name="graph-runtime-service")
        provider_registry = SimpleNamespace(name="provider-registry")
        goal_prompt_service = SimpleNamespace(
            active_goal_summaries=lambda: (),
        )

        with (
            patch.object(
                providers,
                "get_langgraph_retrieval_service",
                return_value=retrieval_service,
            ),
            patch.object(
                providers,
                "get_guardian_agent",
                return_value=guardian_agent,
            ),
            patch.object(
                providers,
                "build_langgraph_tool_pool_request",
                return_value=tool_pool_request,
            ),
            patch.object(
                providers,
                "_get_tool_registry",
                return_value=tool_registry,
            ) as mock_get_tool_registry,
            patch.object(
                providers,
                "get_langgraph_provider_registry",
                return_value=provider_registry,
            ),
            patch.object(
                providers,
                "get_goal_prompt_service",
                return_value=goal_prompt_service,
            ),
            patch(
                "vestry.orchestrator.langgraph.nodes.build_production_node_services",
                return_value=node_services,
            ) as mock_build_nodes,
            patch(
                "vestry.runtime.graph_service.GraphRuntimeService",
                return_value=runtime_service,
            ) as mock_runtime_cls,
        ):
            service = providers.get_graph_runtime_service()

        assert service is runtime_service
        build_kwargs = mock_build_nodes.call_args.kwargs
        assert build_kwargs["retrieval_service"] is retrieval_service
        assert build_kwargs["guardian_agent"] is guardian_agent
        assert build_kwargs["tool_registry"] is tool_registry
        assert callable(build_kwargs["system_prompt_builder"])
        assert (
            build_kwargs["active_goal_provider"]
            is goal_prompt_service.active_goal_summaries
        )
        mock_get_tool_registry.assert_called_once_with(request_ctx=tool_pool_request)
        mock_runtime_cls.assert_called_once_with(
            node_services=node_services,
            provider_registry=provider_registry,
            shadow_evaluation_runner=ANY,
        )
    finally:
        _clear_provider_caches()


def test_get_langgraph_chat_service_wires_runtime_and_memory_services():
    _clear_provider_caches()
    try:
        runtime_service = SimpleNamespace(name="graph-runtime")
        memory_service = SimpleNamespace(name="memory-service")
        chat_service = SimpleNamespace(name="langgraph-chat-service")

        with (
            patch.object(
                providers,
                "get_graph_runtime_service",
                return_value=runtime_service,
            ),
            patch.object(
                providers,
                "get_memory_service",
                return_value=memory_service,
            ),
            patch(
                "vestry.runtime.chat_service.LangGraphChatService",
                return_value=chat_service,
            ) as mock_chat_service_cls,
        ):
            service = providers.get_langgraph_chat_service()

        assert service is chat_service
        mock_chat_service_cls.assert_called_once_with(
            runtime_service=runtime_service,
            memory_service=memory_service,
            tool_permission_store=ANY,
            tool_result_store=ANY,
            tool_registry_factory=ANY,
            provider_resolver=ANY,
            memory_extractor=ANY,
            onboarding_facade_factory=ANY,
            session_title_service=ANY,
        )
    finally:
        _clear_provider_caches()


def test_get_tool_registry_reuses_base_registry_across_request_contexts():
    _clear_provider_caches()
    try:
        quant_agent = SimpleNamespace(name="quant-agent")
        scout_agent = SimpleNamespace(name="scout-agent")
        proposal_service = SimpleNamespace(name="proposal-service")
        base_registry = SimpleNamespace(name="base-tool-registry", tool_defs=())

        first_request = build_langgraph_tool_pool_request(
            provider="xai",
            model="grok-test",
        )
        second_request = build_langgraph_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        )

        def _assemble_pool(_base, request):
            return RequestScopedToolPool(
                request=request,
                tool_defs=(),
                rendered_tools=(
                    {
                        "type": "function",
                        "name": f"tool-for-{request.provider}",
                        "description": "",
                        "parameters": {"type": "object", "properties": {}},
                        "strict": False,
                    },
                ),
                custom_tool_handlers={},
            )

        with (
            patch.object(
                providers,
                "get_quant_agent",
                return_value=quant_agent,
            ),
            patch.object(
                providers,
                "get_scout_agent",
                return_value=scout_agent,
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
                "vestry.orchestrator.tool_pool.assemble_tool_pool",
                side_effect=_assemble_pool,
            ) as mock_assemble_pool,
        ):
            first_registry = providers._get_tool_registry(request_ctx=first_request)
            second_registry = providers._get_tool_registry(request_ctx=second_request)

        assert mock_create_registry.call_count == 1
        mock_assemble_pool.assert_any_call(base_registry, first_request)
        mock_assemble_pool.assert_any_call(base_registry, second_request)
        assert first_registry.request_ctx == first_request
        assert second_registry.request_ctx == second_request
        assert first_registry.tools[0]["name"] == "tool-for-xai"
        assert second_registry.tools[0]["name"] == "tool-for-gemini"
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
                "get_memory_service",
                return_value=memory_service,
            ),
            patch(
                "vestry.application.services.session_history.MemorySessionHistoryBackend",
                return_value=history_service,
            ) as mock_history_cls,
        ):
            service = providers.get_session_history_service()

        assert service is history_service
        mock_history_cls.assert_called_once_with(memory_service=memory_service)
    finally:
        _clear_provider_caches()


def test_get_analysis_service_uses_session_history_backend():
    history_service = SimpleNamespace(name="session-history-service")
    proposal_service = SimpleNamespace(name="proposal-service")
    session_read_service = SimpleNamespace(name="session-read-service")
    analysis_service = SimpleNamespace(name="analysis-service")

    with patch(
        "vestry.application.services.analysis.AnalysisService",
        return_value=analysis_service,
    ) as mock_analysis_cls:
        service = providers.get_analysis_service(
            history_service=history_service,
            proposal_service=proposal_service,
            session_read_service=session_read_service,
        )

    assert service is analysis_service
    mock_analysis_cls.assert_called_once_with(
        history_service=history_service,
        proposal_service=proposal_service,
        session_read_service=session_read_service,
    )
