from __future__ import annotations

from types import SimpleNamespace

import pytest

import vestry.infrastructure.clients.llm as llm_module
from vestry.agents.strategist.agent import StrategistAgent
from vestry.presentation.schemas.streaming import FactRow
from vestry.prompts.strategist.system import build_system_prompt


def _fact_row(**overrides: object) -> FactRow:
    payload: dict[str, object] = {
        "id": "fact_0001",
        "source": "quant",
        "kind": "metric",
        "label": "Runway",
        "numeric_value": 7.5,
        "display_value": "7.5 months",
        "unit": "months",
        "currency": None,
        "query_timestamp": "2026-03-24T00:00:00Z",
        "tool_name": "quant_runway",
        "api_endpoint": None,
        "field_path": None,
        "raw_fields": None,
        "url": None,
        "calculation_method": "cash / burn",
        "confidence": 1.0,
        "fact_scope": "user_financial",
        "group": "runway",
        "display_order": 0,
    }
    payload.update(overrides)
    return FactRow(**payload)


class _ToolStreamingLLM:
    enabled = True

    def __init__(self) -> None:
        self.chat_stream_with_tools_calls: list[dict[str, object]] = []
        self.chat_stream_calls: list[dict[str, object]] = []

    async def chat_stream_with_tools(self, **kwargs):
        self.chat_stream_with_tools_calls.append(kwargs)
        yield llm_module.TextDelta(text="Runway is ")
        yield llm_module.ToolCallDelta(
            id="call_1",
            name="cite_fact",
            arguments='{"fact_id":"fact_0001"}',
        )
        yield llm_module.TextDelta(text=" after the purchase.")

    async def chat_stream(self, **kwargs):
        self.chat_stream_calls.append(kwargs)
        yield "legacy markdown"

    async def close(self) -> None:
        return None


def test_build_system_prompt_includes_fact_citation_skill() -> None:
    prompt = build_system_prompt()

    assert "Fact Citation Skill" in prompt
    assert "cite_fact" in prompt


@pytest.mark.asyncio
async def test_synthesize_stream_uses_tool_calling_and_yields_deltas() -> None:
    agent = StrategistAgent()
    fake_llm = _ToolStreamingLLM()
    agent.llm = fake_llm

    chunks = [
        chunk
        async for chunk in agent.synthesize_stream(
            scout=None,
            quant={"metrics": {"survival_runway": {"months": 7.5}}},
            issues=[],
            user_query="How much runway remains?",
            facts=[_fact_row()],
        )
    ]

    assert [type(chunk).__name__ for chunk in chunks] == [
        "TextDelta",
        "ToolCallDelta",
        "TextDelta",
    ]
    assert getattr(chunks[1], "arguments") == '{"fact_id":"fact_0001"}'
    assert fake_llm.chat_stream_calls == []
    assert len(fake_llm.chat_stream_with_tools_calls) == 1

    call = fake_llm.chat_stream_with_tools_calls[0]
    assert call["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "cite_fact",
                "description": "Reference one fact row by id.",
                "parameters": {
                    "type": "object",
                    "properties": {"fact_id": {"type": "string"}},
                    "required": ["fact_id"],
                    "additionalProperties": False,
                },
            },
        }
    ]

    messages = call["messages"]
    assert isinstance(messages, list)
    assert messages[0]["role"] == "system"
    assert "cite_fact" in messages[0]["content"]
    assert "Output Contract" not in messages[1]["content"]
    assert "fact_0001" in messages[1]["content"]


@pytest.mark.asyncio
async def test_synthesize_stream_markdown_compat_keeps_legacy_text_path() -> None:
    agent = StrategistAgent()
    fake_llm = _ToolStreamingLLM()
    agent.llm = fake_llm

    chunks = [
        chunk
        async for chunk in agent.synthesize_stream(
            scout=None,
            quant={"metrics": {}},
            issues=[],
            markdown_compat=True,
        )
    ]

    assert chunks == ["legacy markdown"]
    assert len(fake_llm.chat_stream_calls) == 1
    assert fake_llm.chat_stream_with_tools_calls == []


@pytest.mark.asyncio
async def test_synthesize_stream_llm_disabled_yields_plain_text_delta_in_structured_mode() -> None:
    agent = StrategistAgent()
    agent.llm = SimpleNamespace(enabled=False)

    chunks = [
        chunk
        async for chunk in agent.synthesize_stream(
            scout=None,
            quant={
                "simulation": {
                    "status": "SAFE",
                    "expense_currency": "USD",
                    "expense_buffered_reporting_amount": 1000,
                    "reporting_currency": "USD",
                    "runway_post_months": 6.0,
                }
            },
            issues=[],
            markdown_compat=False,
        )
    ]

    assert [type(chunk).__name__ for chunk in chunks] == ["TextDelta"]
    assert chunks[0].text == "SAFE: Expense of USD 1,000 would leave 6.0 months runway."
