"""
Unit tests for LangGraph-based Orchestrator migration behavior.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from vestry.domain.health import DataHealthStatus
from vestry.orchestrator.agent import Orchestrator


class _FakeGraph:
    def __init__(self, events: list[dict]) -> None:
        self._events = events

    async def astream_events(self, _payload, version: str = "v2"):
        assert version == "v2"
        for event in self._events:
            yield event


def _make_orchestrator(*, graph_events: list[dict], rag_rows: list[dict] | None = None) -> Orchestrator:
    """
    Build Orchestrator instance without running full __init__ side effects.
    """
    orchestrator = object.__new__(Orchestrator)
    orchestrator._all_tools = [SimpleNamespace(name="quant_get_balance")]
    orchestrator._graph = _FakeGraph(graph_events)
    orchestrator._llm = object()
    orchestrator._knowledge_store = SimpleNamespace(
        search=AsyncMock(return_value=[]),
        close=AsyncMock(),
    )
    orchestrator._rag_store = SimpleNamespace(
        query=AsyncMock(return_value=rag_rows or []),
        close=AsyncMock(),
    )
    return orchestrator


@pytest.mark.asyncio
async def test_build_success_case_section_prefers_metadata_tools_and_preview():
    orchestrator = _make_orchestrator(
        graph_events=[],
        rag_rows=[
            {
                "metadata": {
                    "query_preview": "How to reduce burn?",
                    "tools_used": ["quant_get_balance"],
                },
                "similarity": 0.91,
            }
        ],
    )

    section, count = await orchestrator._build_success_case_section(
        user_query="reduce burn rate",
        limit=3,
    )

    assert count == 1
    assert section is not None
    assert "Historical Successful Tool Selections" in section
    assert "How to reduce burn?" in section
    assert "quant_get_balance" in section
    assert "(similarity: 0.91)" in section


@pytest.mark.asyncio
async def test_build_success_case_section_falls_back_to_document_parsing():
    orchestrator = _make_orchestrator(
        graph_events=[],
        rag_rows=[
            {
                "metadata": {},
                "document": "Query: optimize spending\nTools: scout_search_news, quant_get_balance\nOutput Schema: general_advice",
            }
        ],
    )

    section, count = await orchestrator._build_success_case_section(
        user_query="optimize spending",
        limit=3,
    )

    assert count == 1
    assert section is not None
    assert "optimize spending" in section
    assert "scout_search_news" in section


@pytest.mark.asyncio
async def test_build_success_case_section_returns_none_for_empty_or_invalid_rows():
    orchestrator = _make_orchestrator(graph_events=[], rag_rows=[])
    section, count = await orchestrator._build_success_case_section(
        user_query="anything",
        limit=3,
    )
    assert section is None
    assert count == 0


@pytest.mark.asyncio
async def test_run_merges_tool_results_and_handles_tool_errors():
    events = [
        {"event": "on_tool_start", "name": "scout_search_news"},
        {
            "event": "on_tool_end",
            "name": "scout_search_news",
            "data": {"output": {"source_urls": ["https://example.com/news"]}},
        },
        {"event": "on_tool_start", "name": "quant_get_balance"},
        {
            "event": "on_tool_error",
            "name": "quant_get_balance",
            "data": {"error": "timeout"},
        },
    ]
    orchestrator = _make_orchestrator(graph_events=events)

    emitted: list[tuple[str, str, str, dict | None]] = []

    def on_event(agent: str, action: str, phase: str, metadata: dict | None) -> None:
        emitted.append((agent, action, phase, metadata))

    result = await orchestrator.run(
        user_query="give me latest budget view",
        on_event=on_event,
        account_schema=["Expenses:Food"],
        memory_context=None,
    )

    assert result.output_schema == "general_advice"
    assert result.health is not None
    assert result.health.status == DataHealthStatus.HEALTHY

    assert len(result.tool_calls) == 2
    assert [record.name for record in result.tool_calls] == [
        "scout_search_news",
        "quant_get_balance",
    ]
    assert result.tool_calls[0].ok is True
    assert result.tool_calls[1].ok is False
    assert result.tool_calls[1].error == "timeout"

    assert result.scout_payload is not None
    assert result.scout_payload.get("source_urls") == ["https://example.com/news"]
    assert any(action == "Tool collection complete" for _, action, _, _ in emitted)


@pytest.mark.asyncio
async def test_run_injects_success_case_section_into_system_prompt():
    orchestrator = _make_orchestrator(
        graph_events=[],
        rag_rows=[
            {
                "metadata": {
                    "query_preview": "Need cashflow triage",
                    "tools_used": ["quant_get_balance"],
                }
            }
        ],
    )
    captured: dict[str, str] = {}

    def _capture_messages(user_query: str, system_prompt: str):
        captured["query"] = user_query
        captured["system_prompt"] = system_prompt
        return []

    with patch("vestry.orchestrator.agent.build_graph_messages", side_effect=_capture_messages):
        await orchestrator.run(
            user_query="triage my monthly cashflow",
            on_event=lambda *_args, **_kwargs: None,
            memory_context=None,
        )

    assert captured["query"] == "triage my monthly cashflow"
    assert "Historical Successful Tool Selections" in captured["system_prompt"]
