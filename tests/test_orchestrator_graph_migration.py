"""
Unit tests for LangGraph migration helpers in orchestrator.graph.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _stub_package(name: str, relative_path: str) -> None:
    if name in sys.modules:
        return
    package = ModuleType(name)
    package.__path__ = [str(ROOT / relative_path)]
    sys.modules[name] = package


_stub_package("vestry.orchestrator", "vestry/orchestrator")
_stub_package("vestry.infrastructure", "vestry/infrastructure")
_stub_package("vestry.infrastructure.clients", "vestry/infrastructure/clients")

graph_module = importlib.import_module("vestry.orchestrator.graph")


class _FakeGraph:
    def __init__(self, events: list[dict]) -> None:
        self._events = events

    async def astream_events(self, _payload, version: str = "v2"):
        assert version == "v2"
        for event in self._events:
            yield event


def test_build_graph_messages_returns_system_and_human_messages():
    messages = graph_module.build_graph_messages("how much did I spend?", "system prompt")
    assert len(messages) == 2
    assert messages[0].content == "system prompt"
    assert messages[1].content == "how much did I spend?"


def test_build_react_agent_requires_at_least_one_tool():
    with pytest.raises(ValueError, match="requires at least one tool"):
        graph_module.build_react_agent([])


def test_build_react_agent_rejects_duplicate_tool_names():
    duplicate_tools = [
        SimpleNamespace(name="quant_get_balance"),
        SimpleNamespace(name="quant_get_balance"),
    ]
    with pytest.raises(ValueError, match="Duplicate tool names"):
        graph_module.build_react_agent(
            all_tools=duplicate_tools,
            llm=object(),
        )


def test_build_react_agent_calls_create_react_agent():
    tools = [
        SimpleNamespace(name="quant_get_balance"),
        SimpleNamespace(name="scout_search_news"),
    ]
    llm = MagicMock()
    compiled_graph = MagicMock()

    with patch.object(graph_module, "create_react_agent", return_value=compiled_graph) as mock_create:
        result = graph_module.build_react_agent(
            all_tools=tools,
            llm=llm,
        )

    assert result is compiled_graph
    assert mock_create.call_count == 1
    called_llm = mock_create.call_args.args[0]
    called_tools = mock_create.call_args.args[1]
    assert called_llm is llm
    assert len(called_tools) == 2


def test_build_bigtool_agent_alias_exists():
    """Backward compat alias still works."""
    assert graph_module.build_bigtool_agent is graph_module.build_react_agent


@pytest.mark.asyncio
async def test_astream_events_with_adapter_emits_on_event_for_tool_lifecycle():
    events = [
        {"event": "on_chain_start", "name": "agent_node"},
        {"event": "on_tool_start", "name": "quant_get_balance"},
        {
            "event": "on_tool_end",
            "name": "quant_get_balance",
            "data": {"output": {"report": {"summary": "ok"}}},
        },
        {"event": "on_tool_start", "name": "scout_search_news"},
        {
            "event": "on_tool_error",
            "name": "scout_search_news",
            "data": {"error": "timeout after 30s"},
        },
        {"event": "on_chain_end", "name": "agent_node"},
    ]
    graph = _FakeGraph(events)

    emitted: list[tuple[str, str, str, dict | None]] = []

    def on_event(agent: str, action: str, phase: str, metadata: dict | None) -> None:
        emitted.append((agent, action, phase, metadata))

    raw_events = [
        e
        async for e in graph_module.astream_events_with_adapter(
            graph=graph,
            messages=[],
            on_event=on_event,
        )
    ]

    assert len(raw_events) == len(events)
    assert any(a == "Calling quant_get_balance" for _, a, _, _ in emitted)
    assert any(a == "Completed quant_get_balance" for _, a, _, _ in emitted)
    assert any(a.startswith("Failed scout_search_news:") for _, a, _, _ in emitted)
    assert any(m and m.get("tool") == "scout_search_news" and "error" in m for *_, m in emitted)


@pytest.mark.asyncio
async def test_astream_events_with_adapter_works_without_on_event_callback():
    events = [
        {"event": "on_tool_start", "name": "quant_get_balance"},
        {
            "event": "on_tool_end",
            "name": "quant_get_balance",
            "data": {"output": {"report": {}}},
        },
    ]
    graph = _FakeGraph(events)
    raw_events = [
        e
        async for e in graph_module.astream_events_with_adapter(
            graph=graph,
            messages=[],
            on_event=None,
        )
    ]
    assert len(raw_events) == 2
