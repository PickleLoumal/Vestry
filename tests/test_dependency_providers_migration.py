"""
Unit tests for dependency providers after MCP -> LangGraph migration.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from vestry.presentation.dependencies import providers


def _clear_provider_caches() -> None:
    providers.get_quant_tools.cache_clear()
    providers.get_scout_tools.cache_clear()
    providers.get_guardian_agent.cache_clear()
    providers.get_knowledge_store.cache_clear()
    providers.get_langgraph_retrieval_service.cache_clear()
    providers.get_graph_runtime_service.cache_clear()
    providers.get_langgraph_chat_service.cache_clear()
    providers.get_session_history_service.cache_clear()
def test_get_guardian_agent_injects_quant_eval_impl_and_quant_tools():
    _clear_provider_caches()
    try:
        quant_agent = SimpleNamespace(name="quant-agent")
        quant_tools = [SimpleNamespace(name="quant_eval_formula")]

        async def _eval_formula_impl(*_args, **_kwargs):
            return {"ok": True}

        with (
            patch.object(providers, "get_quant_agent", return_value=quant_agent),
            patch.object(providers, "get_quant_tools", return_value=tuple(quant_tools)),
            patch("vestry.agents.quant.tools.quant_eval_formula_impl", new=_eval_formula_impl),
            patch("vestry.agents.guardian.GuardianAgent") as mock_guardian_cls,
        ):
            _ = providers.get_guardian_agent()

        mock_guardian_cls.assert_called_once_with(
            eval_formula_impl=_eval_formula_impl,
            quant_agent=quant_agent,
            quant_tools=quant_tools,
        )
    finally:
        _clear_provider_caches()


def test_get_graph_runtime_service_builds_langgraph_runtime_from_production_nodes():
    _clear_provider_caches()
    try:
        retrieval_service = SimpleNamespace(name="retrieval-service")
        node_services = SimpleNamespace(name="production-node-services")
        runtime_service = SimpleNamespace(name="graph-runtime-service")

        with (
            patch.object(
                providers,
                "get_langgraph_retrieval_service",
                return_value=retrieval_service,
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
        mock_build_nodes.assert_called_once_with(retrieval_service=retrieval_service)
        mock_runtime_cls.assert_called_once_with(node_services=node_services)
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
        )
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
    analysis_service = SimpleNamespace(name="analysis-service")

    with patch(
        "vestry.application.services.analysis.AnalysisService",
        return_value=analysis_service,
    ) as mock_analysis_cls:
        service = providers.get_analysis_service(history_service=history_service)

    assert service is analysis_service
    mock_analysis_cls.assert_called_once_with(history_service=history_service)
