from __future__ import annotations

import json
from collections.abc import AsyncGenerator

import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningUpdate,
    ResponseSource,
    ResponseTextDelta,
    ResponseToolCall,
)


class _FakeResponsesClient:
    def __init__(self, streams: list[list[object]]) -> None:
        self._streams = streams
        self.create_calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
        self.create_calls.append(kwargs)
        events = self._streams.pop(0)

        async def _generator() -> AsyncGenerator[object, None]:
            for event in events:
                yield event

        return _generator()


@pytest.mark.asyncio
async def test_responses_agent_loop_executes_tool_cycle_and_resumes_previous_response() -> None:
    from vestry.orchestrator.responses_loop import (
        ResponsesAgentLoop,
        RuntimeCompleted,
        RuntimeSource,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_1",
                    tool_name="quant_get_balance",
                    arguments='{"include_breakdown":true}',
                ),
                ResponseReasoningUpdate(reasoning_tokens=2),
                ResponseCompleted(
                    response_id="resp_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 2,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Net worth is [ref:q_001]."),
                ResponseReasoningUpdate(reasoning_tokens=1),
                ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 14,
                        "reasoning_tokens": 1,
                    },
                    sources=[
                        ResponseSource(
                            url="https://example.com/runway",
                            title="Runway note",
                            source_type="web",
                        )
                    ],
                ),
            ],
        ]
    )

    async def quant_get_balance(arguments: dict[str, object]) -> dict[str, object]:
        assert arguments == {"include_breakdown": True}
        return {
            "summary": "Fetched balance snapshot",
            "facts": [
                {
                    "id": "q_001",
                    "label": "Net Worth",
                    "display_value": "HKD 100",
                }
            ],
            "balance": {"net_worth": 100},
        }

    loop = ResponsesAgentLoop(
        client=client,
        custom_tool_handlers={"quant_get_balance": quant_get_balance},
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.20-reasoning",
            input=[{"role": "user", "content": "How much am I worth?"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "quant_get_balance",
                        "description": "Get current balance snapshot.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "include_breakdown": {"type": "boolean"},
                            },
                            "additionalProperties": False,
                        },
                    },
                },
                {"type": "web_search"},
            ],
        )
    ]

    assert [type(event).__name__ for event in events] == [
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeTextDelta",
        "RuntimeSource",
        "RuntimeCompleted",
    ]

    assert events[0] == RuntimeToolStart(
        call_id="call_1",
        tool_name="quant_get_balance",
        is_native=False,
    )
    assert events[1] == RuntimeToolEnd(
        call_id="call_1",
        tool_name="quant_get_balance",
        is_native=False,
        summary="Fetched balance snapshot",
        output={
            "summary": "Fetched balance snapshot",
            "facts": [
                {
                    "id": "q_001",
                    "label": "Net Worth",
                    "display_value": "HKD 100",
                }
            ],
            "balance": {"net_worth": 100},
        },
        duration_ms=events[1].duration_ms,
        facts=[
            {
                "id": "q_001",
                "label": "Net Worth",
                "display_value": "HKD 100",
            }
        ],
    )
    assert events[1].duration_ms >= 0
    assert events[2] == RuntimeTextDelta(text="Net worth is [ref:q_001].")
    assert events[3] == RuntimeSource(
        url="https://example.com/runway",
        title="Runway note",
        source_type="web",
    )
    assert events[4] == RuntimeCompleted(
        response_id="resp_2",
        usage={
            "input_tokens": 4,
            "output_tokens": 14,
            "reasoning_tokens": 1,
        },
    )

    assert len(client.create_calls) == 2
    assert client.create_calls[0]["input"] == [
        {"role": "user", "content": "How much am I worth?"}
    ]
    assert client.create_calls[0]["stream"] is True
    assert client.create_calls[1]["previous_response_id"] == "resp_1"
    assert client.create_calls[1]["input"] == [
        {
            "type": "function_call_output",
            "call_id": "call_1",
            "output": json.dumps(
                {
                    "summary": "Fetched balance snapshot",
                    "facts": [
                        {
                            "id": "q_001",
                            "label": "Net Worth",
                            "display_value": "HKD 100",
                        }
                    ],
                    "balance": {"net_worth": 100},
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]
