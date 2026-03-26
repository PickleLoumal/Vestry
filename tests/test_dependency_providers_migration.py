"""
Unit tests for dependency providers after MCP -> LangGraph migration.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from vestry.presentation.dependencies import providers


def _clear_provider_caches() -> None:
    providers.get_orchestrator.cache_clear()
    providers.get_quant_tools.cache_clear()
    providers.get_scout_tools.cache_clear()
    providers.get_all_tools.cache_clear()
    providers.get_guardian_agent.cache_clear()


def test_get_all_tools_builds_responses_tool_registry():
    _clear_provider_caches()
    try:
        quant_agent = SimpleNamespace(name="quant-agent")
        scout_agent = SimpleNamespace(name="scout-agent")
        proposal_service = SimpleNamespace(name="proposal-service")
        registry = SimpleNamespace(name="registry")
        with (
            patch.object(providers, "get_quant_agent", return_value=quant_agent),
            patch.object(providers, "get_scout_agent", return_value=scout_agent),
            patch.object(providers, "get_proposal_service", return_value=proposal_service),
            patch("vestry.orchestrator.tools.create_all_tools", return_value=registry) as mock_create_all_tools,
        ):
            tools = providers.get_all_tools()
        assert tools is registry
        mock_create_all_tools.assert_called_once_with(
            quant_agent=quant_agent,
            scout_agent=scout_agent,
            proposal_service=proposal_service,
        )
    finally:
        _clear_provider_caches()


def test_get_orchestrator_injects_aggregated_tools():
    _clear_provider_caches()
    try:
        with (
            patch.object(providers, "get_all_tools", return_value=("tool_1", "tool_2")),
            patch("vestry.orchestrator.Orchestrator") as mock_orchestrator_cls,
        ):
            _ = providers.get_orchestrator()
            mock_orchestrator_cls.assert_called_once_with(tool_registry=("tool_1", "tool_2"))
    finally:
        _clear_provider_caches()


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
