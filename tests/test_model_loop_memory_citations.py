"""Ordinary final answers retain memory metadata outside the answer body."""

from __future__ import annotations

import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import _FakeResponsesClient
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeAssistantMessageDelta,
    RuntimeCompleted,
    RuntimeTextDelta,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", [None, "final_answer"])
async def test_model_cannot_author_memory_usage_or_session_links(phase):
    body = " \nThe answer keeps its leading whitespace.\n"
    footer = (
        "<oai-mem-citation><rollout_ids>1064d103-652f-4340-b38a-0b390b10a71e"
        "</rollout_ids></oai-mem-citation>"
    )
    following = "\nOrdinary text after metadata survives."
    expected = body + following
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(
                    " \n",
                    body[2:],
                    "<oai-mem-",
                    footer[len("<oai-mem-") :],
                    following,
                    item_id="ordinary-final",
                    phase=phase,
                ),
                ResponseCompleted("response", {"output_tokens": 12}),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
        ).run(model="test", input="Explain")
    ]
    answer = next(event for event in events if isinstance(event, RuntimeTextDelta))
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert answer.text == expected
    assert completed.final_response_identity["item_id"] == "ordinary-final"
    assert "memory_citation" not in completed.final_response_identity
    assert completed.usage["output_tokens"] == 12
    assert (
        "".join(
            event.text
            for event in events
            if isinstance(event, RuntimeAssistantMessageDelta)
        )
        == expected
    )
    assert len(client.create_calls) == 1
    assert not any(
        tool.get("name") == "publish_answer"
        for tool in client.create_calls[0]["tools"] or []
    )
