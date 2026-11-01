"""Ordinary final answers retain memory metadata outside the answer body."""

from __future__ import annotations

import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import _FakeResponsesClient
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.memories.citations import split_citation
from vestry.memories.prompts import render
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeAssistantMessageDelta,
    RuntimeCompleted,
    RuntimeTextDelta,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", [None, "final_answer"])
async def test_ordinary_final_keeps_whitespace_and_records_memory_citation_once(phase):
    body = " \nThe answer keeps its leading whitespace.\n"
    prompt = render("read_path.md", base_path="/memories", memory_summary="Topics")
    start = prompt.index("<oai-mem-citation>")
    end = prompt.index("</oai-mem-citation>", start) + len("</oai-mem-citation>")
    footer = prompt[start:end].replace(
        "original-conversation-uuid", "1064d103-652f-4340-b38a-0b390b10a71e"
    )
    following = "\nOrdinary text after metadata survives."
    expected, citation = split_citation(body + footer + following)
    assert citation is not None
    assert citation.entries[0].path == "knowledge/topic.md"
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
    recorded = []

    async def record(value):
        recorded.append(value)

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            memory_usage_recorder=record,
        ).run(model="test", input="Explain")
    ]
    answer = next(event for event in events if isinstance(event, RuntimeTextDelta))
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert answer.text == expected
    assert recorded == [citation]
    assert completed.final_response_identity["item_id"] == "ordinary-final"
    assert completed.final_response_identity["memory_citation"] == citation.model_dump(
        mode="json"
    )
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
