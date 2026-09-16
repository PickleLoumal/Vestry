"""A provider-owned reasoning item must survive store=False continuation."""

import copy

import pytest

from tests.test_llm_tool_stream import (
    _event,
    _FakeHttpClient,
    _FakeStreamResponse,
    _sse_payload,
)
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient


@pytest.mark.asyncio
@pytest.mark.parametrize("encrypted", [False, True])
async def test_reasoning_envelope_round_trips_in_stream_and_restart(
    monkeypatch, encrypted
):
    reasoning = {"id": "reason-1", "type": "reasoning", "summary": []}
    if encrypted:
        reasoning["encrypted_content"] = "opaque-provider-envelope"
    original = copy.deepcopy(reasoning)
    http = _FakeHttpClient(
        stream_response=_FakeStreamResponse(
            text_body=_sse_payload(
                _event(
                    "response.completed",
                    response={"id": "first", "output": [reasoning], "usage": {}},
                    sequence_number=1,
                ),
            )
        )
    )
    first = XAIResponsesClient(api_key="test-key")
    monkeypatch.setattr(first, "_get_http", lambda: http)
    events = [
        e
        async for e in await first.create(
            model="grok-test", input="Question", stream=True
        )
    ]
    completed = next(e for e in events if isinstance(e, ResponseCompleted))
    assert completed.continuation_state["input"][-1] == original

    # A fresh adapter must preserve the same envelope when loading a checkpoint.
    resumed = XAIResponsesClient(api_key="test-key")
    monkeypatch.setattr(resumed, "_get_http", lambda: http)
    _ = [
        e
        async for e in await resumed.create(
            model="grok-test",
            input=[{"role": "user", "content": "Continue"}],
            continuation_state=completed.continuation_state,
            stream=True,
        )
    ]
    assert http.stream_calls[-1]["body"]["input"][1] == original
    assert http.stream_calls[-1]["body"]["store"] is False
    assert reasoning == original
