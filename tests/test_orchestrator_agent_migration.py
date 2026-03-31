"""Focused tests for Responses-native orchestrator helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.orchestrator.agent import Orchestrator
from vestry.orchestrator.responses_loop import RuntimeCompleted


def _make_orchestrator(*, rag_rows: list[dict] | None = None) -> Orchestrator:
    """
    Build Orchestrator instance without running full __init__ side effects.
    """
    orchestrator = object.__new__(Orchestrator)
    orchestrator._all_tools = [SimpleNamespace(name="quant_get_balance")]
    orchestrator._knowledge_store = SimpleNamespace(
        search=AsyncMock(return_value=[]),
        close=AsyncMock(),
    )
    orchestrator._rag_store = SimpleNamespace(
        query=AsyncMock(return_value=rag_rows or []),
        close=AsyncMock(),
    )
    return orchestrator


def test_orchestrator_uses_shared_default_tool_pool_request_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_ctx = SimpleNamespace(name="orchestrator-tool-pool-request")
    tool_registry = SimpleNamespace(tools=[], custom_tool_handlers={})

    monkeypatch.setattr("vestry.orchestrator.agent.RagStore", lambda: SimpleNamespace())
    monkeypatch.setattr(
        "vestry.orchestrator.agent.KnowledgeStore",
        lambda: SimpleNamespace(),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.agent.XAIResponsesClient",
        lambda: SimpleNamespace(),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.agent.GeminiResponsesClient",
        lambda: SimpleNamespace(enabled=False),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.agent.DeepSeekResponsesClient",
        lambda: SimpleNamespace(enabled=False),
    )
    monkeypatch.setattr(
        "vestry.orchestrator.agent.build_orchestrator_tool_pool_request",
        lambda: request_ctx,
    )
    monkeypatch.setattr(
        Orchestrator,
        "_build_default_tools",
        lambda self: tool_registry,
    )

    orchestrator = Orchestrator()

    assert orchestrator._tool_pool_request is request_ctx
    assert orchestrator._tool_registry is tool_registry


@pytest.mark.asyncio
async def test_build_success_case_section_prefers_metadata_tools_and_preview():
    orchestrator = _make_orchestrator(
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
    assert "prior successful tool patterns" in section
    assert "How to reduce burn?" in section
    assert "quant_get_balance" in section
    assert "(similarity: 0.91)" in section


@pytest.mark.asyncio
async def test_build_success_case_section_falls_back_to_document_parsing():
    orchestrator = _make_orchestrator(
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
    assert "prior successful tool patterns" in section
    assert "optimize spending" in section
    assert "scout_search_news" in section


@pytest.mark.asyncio
async def test_build_success_case_section_returns_none_for_empty_or_invalid_rows():
    orchestrator = _make_orchestrator(rag_rows=[])
    section, count = await orchestrator._build_success_case_section(
        user_query="anything",
        limit=3,
    )
    assert section is None
    assert count == 0


@pytest.mark.asyncio
async def test_orchestrator_run_does_not_pass_dead_reasoning_request_params(monkeypatch: pytest.MonkeyPatch):
    orchestrator = _make_orchestrator()
    orchestrator._xai_client = object()
    orchestrator._tool_registry = SimpleNamespace(
        tools=[{"type": "function", "name": "quant_get_balance"}],
        custom_tool_handlers={},
    )

    captured: dict[str, object] = {}

    class _FakeResponsesAgentLoop:
        def __init__(self, *, client, custom_tool_handlers, tool_registry=None):
            captured["client"] = client
            captured["custom_tool_handlers"] = custom_tool_handlers
            captured["tool_registry"] = tool_registry

        async def run(self, **kwargs):
            captured["kwargs"] = kwargs
            yield RuntimeCompleted(
                response_id="resp_123",
                usage={"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": 0},
            )

    monkeypatch.setattr("vestry.orchestrator.agent.ResponsesAgentLoop", _FakeResponsesAgentLoop)
    monkeypatch.setattr(
        "vestry.orchestrator.agent.build_unified_system_prompt",
        lambda **_kwargs: "You are helpful.",
    )

    events = [
        event
        async for event in orchestrator.run(
            user_query="How much runway remains?",
            account_schema=["rent", "salary"],
            memory_context=None,
            model="grok-test",
        )
    ]

    assert len(events) == 1
    assert events[0].response_id == "resp_123"
    assert captured["client"] is orchestrator._xai_client
    assert captured["custom_tool_handlers"] == {}
    assert captured["tool_registry"] is orchestrator._tool_registry
    kwargs = captured["kwargs"]
    assert kwargs["model"] == "grok-test"
    assert kwargs["input"] == [
        {"role": "system", "content": "You are helpful."},
        {"role": "user", "content": "How much runway remains?"},
    ]
    assert kwargs["metadata"] == {"surface": "chat"}
    assert kwargs["include"] == ["reasoning.encrypted_content"]
    assert "instructions" not in kwargs
    assert "reasoning" not in kwargs
