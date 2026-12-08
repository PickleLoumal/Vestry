from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import replace
from functools import wraps
from pathlib import Path

import httpx
import pytest

from tests.support.responses import assistant_message_events
from tests.support.vql_publication import returned_item
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseToolCall,
    ResponseWebSearchAction,
    ResponseWebSearchActivity,
    ResponseWebSearchSource,
)
from vestry.orchestrator.tool_contract import ExecutionMode, ToolRuntimeSpec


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
@pytest.mark.parametrize("phase", [None, "final_answer"])
@pytest.mark.parametrize("encoding", ["plain", "json", "literal_whitespace"])
async def test_structured_answer_request_preserves_markdown_and_follow_ups(
    phase: str | None, encoding: str
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessageDelta,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import ModelAnswer

    markdown = (
        "## 有本月收据\n\n附件已读取。\n\n| 类别 | 状态 |\n|---|---|\n| 收据 | 已读 |"
    )
    actions = [
        {"kind": "question", "label": "哪些费用有变化", "prompt": "哪些费用有变化"}
    ]
    wire_text = (
        json.dumps(
            {"markdown": markdown, "suggested_actions": actions}, ensure_ascii=False
        )
        if encoding != "plain"
        else markdown
    )
    if encoding == "literal_whitespace":
        wire_text = wire_text.replace(r"\n", "\n")
    # Whitespace and individual characters may arrive in separate SSE chunks.
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(" \n", *wire_text, phase=phase),
                ResponseCompleted(response_id="answer-format", usage={}),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="deepseek-flash",
            input=[{"role": "user", "content": "只读查看收据。"}],
            metadata={"provider": "deepseek"},
            text=ModelAnswer.response_format(),
        )
    ]

    assert len(client.create_calls) == 1
    assert client.create_calls[0]["text"] == ModelAnswer.response_format()
    final_text = next(e.text for e in events if isinstance(e, RuntimeTextDelta))
    assert final_text.strip() == markdown
    streamed_text = "".join(
        e.text for e in events if isinstance(e, RuntimeAssistantMessageDelta)
    )
    assert streamed_text.strip() == markdown
    completed = next(e for e in events if isinstance(e, RuntimeCompleted))
    assert [a.model_dump() for a in completed.suggested_actions] == (
        actions if encoding != "plain" else []
    )
    assert completed.final_response_identity["phase"] == "final_answer"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        '{"markdown":"partial\x00answer","suggested_actions":[]}',
        '{"markdown":"partial answer","suggested_actions":"invalid"}',
    ],
)
async def test_invalid_answer_uses_existing_bounded_provider_recovery(invalid):
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import ModelAnswer

    valid = json.dumps({"markdown": "Complete answer.", "suggested_actions": []})
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(raw, phase="final_answer", item_id=item_id),
                ResponseCompleted(response_id=item_id, usage={}),
            ]
            for raw, item_id in ((invalid, "invalid"), (valid, "accepted"))
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test",
            input="Answer.",
            text=ModelAnswer.response_format(),
        )
    ]
    assert len(client.create_calls) == 2
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [
        "Complete answer."
    ]
    assert next(e for e in events if isinstance(e, RuntimeCompleted)).response_id == "accepted"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "plugin_id", ["budget", "pdf", "spreadsheets", "gmail", "goal"]
)
async def test_accepted_steer_forces_same_turn_provider_follow_up(plugin_id) -> None:
    from tests.test_tools_registry_golden import _build_registry
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import PendingTurnInput
    from vestry.runtime.plugin_mentions import PLUGIN_MENTION_DEFINITIONS

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("第一段"),
                ResponseCompleted(response_id="resp-1", usage={}),
            ],
            [
                *assistant_message_events("结合补充后的回答"),
                ResponseCompleted(response_id="resp-2", usage={}),
            ],
        ]
    )
    pending = [
        PendingTurnInput(
            client_user_message_id="message-2",
            input=(
                {"type": "text", "text": "补充条件"},
                {
                    "type": "mention",
                    "name": "untrusted-client-label",
                    "path": f"plugin://{plugin_id}",
                },
            ),
        )
    ]
    drain_count = 0

    async def pending_input_source() -> tuple[PendingTurnInput, ...]:
        nonlocal drain_count
        drain_count += 1
        if pending:
            return (pending.pop(),)
        return ()

    events = [
        event
        async for event in ModelToolLoop(
            client=client, tool_registry=_build_registry()
        ).run(
            model="qwen-test",
            input=[{"role": "user", "content": "原始问题"}],
            metadata={"run_id": "turn-1", "provider": "qwen"},
            runtime_metadata={
                "input_items": [
                    {"type": "text", "text": "[@pdf](plugin://pdf)"},
                    {"type": "mention", "path": "plugin://pdf"},
                ]
            },
            pending_input_source=pending_input_source,
        )
    ]

    assert len(client.create_calls) == 2
    first_hints = [
        m for m in client.create_calls[0]["input"] if m.get("role") == "developer"
    ]
    assert len(first_hints) == 1
    assert "`PDF` plugin" in first_hints[0]["content"]
    second = client.create_calls[1]["input"]
    assert second[-2] == {"type": "message", "role": "user", "content": "补充条件"}
    assert second[-1]["role"] == "developer"
    assert (
        f"`{PLUGIN_MENTION_DEFINITIONS[plugin_id].label}` plugin"
        in second[-1]["content"]
    )
    assert not any(
        item.get("role") == "system" for item in client.create_calls[1]["input"]
    )
    assert drain_count == 2
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "结合补充后的回答"
    ]
    retracted = [
        event
        for event in events
        if isinstance(event, RuntimeAssistantMessage) and event.status == "retracted"
    ]
    assert [event.text for event in retracted] == ["第一段"]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    steered = [
        item
        for item in completed.response_items
        if getattr(item, "client_user_message_id", None) == "message-2"
    ]
    assert len(steered) == 1
    assert steered[0].content == "补充条件"
    assert [
        m.content
        for m in completed.response_items
        if getattr(m, "role", None) == "developer"
    ] == [first_hints[0]["content"], second[-1]["content"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("with_text", [False, True])
async def test_steered_image_is_projected_for_provider_and_retained_as_reference(
    with_text: bool,
) -> None:
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted
    from vestry.runtime.loop.models import PendingTurnInput

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("first"),
                ResponseCompleted(
                    response_id="r1",
                    usage={"input_tokens": 100, "output_tokens": 10},
                    usage_reported=True,
                ),
            ],
            [
                *assistant_message_events("image received"),
                ResponseCompleted(
                    response_id="r2",
                    usage={"input_tokens": 100, "output_tokens": 10},
                    usage_reported=True,
                ),
            ],
        ]
    )
    image = {
        "type": "image",
        "sourceId": "attachment:steer",
        "name": "card-b.png",
        "relativePath": "attachments/card-b.png",
        "mediaType": "image/png",
        "sha256": "a" * 64,
        "byteLength": 10,
        "detail": "high",
    }
    pending = [
        PendingTurnInput(
            client_user_message_id="image-followup",
            input=(
                *(({"type": "text", "text": "Read this image"},) if with_text else ()),
                image,
            ),
        )
    ]

    async def drain():
        return (pending.pop(),) if pending else ()

    class Projector:
        async def provider_image_data_url(self, **kwargs):
            assert kwargs["owner_id"] == "user-1"
            assert kwargs["source_id"] == "attachment:steer"
            return "data:image/png;base64,provider-only"

    executor = object.__new__(AgentTurnExecutor)
    executor._provider_image_projector = Projector()
    context = TurnContextSnapshot.from_chat_stream(
        run_id="turn-image",
        query="Original",
        session_id="thread-1",
        actor="user-1",
        provider="deepseek",
        provider_model="deepseek-flash",
    )
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="qwen-test",
            input=[{"role": "user", "content": "Original"}],
            metadata={"run_id": "turn-image", "provider": "qwen"},
            pending_input_source=drain,
            provider_input_projector=lambda items: (
                executor._materialize_provider_images(items, context)
            ),
        )
    ]
    content = client.create_calls[1]["input"][-1]["content"]
    assert any(
        part.get("type") == "input_image" and part["image_url"].startswith("data:")
        for part in content
    )
    assert "Attached workspace files" in content[-1]["text"]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    retained = next(
        item
        for item in completed.response_items
        if getattr(item, "client_user_message_id", None) == "image-followup"
    )
    assert any(part.get("type") == "input_image_ref" for part in retained.content)
    assert "base64" not in json.dumps(retained.model_dump(mode="json"))


@pytest.mark.asyncio
async def test_httpx_connect_error_is_retried_with_opaque_message() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeTextDelta,
    )

    class OpaqueConnectErrorClient:
        def __init__(self) -> None:
            self.calls = 0

        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            self.calls += 1
            attempt = self.calls

            async def stream() -> AsyncGenerator[object, None]:
                if attempt == 1:
                    raise httpx.ConnectError("Application error")
                for event in assistant_message_events("recovered"):
                    yield event
                yield ResponseCompleted(
                    response_id="resp-recovered",
                    usage={},
                )

            return stream()

    client = OpaqueConnectErrorClient()
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="qwen3-max-preview",
            input=[{"role": "user", "content": "hello"}],
            metadata={"provider": "qwen"},
        )
    ]

    assert client.calls == 2
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "recovered"
    ]


def test_model_tool_loop_hard_cut_removes_legacy_module_and_class() -> None:
    import importlib.util

    from vestry.runtime.loop import model_loop

    assert importlib.util.find_spec("vestry.orchestrator.responses_loop") is None
    assert not hasattr(model_loop, "ResponsesAgentLoop")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure, expected_message",
    [
        (RuntimeError("connection reset by peer"), "connection reset by peer"),
        (httpx.ReadTimeout(""), "ReadTimeout"),
        (httpx.RemoteProtocolError(""), "RemoteProtocolError"),
    ],
)
async def test_retryable_midstream_disconnect_retracts_partial_item_and_resumes(
    failure, expected_message
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeStreamError,
        RuntimeTextDelta,
        RuntimeWebSearchActivity,
    )
    from vestry.runtime.run_usage import run_usage_registry

    class MidstreamClient:
        def __init__(self) -> None:
            self.calls = 0

        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            self.calls += 1
            attempt = self.calls

            async def stream() -> AsyncGenerator[object, None]:
                if attempt == 1:
                    yield ResponseWebSearchActivity(
                        item_id="search-retry",
                        status="started",
                        output_index=0,
                        action=ResponseWebSearchAction(
                            kind="search",
                            query="latest evidence",
                        ),
                    )
                    yield ResponseAssistantMessageStart(
                        item_id="msg-partial",
                        phase="final_answer",
                        output_index=1,
                    )
                    yield ResponseAssistantMessageDelta(
                        item_id="msg-partial",
                        phase="final_answer",
                        text="partial",
                        output_index=1,
                    )
                    raise failure
                yield ResponseAssistantMessageStart(
                    item_id="msg-answer",
                    phase="final_answer",
                    output_index=0,
                )
                yield ResponseAssistantMessageDelta(
                    item_id="msg-answer",
                    phase="final_answer",
                    text="answer",
                    output_index=0,
                )
                yield ResponseAssistantMessageDone(
                    item_id="msg-answer",
                    phase="final_answer",
                    text="answer",
                    output_index=0,
                )
                yield ResponseCompleted(
                    response_id="resp-recovered",
                    usage={"input_tokens": 3, "output_tokens": 2},
                    usage_reported=True,
                )

            return stream()

    client = MidstreamClient()
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({}, include_native_web_search=True),
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "hello"}],
            metadata={"run_id": "run-midstream", "provider": "glm"},
        )
    ]

    assert client.calls == 2
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "answer"
    ]
    starts = [
        event for event in events if isinstance(event, RuntimeAssistantMessageStart)
    ]
    deltas = [
        event for event in events if isinstance(event, RuntimeAssistantMessageDelta)
    ]
    assert [event.phase for event in starts] == ["final_answer", "final_answer"]
    assert [event.text for event in deltas] == ["partial", "answer"]
    assert deltas[0].item_id != deltas[1].item_id
    retractions = [
        event
        for event in events
        if isinstance(event, RuntimeAssistantMessage) and event.status == "retracted"
    ]
    assert [(event.item_id, event.text) for event in retractions] == [
        (deltas[0].item_id, "partial")
    ]
    stream_errors = [event for event in events if isinstance(event, RuntimeStreamError)]
    observed_errors = [
        (event.message, event.attempt, event.retry_after_ms) for event in stream_errors
    ]
    assert observed_errors == [(expected_message, 1, 0)]
    search_events = [
        event for event in events if isinstance(event, RuntimeWebSearchActivity)
    ]
    assert [
        (event.provider_item_id, event.status, event.provider_turn)
        for event in search_events
    ] == [
        ("search-retry", "started", 0),
        ("search-retry", "failed", 0),
    ]
    assert events.index(search_events[1]) < events.index(stream_errors[0])
    snapshot = run_usage_registry.get("run-midstream")
    assert snapshot is not None
    assert snapshot.provider_attempts.started == 2
    assert snapshot.provider_attempts.completed == 1
    assert snapshot.provider_attempts.failed == 1
    assert snapshot.provider_attempts.retried == 1
    assert snapshot.provider_attempts.usage_reported_attempts == 1
    assert snapshot.provider_attempts.usage_missing_attempts == 0
    assert snapshot.provider_attempts.unknown_usage_attempts == 1
    assert snapshot.provider_attempts.usage.input_tokens == 3
    assert snapshot.provider_attempts.usage.output_tokens == 2
    assert snapshot.provider_attempts.provider_usage_evaluable is False
    run_usage_registry.discard("run-midstream")


@pytest.mark.asyncio
async def test_provider_error_can_bound_retry_attempts_below_global_policy() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, ProviderRetryPolicy

    class BoundedProtocolError(RuntimeError):
        retryable = True
        max_attempts = 2

    class InvalidProtocolClient:
        def __init__(self) -> None:
            self.calls = 0

        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            self.calls += 1

            async def stream() -> AsyncGenerator[object, None]:
                raise BoundedProtocolError("ambiguous provider output")
                yield  # pragma: no cover

            return stream()

    client = InvalidProtocolClient()
    with pytest.raises(BoundedProtocolError):
        _ = [
            event
            async for event in ModelToolLoop(
                client=client,
                provider_retry_policy=ProviderRetryPolicy(
                    max_attempts=4,
                    base_delay_seconds=0,
                    max_delay_seconds=0,
                ),
            ).run(
                model="deepseek-v4-pro",
                input=[{"role": "user", "content": "lookup"}],
                metadata={"provider": "deepseek"},
            )
        ]

    assert client.calls == 2


@pytest.mark.asyncio
async def test_insufficient_system_resource_retries_before_answer_publication() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeAssistantMessageDelta,
        RuntimeTextDelta,
    )

    class ResourceLimitedClient:
        def __init__(self) -> None:
            self.calls = 0

        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            self.calls += 1
            attempt = self.calls

            async def stream() -> AsyncGenerator[object, None]:
                if attempt == 1:
                    for event in assistant_message_events("partial"):
                        yield event
                    yield ResponseCompleted(
                        response_id="resp-resource-limited",
                        usage={"input_tokens": 3, "output_tokens": 1},
                        usage_reported=True,
                        finish_reason="insufficient_system_resource",
                    )
                    return
                for event in assistant_message_events("answer"):
                    yield event
                yield ResponseCompleted(
                    response_id="resp-recovered",
                    usage={"input_tokens": 3, "output_tokens": 2},
                    usage_reported=True,
                    finish_reason="stop",
                )

            return stream()

    client = ResourceLimitedClient()
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "hello"}],
            metadata={"provider": "deepseek"},
        )
    ]

    assert client.calls == 2
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "answer"
    ]
    assert [
        event.text
        for event in events
        if isinstance(event, RuntimeAssistantMessageDelta)
    ] == ["partial", "answer"]


@pytest.mark.asyncio
async def test_content_filter_fails_closed_without_retry() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeAssistantMessageDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("blocked preview"),
                ResponseCompleted(
                    response_id="resp-filtered",
                    usage={"input_tokens": 3, "output_tokens": 1},
                    usage_reported=True,
                    finish_reason="content_filter",
                ),
            ]
        ]
    )
    emitted: list[object] = []

    with pytest.raises(RuntimeError, match="content_filter"):
        async for event in ModelToolLoop(
            client=client,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=3,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "hello"}],
            metadata={"provider": "deepseek"},
        ):
            emitted.append(event)

    assert len(client.create_calls) == 1
    assert [
        event.text
        for event in emitted
        if isinstance(event, RuntimeAssistantMessageDelta)
    ] == ["blocked preview"]


@pytest.mark.asyncio
async def test_retry_and_checkpoint_resume_next_frontier_without_repeating_tool() -> (
    None
):
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
    )

    class FlakyClient:
        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
            self.create_calls.append(kwargs)
            attempt = len(self.create_calls)

            async def stream() -> AsyncGenerator[object, None]:
                if attempt == 1:
                    raise RuntimeError("GLM API error 503: temporarily unavailable")
                if attempt == 2:
                    yield ResponseToolCall(
                        call_id="call_once",
                        tool_name="lookup",
                        arguments="{}",
                    )
                    yield ResponseCompleted(
                        response_id="resp_tools",
                        usage={},
                        continuation_state={
                            "schema_version": 1,
                            "provider": "glm",
                            "messages": [{"role": "assistant", "tool_calls": []}],
                        },
                    )
                    return
                for event in assistant_message_events("done"):
                    yield event
                yield ResponseCompleted(
                    response_id="resp_final",
                    usage={},
                )

            return stream()

    tool_runs = 0

    @_runtime_tool_handler
    async def lookup(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal tool_runs
        tool_runs += 1
        return {"ok": True}

    checkpoints = []

    async def checkpoint(state):
        checkpoints.append(state)

    client = FlakyClient()
    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"lookup": lookup}),
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "lookup"}],
            metadata={"run_id": "run-durable", "provider": "glm"},
            runtime_metadata={
                "session_id": "session-durable",
                "actor": "user-1",
                "provider": "glm",
            },
            frontier_checkpoint_sink=checkpoint,
        )
    ]

    assert tool_runs == 1
    assert len(checkpoints) == 1
    assert checkpoints[0].previous_response_id == "resp_tools"
    assert checkpoints[0].next_input[0]["call_id"] == "call_once"
    assert checkpoints[0].loop_state.compaction_initial_input == (
        {"role": "user", "content": "lookup"},
    )
    assert client.create_calls[2]["previous_response_id"] == "resp_tools"
    assert client.create_calls[2]["continuation_state"] == {
        "schema_version": 1,
        "provider": "glm",
        "messages": [{"role": "assistant", "tool_calls": []}],
    }


@pytest.mark.asyncio
async def test_frontier_keeps_estimated_prefill_when_usage_is_unreported(
    monkeypatch,
) -> None:
    from vestry.runtime.loop.compaction import estimate_provider_input_budget
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.loop_state import CompactionPrefill, ResponsesLoopState

    def forbid_history_round_trip(_self):
        pytest.fail("Frontier construction must not serialize all historical items")

    monkeypatch.setattr(ResponsesLoopState, "to_payload", forbid_history_round_trip)

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-unreported-usage",
                    tool_name="lookup",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-unreported-usage",
                    usage={"input_tokens": 0},
                    usage_reported=False,
                ),
            ],
            [
                *assistant_message_events("done"),
                ResponseCompleted(
                    response_id="resp-final",
                    usage={"input_tokens": 0},
                    usage_reported=False,
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def lookup(_arguments: dict[str, object]) -> dict[str, object]:
        return {"ok": True}

    committed = []

    async def commit(state):
        committed.append(state)

    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"lookup": lookup}),
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "lookup"}],
            metadata={"run_id": "run-unreported-usage", "provider": "glm"},
            frontier_checkpoint_sink=commit,
        )
    ]

    assert committed[0].active_context_tokens is None
    assert committed[0].frontier_index == 1
    assert committed[0].loop_state.compaction_prefill == CompactionPrefill(
        source="estimated",
        input_tokens=estimate_provider_input_budget(
            [{"role": "user", "content": "lookup"}],
            request_overhead=committed[0].request_overhead,
        ).estimated_tokens,
    )


@pytest.mark.asyncio
async def test_frontier_active_context_matches_codex_server_total_and_local_items() -> (
    None
):
    from vestry.runtime.loop.compaction import estimate_provider_input_budget
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-reported-usage",
                    tool_name="lookup",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-reported-usage",
                    usage={"input_tokens": 100, "output_tokens": 25},
                    usage_reported=True,
                    active_context_tokens=140,
                ),
            ],
            [
                *assistant_message_events("done"),
                ResponseCompleted(
                    response_id="resp-final",
                    usage={"input_tokens": 130, "output_tokens": 2},
                    usage_reported=True,
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def lookup(_arguments: dict[str, object]) -> dict[str, object]:
        return {"ok": True}

    committed = []

    async def commit(state):
        committed.append(state)

    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"lookup": lookup}),
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "lookup"}],
            metadata={"run_id": "run-reported-usage", "provider": "glm"},
            frontier_checkpoint_sink=commit,
        )
    ]

    assert committed[0].active_context_tokens == (
        140 + estimate_provider_input_budget(committed[0].next_input).estimated_tokens
    )


@pytest.mark.asyncio
async def test_frontier_compaction_checkpoint_reaches_durable_commit_sink(
    monkeypatch,
) -> None:
    from vestry.runtime.durable_intent import (
        IntentFrontierCompaction,
        stable_payload_sha256,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.loop_state import CompactionPrefill, ResponsesLoopState
    from vestry.runtime.transcript_items import (
        ContextCheckpointCapsule,
        ContextCheckpointItem,
        response_item_from_message,
    )

    def forbid_history_round_trip(_self):
        pytest.fail("Compacted frontier must not serialize and rebuild all its items")

    monkeypatch.setattr(ResponsesLoopState, "to_payload", forbid_history_round_trip)

    from vestry.runtime.skills.skill_tool import skill_tool_handler

    reads = []
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-compact",
                    tool_name="lookup",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-tools",
                    usage={"input_tokens": 90_000},
                ),
            ],
            [
                ResponseToolCall(call_id="after-compaction", tool_name="lookup", arguments="{}"),
                ResponseCompleted(response_id="resp-after", usage={"input_tokens": 100}),
            ],
            [
                *assistant_message_events("done"),
                ResponseCompleted(
                    response_id="resp-final",
                    usage={"input_tokens": 100},
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def lookup(_arguments: dict[str, object]) -> dict[str, object]:
        result = await skill_tool_handler({"skill": "bookkeeping", "resource": "payments.md"})
        reads.append(result)
        return result

    summary_item = response_item_from_message(
        role="user",
        content="summary",
        run_id="run-compact",
    )
    checkpoint = ContextCheckpointItem(
        message="summary",
        replacement_history=[summary_item],
        original_item_count=3,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-compact",
        capsule=ContextCheckpointCapsule(
            window_id="cw_current",
            first_window_id="cw_first",
            previous_window_id="cw_previous",
            provider="glm",
            model="glm-5.2",
            active_user_request_sha256=stable_payload_sha256("lookup"),
            tool_snapshot_id="sha256:" + "1" * 64,
            input_tokens_before=90_000,
            compaction_request_tokens=80_000,
            input_tokens_after=123,
            reserved_output_tokens=4_096,
            rewritten_tool_outputs=0,
            omitted_tool_output_bytes=0,
            removed_history_groups=0,
        ),
    )

    async def compact(_state):
        if len(reads) != 1:
            return None
        return IntentFrontierCompaction(
            next_input=[{"role": "user", "content": "summary"}],
            response_items=(summary_item.model_dump(mode="json", exclude_none=True),),
            checkpoint=checkpoint,
            prefill_input_tokens=123,
        )

    committed = []

    async def commit(state):
        committed.append(state)

    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"lookup": lookup}),
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "lookup"}],
            metadata={"run_id": "run-compact", "provider": "glm"},
            frontier_compactor=compact,
            frontier_checkpoint_sink=commit,
        )
    ]

    assert client.create_calls[1]["previous_response_id"] is None
    assert client.create_calls[1]["input"] == [{"role": "user", "content": "summary"}]
    assert len(reads) == 2
    assert reads[0]["entry_protocol_markdown"]
    assert "entry_protocol_markdown" not in reads[1]
    assert reads[0]["protocol_markdown"] == reads[1]["protocol_markdown"]
    assert "payment.pay_statement" in reads[1]["protocol_markdown"]
    assert sum(item.compacted for item in committed) == 1
    assert committed[0].compacted is True
    assert committed[0].frontier_index == 1
    assert committed[0].compaction_checkpoint == checkpoint
    assert committed[0].loop_state.compaction_prefill == CompactionPrefill(
        source="estimated",
        input_tokens=123,
    )
    assert committed[0].loop_state.compaction_initial_input == ()
    assert committed[0].loop_state.first_compaction_window_id == "cw_first"
    assert committed[0].loop_state.current_compaction_window_id == "cw_current"


def test_compaction_prefill_state_round_trips_and_rejects_old_schema() -> None:
    from vestry.runtime.loop_state import CompactionPrefill, ResponsesLoopState

    current = ResponsesLoopState.create(
        compaction_count=2,
        compaction_initial_input=(
            {"role": "system", "content": "system"},
            {"role": "user", "content": "original request"},
        ),
        compaction_prefill=CompactionPrefill(
            source="server_observed",
            input_tokens=91_000,
        ),
    )

    assert ResponsesLoopState.from_payload(current.to_payload()) == current
    assert current.compaction_initial_input[-1]["content"] == "original request"

    with pytest.raises(ValueError, match="schema_version"):
        ResponsesLoopState.from_payload({"schema_version": 8})
    with pytest.raises(ValueError, match="Field required"):
        ResponsesLoopState.from_payload({"schema_version": 9})


def test_loop_state_updates_share_typed_history_and_validate_changes(monkeypatch):
    from vestry.runtime.loop_state import ResponsesLoopState

    original = ResponsesLoopState.create(
        response_items=tuple(
            {"type": "message", "role": "user", "content": f"input-{index}"}
            for index in range(1000)
        )
    )

    def no_json_round_trip(*_args, **_kwargs):
        pytest.fail("An in-memory state update serialized the transcript")

    monkeypatch.setattr(ResponsesLoopState, "to_payload", no_json_round_trip)
    updated = original.updated(consumed_input_ordinal=7)
    assert original.consumed_input_ordinal == 0
    assert updated.consumed_input_ordinal == 7
    assert all(
        before is after
        for before, after in zip(
            original.response_items, updated.response_items, strict=True
        )
    )
    with pytest.raises(ValueError):
        original.updated(consumed_input_ordinal=-1)
    with pytest.raises(ValueError):
        original.updated(response_items=({"type": "invalid"},))


@pytest.mark.asyncio
async def test_fallback_model_is_used_only_at_a_fresh_provider_boundary() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeTextDelta,
    )

    class ModelFallbackClient:
        def __init__(self) -> None:
            self.models: list[str] = []

        async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
            model = str(kwargs["model"])
            self.models.append(model)

            async def stream() -> AsyncGenerator[object, None]:
                if model == "glm-5.2":
                    raise RuntimeError("GLM API error 503: temporarily unavailable")
                for event in assistant_message_events("fallback answer"):
                    yield event
                yield ResponseCompleted(
                    response_id="resp-fallback",
                    usage={},
                )

            return stream()

    client = ModelFallbackClient()
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=1,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "answer"}],
            metadata={"run_id": "run-fallback", "provider": "glm"},
            fresh_chain_fallback_models=("glm-5.1",),
        )
    ]

    assert client.models == ["glm-5.2", "glm-5.1"]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "fallback answer"
    ]


def _runtime_tool_handler(
    handler: Callable[
        [dict[str, object]],
        Awaitable[dict[str, object]],
    ],
) -> Callable[..., Awaitable[dict[str, object]]]:
    """Adapt a test tool body to the runtime's call-identified contract."""

    @wraps(handler)
    async def wrapped(
        arguments: dict[str, object],
        *,
        call_id: str,
    ) -> dict[str, object]:
        assert call_id
        return await handler(arguments)

    return wrapped


def _tool_schema(name: str) -> dict[str, object]:
    return {
        "type": "function",
        "name": name,
        "description": f"Run {name}.",
        "parameters": {"type": "object", "properties": {}},
        "strict": False,
    }


def _tool_snapshot(
    handlers: dict[str, Callable[..., Awaitable[dict[str, object]]]],
    *,
    tool_defs: tuple[object, ...] | None = None,
    request: object | None = None,
    include_native_web_search: bool = False,
):
    """Compile runtime-handler fixtures through the production contract seam."""

    from vestry.orchestrator.tool_contract import (
        NativeToolAdapter,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.orchestrator.tool_pool import (
        ToolPoolRequest,
        ToolRegistry,
        compile_tool_execution_snapshot,
    )

    base_defs = (
        tuple(tool_defs)
        if tool_defs is not None
        else tuple(
            ToolDef(
                name=name,
                input_schema={"type": "object", "properties": {}},
                handler=handler,
                description_builder=f"Run {name}.",
                catalog=ToolCatalogSpec(open_input_schema_paths=("$",)),
                display=ToolDisplaySpec(capability_kind="read"),
            )
            for name, handler in handlers.items()
        )
    )
    raw_defs = (
        *base_defs,
        *(
            (
                ToolDef(
                    name="web_search",
                    input_schema={},
                    handler=NativeToolAdapter(name="web_search"),
                    description_builder="Search the web.",
                    display=ToolDisplaySpec(capability_kind="search"),
                ),
            )
            if include_native_web_search
            else ()
        ),
    )
    resolved_defs = tuple(
        replace(
            tool_def,
            handler=handlers.get(tool_def.name, tool_def.handler),
            catalog=replace(
                tool_def.catalog,
                open_input_schema_paths=tuple(
                    dict.fromkeys((*tool_def.catalog.open_input_schema_paths, "$"))
                ),
            ),
            display=(
                replace(tool_def.display, capability_kind="read")
                if tool_def.display.capability_kind is None
                else tool_def.display
            ),
        )
        if isinstance(tool_def, ToolDef)
        else tool_def
        for tool_def in raw_defs
    )
    return compile_tool_execution_snapshot(
        ToolRegistry(resolved_defs),
        request if isinstance(request, ToolPoolRequest) else None,
    )


@pytest.mark.asyncio
async def test_model_activity_title_follows_its_tool_call_only() -> None:
    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
    from vestry.orchestrator.tool_display import (
        build_tool_call_display,
        build_tool_result_display,
    )
    from vestry.orchestrator.tool_invocation import (
        ToolInvocationResolutionError,
        validate_tool_arguments,
    )
    from vestry.orchestrator.tool_scheduler import _operation_key
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs
    from vestry.orchestrator.tools.vql import make_vql_read_tools
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeToolEnd,
        RuntimeToolStart,
    )

    execute, write = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    query, describe = make_vql_read_tools(None, None)
    names = ("analysis_exec", "vql_query")
    for definition in (execute, query, describe):
        declaration = definition.render_tool()["parameters"]
        assert declaration["properties"]["activity_title"]["type"] == "string"
        assert "activity_title" in declaration["required"]
        assert "activity_title" not in definition.input_schema["properties"]
    assert "activity_title" not in write.render_tool()["parameters"]["properties"]

    arguments = ({"cmd": "true"}, {"program": {"queries": []}})
    assert (
        validate_tool_arguments(execute, {"cmd": "true", "activity_title": "检查结果"})
        == arguments[0]
    )
    with pytest.raises(ToolInvocationResolutionError):
        validate_tool_arguments(execute, {"cmd": "true", "undeclared": "input"})
    titles = ("核对月度收支", "读取历史交易")
    calls = [
        ResponseToolCall(
            call_id=name,
            tool_name=name,
            arguments=json.dumps({**args, "activity_title": title}),
        )
        for name, args, title in zip(names, arguments, titles, strict=True)
    ]
    client = _FakeResponsesClient(
        [
            [*calls, ResponseCompleted(response_id="tools", usage={})],
            [
                *assistant_message_events("Done"),
                ResponseCompleted(response_id="answer", usage={}),
            ],
        ]
    )
    received = []

    @_runtime_tool_handler
    async def handler(args):
        received.append(args)
        return {"status": "succeeded"}

    # The fake handlers capture exactly the material passed to the real scheduler.
    # Disable output projection here; the production VQL projector needs a ledger.
    definitions = tuple(
        replace(
            d, results=replace(d.results, model_projector=None, event_projector=None)
        )
        for d in (execute, query)
    )
    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot(
            dict.fromkeys(names, handler), tool_defs=definitions
        ),
    )
    buffered = await loop._buffer_tool_call(
        calls[1],
        metadata=None,
        index=1,
        provider_turn=0,
        advertised_names=loop._resolved_tools().function_names,
    )
    assert buffered.arguments == arguments[1]
    assert buffered.activity_title == titles[1]
    assert _operation_key(buffered) == _operation_key(replace(buffered, activity_title=titles[0]))
    for value in ({}, {"activity_title": " "}, {"activity_title": {"running": titles[1]}}):
        rejected = await loop._buffer_tool_call(
            replace(calls[1], arguments=json.dumps({**arguments[1], **value})),
            metadata=None,
            index=1,
            provider_turn=0,
            advertised_names=loop._resolved_tools().function_names,
        )
        outcome = await rejected.handler(rejected.arguments, call_id=rejected.call_id)
        assert outcome.response_action == "repair_call"
        assert outcome.execution_state == "not_started"
    assert received == []

    events = [
        event
        async for event in loop.run(
            model="test-model", input=[{"role": "user", "content": "核对"}]
        )
    ]
    assert len(client.create_calls) == 2
    assert sorted(received, key=str) == sorted(arguments, key=str)

    def terminal(end, status, output):
        return build_tool_result_display(
            end.tool_def,
            tool_name=end.tool_name,
            summary="outcome",
            activity_title=end.activity_title,
            output=output,
            status=status,
        )

    for name, title in zip(names, titles, strict=True):
        start = next(
            e for e in events if isinstance(e, RuntimeToolStart) and e.call_id == name
        )
        end = next(
            e for e in events if isinstance(e, RuntimeToolEnd) and e.call_id == name
        )
        assert "activity_title" not in start.arguments
        live = build_tool_call_display(
            start.tool_def,
            tool_name=name,
            arguments=start.arguments,
            activity_title=start.activity_title,
        )

        done = terminal(end, end.outcome.event_status, end.output)
        assert live["action_label"] == title
        assert "label_source" not in done
        assert done["label"] == "outcome"
        assert done["action_label"] == title
        assert "label_source" not in terminal(end, "error", {"status": "failed"})
        if name == "analysis_exec":
            assert "label_source" not in terminal(end, "success", {"status": "running"})


@pytest.mark.asyncio
async def test_financial_mission_commit_continues_same_turn_with_full_catalog() -> None:
    from vestry.orchestrator.tool_pool import ToolPoolRequest
    from vestry.orchestrator.tool_runtime_state import (
        FinancialMissionBinding,
        ToolRuntimeState,
    )
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    planning_complete = asyncio.Event()
    accepted_binding = FinancialMissionBinding(
        mission_id="00000000-0000-0000-0000-000000000001",
        ledger_id="00000000-0000-0000-0000-000000000002",
        ledger_revision=1,
    )

    @_runtime_tool_handler
    async def _query(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "action": "by_session",
            "mission": {
                "mission": {
                    "id": "00000000-0000-0000-0000-000000000009",
                    "ledger_id": "00000000-0000-0000-0000-000000000002",
                    "active_ledger_revision": 1,
                }
            },
        }

    @_runtime_tool_handler
    async def _manage(_arguments: dict[str, object]) -> dict[str, object]:
        runtime_state.bind_financial_mission(accepted_binding)
        planning_complete.set()
        return {
            "action": "create",
            "mission": {
                "mission": {
                    "id": "00000000-0000-0000-0000-000000000001",
                    "ledger_id": "00000000-0000-0000-0000-000000000002",
                    "active_ledger_revision": 1,
                }
            },
        }

    @_runtime_tool_handler
    async def _analysis(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Read financial data before Mission creation."}

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-mission-query",
                    tool_name="financial_mission_query",
                    arguments="{}",
                ),
                ResponseToolCall(
                    call_id="call-read-before-plan",
                    tool_name="read_financial_data",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-query", usage={}),
            ],
            [
                ResponseToolCall(
                    call_id="call-mission-create",
                    tool_name="financial_mission_manage",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-create", usage={}),
            ],
            [
                *assistant_message_events("Evidence-backed financial answer."),
                ResponseCompleted(response_id="resp-final", usage={}),
            ],
        ]
    )
    runtime_state = ToolRuntimeState()
    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot(
            {
                "financial_mission_query": _query,
                "financial_mission_manage": _manage,
                "read_financial_data": _analysis,
            },
            request=ToolPoolRequest(
                route="vestry_loop",
                mode="financial_mission",
            ),
        ),
        tool_runtime_state=runtime_state,
    )

    initial_snapshot_id = loop._execution_snapshot.snapshot_id
    events = [
        event
        async for event in loop.run(
            model="deepseek-v4-flash-vision-exp",
            input=[{"role": "user", "content": "Analyse my cash position."}],
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "high",
                }
            },
            planning_gate_binding=(
                lambda: accepted_binding if planning_complete.is_set() else None
            ),
            block_final_until_planning_complete=True,
        )
    ]

    assert len(client.create_calls) == 3
    assert [call["model"] for call in client.create_calls] == [
        "deepseek-v4-flash-vision-exp",
        "deepseek-v4-flash-vision-exp",
        "deepseek-v4-flash-vision-exp",
    ]
    assert [call["extra_body"]["provider_options"] for call in client.create_calls] == [
        {"thinking": True, "reasoning_effort": "high"},
        {"thinking": True, "reasoning_effort": "high"},
        {"thinking": True, "reasoning_effort": "high"},
    ]
    assert [
        tool["name"]
        for tool in client.create_calls[0]["tools"]  # type: ignore[index]
    ] == ["financial_mission_query", "financial_mission_manage", "read_financial_data"]
    assert client.create_calls[0]["parallel_tool_calls"] is True
    assert client.create_calls[1]["previous_response_id"] == "resp-query"
    assert [
        tool["name"]
        for tool in client.create_calls[1]["tools"]  # type: ignore[index]
    ] == ["financial_mission_query", "financial_mission_manage", "read_financial_data"]
    assert client.create_calls[1]["parallel_tool_calls"] is True
    assert client.create_calls[2]["previous_response_id"] == "resp-create"
    assert {
        tool["name"]
        for tool in client.create_calls[2]["tools"]  # type: ignore[index]
    } == {
        "financial_mission_query",
        "financial_mission_manage",
        "read_financial_data",
    }
    assert client.create_calls[2]["parallel_tool_calls"] is True
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Evidence-backed financial answer."
    ]
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1
    assert isinstance(events[-1], RuntimeCompleted)
    assert events[-1].response_id == "resp-final"
    assert runtime_state.financial_mission_binding is not None
    assert runtime_state.financial_mission_binding.mission_id == (
        "00000000-0000-0000-0000-000000000001"
    )

    assert loop._execution_snapshot.snapshot_id == initial_snapshot_id


@pytest.mark.parametrize(
    ("provider", "model"),
    (
        ("deepseek", "deepseek-v4-pro"),
        ("test", "test-model"),
    ),
)
@pytest.mark.asyncio
async def test_explicit_final_with_registered_tools_uses_one_canonical_item(
    provider: str,
    model: str,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    @_runtime_tool_handler
    async def _unused(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("the final-only response must not execute a tool")

    registry = _tool_snapshot({"read_data": _unused})
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg-final",
                    phase="final_answer",
                    output_index=2,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-final",
                    phase="final_answer",
                    text="Canonical answer.",
                    output_index=2,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-final",
                    phase="final_answer",
                    text="Canonical answer.",
                    output_index=2,
                ),
                ResponseCompleted(response_id="resp-final", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
        ).run(
            model=model,
            input=[{"role": "user", "content": "Answer directly."}],
            metadata={"provider": provider, "run_id": f"run-{provider}-final"},
        )
    ]

    assert len(client.create_calls) == 1
    assert list(client.create_calls[0]["tools"]) == registry.provider_tools()
    previews = [
        event
        for event in events
        if isinstance(
            event,
            (RuntimeAssistantMessageStart, RuntimeAssistantMessageDelta),
        )
    ]
    assert [(event.item_id, event.phase) for event in previews] == [
        ("msg-final", "final_answer"),
        ("msg-final", "final_answer"),
    ]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Canonical answer."
    ]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.final_response_identity == {
        "response_id": "resp-final",
        "item_id": "msg-final",
        "output_index": 2,
        "provider_turn": 0,
        "phase": "final_answer",
    }


@pytest.mark.asyncio
async def test_phase_less_tool_turn_becomes_commentary_before_next_final() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg-commentary",
                    phase=None,
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-commentary",
                    phase=None,
                    text="Checking the ledger.",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-commentary",
                    phase=None,
                    text="Checking the ledger.",
                    output_index=0,
                ),
                ResponseToolCall(
                    call_id="call-read",
                    tool_name="read_data",
                    arguments="{}",
                    item_id="tool-read",
                    output_index=1,
                ),
                ResponseCompleted(response_id="resp-tool", usage={}),
            ],
            [
                ResponseAssistantMessageStart(
                    item_id="msg-final",
                    phase="final_answer",
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-final",
                    phase="final_answer",
                    text="Final answer.",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-final",
                    phase="final_answer",
                    text="Final answer.",
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp-final", usage={}),
            ],
        ]
    )
    handler_calls = 0

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "ready"}

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _read}),
        ).run(
            model="test-model",
            text={"format": {"type": "json_object"}},
            input=[{"role": "user", "content": "Analyze this."}],
        )
    ]

    commentary = [
        event
        for event in events
        if isinstance(event, RuntimeAssistantMessage) and event.phase == "commentary"
    ]
    assert [(event.item_id, event.text) for event in commentary] == [
        ("msg-commentary", "Checking the ledger.")
    ]
    commentary_index = events.index(commentary[0])
    final_start_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, RuntimeAssistantMessageStart)
        and event.item_id == "msg-final"
    )
    assert commentary_index < final_start_index
    starts = [
        event for event in events if isinstance(event, RuntimeAssistantMessageStart)
    ]
    deltas = [
        event for event in events if isinstance(event, RuntimeAssistantMessageDelta)
    ]
    assert [(event.item_id, event.phase) for event in starts] == [
        ("msg-commentary", None),
        ("msg-final", "final_answer"),
    ]
    assert [(event.item_id, event.phase) for event in deltas] == [
        ("msg-commentary", None),
        ("msg-final", "final_answer"),
    ]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Final answer."
    ]
    assert all(
        call["text"] == {"format": {"type": "json_object"}}
        for call in client.create_calls
    )
    assert handler_calls == 1
    assert len(client.create_calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "chunks", [("Terminal answer.",), ("Term", "inal ", "answer.")]
)
async def test_phase_less_tool_enabled_turn_without_calls_is_terminal_final(
    chunks: tuple[str, ...],
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    @_runtime_tool_handler
    async def _unused(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("the terminal response must not execute a tool")

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg-terminal",
                    phase=None,
                    output_index=0,
                ),
                *(
                    ResponseAssistantMessageDelta(
                        item_id="msg-terminal",
                        phase=None,
                        text=chunk,
                        output_index=0,
                    )
                    for chunk in chunks
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-terminal",
                    phase=None,
                    text="Terminal answer.",
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp-terminal", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _unused}),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Answer from current evidence."}],
        )
    ]

    assert len(client.create_calls) == 1
    start = next(
        event for event in events if isinstance(event, RuntimeAssistantMessageStart)
    )
    deltas = [
        event for event in events if isinstance(event, RuntimeAssistantMessageDelta)
    ]
    assert deltas
    assert (start.item_id, start.phase) == ("msg-terminal", None)
    assert all(
        (delta.item_id, delta.phase) == ("msg-terminal", None) for delta in deltas
    )
    assert "".join(delta.text for delta in deltas) == "Terminal answer."
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Terminal answer."
    ]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.final_response_identity == {
        "response_id": "resp-terminal",
        "item_id": "msg-terminal",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


@pytest.mark.asyncio
async def test_empty_recovery_streams_provisional_text_before_provider_commits() -> (
    None
):
    from vestry.orchestrator.tool_contract import (
        NativeToolAdapter,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.orchestrator.tool_pool import ToolPoolRequest
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    @_runtime_tool_handler
    async def _unused(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("the provider emitted no committed tool call")

    tool_snapshot = _tool_snapshot(
        {"read_data": _unused},
        tool_defs=(
            ToolDef(
                name="read_data",
                input_schema={"type": "object", "properties": {}},
                handler=_unused,
                description_builder="Run read_data.",
                display=ToolDisplaySpec(capability_kind="read"),
            ),
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
                display=ToolDisplaySpec(capability_kind="search"),
            ),
        ),
        request=ToolPoolRequest(provider="deepseek"),
    )

    continuation = {
        "schema_version": 3,
        "provider": "deepseek",
        "input": [{"role": "assistant", "content": "Uncommitted draft."}],
        "instructions": None,
    }

    class StreamingCloseoutClient:
        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []
            self.allow_terminal = asyncio.Event()
            self.draft_emitted = asyncio.Event()
            self.closeout_terminal_emitted = False

        async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
            self.create_calls.append(kwargs)
            provider_turn = len(self.create_calls)

            async def _stream() -> AsyncGenerator[object, None]:
                if provider_turn == 1:
                    yield ResponseCompleted(
                        response_id="resp-draft",
                        usage={},
                        continuation_state=continuation,
                    )
                    return
                yield ResponseAssistantMessageStart(
                    item_id="msg-closeout",
                    phase=None,
                    output_index=0,
                )
                yield ResponseAssistantMessageDelta(
                    item_id="msg-closeout",
                    phase=None,
                    text="Canonical final.",
                    output_index=0,
                )
                self.draft_emitted.set()
                await self.allow_terminal.wait()
                self.closeout_terminal_emitted = True
                yield ResponseAssistantMessageDone(
                    item_id="msg-closeout",
                    phase=None,
                    text="Canonical final.",
                    output_index=0,
                )
                yield ResponseCompleted(response_id="resp-closeout", usage={})

            return _stream()

    client = StreamingCloseoutClient()
    stream = ModelToolLoop(
        client=client,
        tool_registry=tool_snapshot,
    ).run(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "Answer from the evidence."}],
        metadata={"provider": "deepseek"},
    )
    events = []
    preview_received = asyncio.Event()

    async def collect():
        async for event in stream:
            events.append(event)
            if isinstance(event, RuntimeAssistantMessageDelta):
                preview_received.set()

    collecting = asyncio.create_task(collect())
    await asyncio.wait_for(client.draft_emitted.wait(), timeout=1)
    assert client.closeout_terminal_emitted is False
    await asyncio.wait_for(preview_received.wait(), timeout=1)
    assert not any(isinstance(event, RuntimeCompleted) for event in events)
    client.allow_terminal.set()
    await asyncio.wait_for(collecting, timeout=1)

    assert len(client.create_calls) == 2
    assert list(client.create_calls[0]["tools"]) == [_tool_schema("read_data")]
    closeout = client.create_calls[1]
    assert list(closeout["tools"]) == [_tool_schema("read_data")]
    assert closeout["tool_choice"] is None
    assert closeout["parallel_tool_calls"] is True
    assert closeout["max_tool_calls"] is None
    assert closeout["previous_response_id"] == "resp-draft"
    assert closeout["continuation_state"] == continuation
    assert [
        (event.item_id, event.phase)
        for event in events
        if isinstance(event, RuntimeAssistantMessageStart)
    ] == [("msg-closeout", None)]
    assert [
        event.text
        for event in events
        if isinstance(event, RuntimeAssistantMessageDelta)
    ] == ["Canonical final."]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Canonical final."
    ]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.final_response_identity == {
        "response_id": "resp-closeout",
        "item_id": "msg-closeout",
        "output_index": 0,
        "provider_turn": 1,
        "phase": "final_answer",
    }


@pytest.mark.asyncio
async def test_deepseek_filtered_native_only_snapshot_does_not_trigger_closeout() -> (
    None
):
    from vestry.orchestrator.tool_contract import (
        NativeToolAdapter,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.orchestrator.tool_pool import ToolPoolRequest
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    snapshot = _tool_snapshot(
        {},
        tool_defs=(
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
                display=ToolDisplaySpec(capability_kind="search"),
            ),
        ),
        request=ToolPoolRequest(provider="deepseek"),
    )
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("Direct final."),
                ResponseCompleted(response_id="resp-direct", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=snapshot,
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Answer."}],
            metadata={"provider": "deepseek"},
        )
    ]

    assert snapshot.provider_tools() == []
    assert snapshot.wire_tools == ()
    assert len(client.create_calls) == 1
    assert client.create_calls[0]["tools"] is None
    assert client.create_calls[0]["tool_choice"] == "none"
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Direct final."
    ]
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


@pytest.mark.asyncio
async def test_empty_response_recovery_resumes_with_tools_available() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    handler_calls = 0

    @_runtime_tool_handler
    async def _unused(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "Recovered tool execution"}

    continuation = {
        "schema_version": 3,
        "provider": "deepseek",
        "input": [{"role": "assistant", "content": "Uncommitted draft."}],
        "instructions": None,
    }
    first_client = _FakeResponsesClient(
        streams=[
            [
                ResponseCompleted(
                    response_id="resp-before-crash",
                    usage={},
                    continuation_state=continuation,
                ),
            ]
        ]
    )
    checkpoints = []

    async def _crash_after_checkpoint(state: object) -> None:
        checkpoints.append(state)
        raise RuntimeError("simulated process crash")

    with pytest.raises(RuntimeError, match="simulated process crash"):
        _ = [
            event
            async for event in ModelToolLoop(
                client=first_client,
                tool_registry=_tool_snapshot({"read_data": _unused}),
            ).run(
                model="deepseek-v4-pro",
                input=[{"role": "user", "content": "Answer."}],
                metadata={"provider": "deepseek"},
                frontier_checkpoint_sink=_crash_after_checkpoint,
            )
        ]

    assert len(checkpoints) == 1
    checkpoint = checkpoints[0]
    assert checkpoint.loop_state.empty_response_count == 1
    assert "force_final_synthesis" not in checkpoint.loop_state.to_payload()

    resumed_client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="resumed-read", tool_name="read_data", arguments="{}"
                ),
                ResponseCompleted(response_id="resp-resumed-read", usage={}),
            ],
            [
                *assistant_message_events("Recovered final."),
                ResponseCompleted(response_id="resp-after-resume", usage={}),
            ],
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=resumed_client,
            tool_registry=_tool_snapshot({"read_data": _unused}),
        ).run(
            model="deepseek-v4-pro",
            input=checkpoint.next_input,
            previous_response_id=checkpoint.previous_response_id,
            continuation_state=checkpoint.continuation_state,
            resume_state=checkpoint.loop_state.to_payload(),
            metadata={"provider": "deepseek"},
        )
    ]

    assert len(resumed_client.create_calls) == 2
    assert handler_calls == 1
    resumed_request = resumed_client.create_calls[0]
    assert list(resumed_request["tools"]) == [_tool_schema("read_data")]
    assert resumed_request["tool_choice"] is None
    assert resumed_request["parallel_tool_calls"] is True
    assert resumed_request["max_tool_calls"] is None
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.response_id == "resp-after-resume"


@pytest.mark.asyncio
async def test_explicit_final_missing_done_uses_accumulated_terminal_text() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg-final-without-done",
                    phase="final_answer",
                    output_index=4,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-final-without-done",
                    phase="final_answer",
                    text="Answer recovered from deltas.",
                    output_index=4,
                ),
                ResponseCompleted(response_id="resp-without-done", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test-model",
            input=[{"role": "user", "content": "Answer."}],
        )
    ]

    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Answer recovered from deltas."
    ]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.final_response_identity == {
        "response_id": "resp-without-done",
        "item_id": "msg-final-without-done",
        "output_index": 4,
        "provider_turn": 0,
        "phase": "final_answer",
    }


@pytest.mark.asyncio
async def test_assistant_item_phase_cannot_change_within_one_lifecycle() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg-conflict",
                    phase="commentary",
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-conflict",
                    phase="final_answer",
                    text="Invalid phase change.",
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp-conflict", usage={}),
            ]
        ]
    )

    with pytest.raises(RuntimeError, match="changed assistant-message phase"):
        _ = [
            event
            async for event in ModelToolLoop(client=client).run(
                model="test-model",
                input=[{"role": "user", "content": "Answer."}],
            )
        ]


@pytest.mark.asyncio
async def test_native_web_search_lifecycle_preserves_order_and_rollout_item() -> None:
    from vestry.runtime.json_types import thaw_json_value
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeWebSearchActivity,
    )
    from vestry.runtime.transcript_items import ModelWebSearchCallItem

    action = ResponseWebSearchAction(
        kind="search",
        queries=("market outlook", "rate decision"),
    )
    sources = (
        ResponseWebSearchSource(
            url="https://example.com/market",
            title="Market outlook",
        ),
    )
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseWebSearchActivity(
                    item_id="search-1",
                    status="started",
                    output_index=0,
                    action=action,
                ),
                ResponseWebSearchActivity(
                    item_id="search-1",
                    status="completed",
                    output_index=0,
                    action=action,
                    sources=sources,
                ),
                ResponseAssistantMessageStart(
                    item_id="msg-final",
                    phase="final_answer",
                    output_index=1,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-final",
                    phase="final_answer",
                    text="Search-backed answer.",
                    output_index=1,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-final",
                    phase="final_answer",
                    text="Search-backed answer.",
                    output_index=1,
                ),
                ResponseCompleted(response_id="resp-search", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({}, include_native_web_search=True),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Search and answer."}],
            metadata={"run_id": "run-search"},
        )
    ]

    activities = [
        event for event in events if isinstance(event, RuntimeWebSearchActivity)
    ]
    assert [
        (event.provider_item_id, event.status, event.output_index)
        for event in activities
    ] == [
        ("search-1", "started", 0),
        ("search-1", "completed", 0),
    ]
    assert activities[0].action == action
    assert activities[1].sources == sources
    assert events.index(activities[0]) < events.index(activities[1])

    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    search_items = [
        item
        for item in completed.response_items
        if isinstance(item, ModelWebSearchCallItem)
    ]
    assert len(search_items) == 1
    search_item = search_items[0]
    assert (
        search_item.item_id,
        search_item.status,
        search_item.response_id,
        search_item.output_index,
        search_item.provider_turn,
    ) == ("search-1", "completed", "resp-search", 0, 0)
    assert thaw_json_value(search_item.action) == {
        "type": "search",
        "queries": ["market outlook", "rate decision"],
        "sources": [
            {
                "url": "https://example.com/market",
                "title": "Market outlook",
            }
        ],
    }


@pytest.mark.asyncio
async def test_incomplete_terminal_retracts_preview_without_identical_retry() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeWebSearchActivity,
    )

    continuation = {
        "schema_version": 3,
        "provider": "deepseek",
        "input": [{"role": "assistant", "content": "Partial answer."}],
        "instructions": None,
    }
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseWebSearchActivity(
                    item_id="search-incomplete",
                    status="started",
                    output_index=0,
                    action=ResponseWebSearchAction(
                        kind="search",
                        query="latest evidence",
                    ),
                ),
                ResponseAssistantMessageStart(
                    item_id="msg-partial",
                    phase="final_answer",
                    output_index=1,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-partial",
                    phase="final_answer",
                    text="Partial answer.",
                    output_index=1,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-partial",
                    phase="final_answer",
                    text="Partial answer.",
                    output_index=1,
                ),
                ResponseCompleted(
                    response_id="resp-incomplete",
                    usage={},
                    continuation_state=continuation,
                    finish_reason="length",
                    terminal_status="incomplete",
                ),
            ],
            [
                ResponseAssistantMessageStart(
                    item_id="msg-clean",
                    phase=None,
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-clean",
                    phase=None,
                    text="Complete answer.",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-clean",
                    phase=None,
                    text="Complete answer.",
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp-clean", usage={}),
            ],
        ]
    )

    events = []
    with pytest.raises(RuntimeError, match="Provider generation incomplete"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({}, include_native_web_search=True),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Search and answer."}],
            metadata={"provider": "deepseek"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "high",
                }
            },
        ):
            events.append(event)

    retracted = [
        event
        for event in events
        if isinstance(event, RuntimeAssistantMessage) and event.status == "retracted"
    ]
    assert [(event.item_id, event.text) for event in retracted] == [
        ("msg-partial", "Partial answer.")
    ]
    searches = [
        event for event in events if isinstance(event, RuntimeWebSearchActivity)
    ]
    assert [(event.status, event.error) for event in searches] == [
        ("started", None),
        ("failed", "Provider generation incomplete: length"),
    ]
    assert not any(isinstance(event, RuntimeCompleted) for event in events)
    assert not any(isinstance(event, RuntimeTextDelta) for event in events)
    assert len(client.create_calls) == 1


@pytest.mark.asyncio
async def test_native_web_search_makes_pre_search_phase_less_text_commentary() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg-before-search",
                    phase=None,
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-before-search",
                    phase=None,
                    text="I will check the latest sources.",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-before-search",
                    phase=None,
                    text="I will check the latest sources.",
                    output_index=0,
                ),
                ResponseWebSearchActivity(
                    item_id="search-turn-shape",
                    status="started",
                    output_index=1,
                    action=ResponseWebSearchAction(
                        kind="search",
                        query="latest sources",
                    ),
                ),
                ResponseWebSearchActivity(
                    item_id="search-turn-shape",
                    status="completed",
                    output_index=1,
                    action=ResponseWebSearchAction(
                        kind="search",
                        query="latest sources",
                    ),
                ),
                ResponseAssistantMessageStart(
                    item_id="msg-after-search",
                    phase=None,
                    output_index=2,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-after-search",
                    phase=None,
                    text="Search-backed final answer.",
                    output_index=2,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-after-search",
                    phase=None,
                    text="Search-backed final answer.",
                    output_index=2,
                ),
                ResponseCompleted(response_id="resp-search-turn-shape", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({}, include_native_web_search=True),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Research this."}],
        )
    ]

    starts = [
        event for event in events if isinstance(event, RuntimeAssistantMessageStart)
    ]
    deltas = [
        event for event in events if isinstance(event, RuntimeAssistantMessageDelta)
    ]
    commentary = [
        event
        for event in events
        if isinstance(event, RuntimeAssistantMessage) and event.phase == "commentary"
    ]
    assert [(event.item_id, event.phase) for event in starts] == [
        ("msg-before-search", None),
        ("msg-after-search", None),
    ]
    assert [(event.item_id, event.phase) for event in deltas] == [
        ("msg-before-search", None),
        ("msg-after-search", None),
    ]
    assert [(event.item_id, event.text) for event in commentary] == [
        ("msg-before-search", "I will check the latest sources.")
    ]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Search-backed final answer."
    ]


@pytest.mark.asyncio
async def test_native_web_search_is_terminal_before_scheduler_error_escapes() -> None:
    from vestry.orchestrator.tool_outcome import ToolRuntimeFatalError
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeWebSearchActivity,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseWebSearchActivity(
                    item_id="search-before-tool-error",
                    status="started",
                    output_index=0,
                    action=ResponseWebSearchAction(
                        kind="search",
                        query="latest evidence",
                    ),
                ),
                ResponseToolCall(
                    call_id="call-fatal",
                    tool_name="fatal_tool",
                    arguments="{}",
                    item_id="tool-fatal",
                    output_index=1,
                ),
                ResponseCompleted(response_id="resp-tool-error", usage={}),
            ]
        ]
    )

    @_runtime_tool_handler
    async def _fatal(_arguments: dict[str, object]) -> dict[str, object]:
        raise ToolRuntimeFatalError("scheduler exploded")

    events = []
    with pytest.raises(ToolRuntimeFatalError, match="scheduler exploded"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot(
                {"fatal_tool": _fatal},
                include_native_web_search=True,
            ),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Search, then inspect data."}],
        ):
            events.append(event)

    activities = [
        event for event in events if isinstance(event, RuntimeWebSearchActivity)
    ]
    assert [
        (event.provider_item_id, event.status, event.error) for event in activities
    ] == [
        ("search-before-tool-error", "started", None),
        (
            "search-before-tool-error",
            "failed",
            "Search lifecycle ended without a terminal status",
        ),
    ]


@pytest.mark.asyncio
async def test_nonretryable_tool_failure_preserves_other_tools_for_recovery() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-primary-failed",
                    tool_name="primary_read",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-primary-failed",
                    usage={},
                ),
            ],
            [
                ResponseToolCall(
                    call_id="call-fallback",
                    tool_name="fallback_read",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-fallback",
                    usage={},
                ),
            ],
            [
                *assistant_message_events(
                    "主读取服务暂不可用, 我用备用读取完成了请求。"
                ),
                ResponseCompleted(
                    response_id="resp-fallback-answer",
                    usage={},
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _primary_read(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "error": True,
            "error_type": "tool_output_contract_validation",
            "retryable": False,
            "summary": (
                "Primary read output is unavailable. Do not retry with different "
                "arguments."
            ),
        }

    fallback_calls = 0

    @_runtime_tool_handler
    async def _fallback_read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal fallback_calls
        fallback_calls += 1
        return {"value": 4}

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot(
                {
                    "primary_read": _primary_read,
                    "fallback_read": _fallback_read,
                }
            ),
        ).run(
            model="qwen-test",
            input=[{"role": "user", "content": "给我一个安全预算"}],
            metadata={"run_id": "run-sim-closeout", "provider": "qwen"},
        )
    ]

    assert len(client.create_calls) == 3
    assert list(client.create_calls[1]["tools"]) == [
        _tool_schema("primary_read"),
        _tool_schema("fallback_read"),
    ]
    next_input = client.create_calls[1]["input"]
    assert [item["type"] for item in next_input] == ["function_call_output"]
    assert json.loads(next_input[0]["output"])["retryable"] is False
    assert fallback_calls == 1
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "主读取服务暂不可用, 我用备用读取完成了请求。"
    ]


@pytest.mark.asyncio
async def test_evidence_run_publishes_nonblank_draft_without_terminal_retry() -> None:
    from decimal import Decimal

    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    run = AttributionRun.open(
        run_id="run-terminal-boundary",
        session_id="session-terminal-boundary",
    )
    free_draft = "净资产为 HKD 89,062.01。"
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-balance",
                    tool_name="balance_read",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-balance",
                    usage={},
                ),
            ],
            [
                *assistant_message_events(free_draft),
                ResponseCompleted(
                    response_id="resp-free-draft",
                    usage={},
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _balance_read(_arguments: dict[str, object]) -> dict[str, object]:
        run.ingest_tool_result(
            call_id="call-balance",
            tool_name="balance_read",
            drafts=(
                EvidenceDraft(
                    source="quant",
                    kind="fact",
                    label="Net worth",
                    display_value="HKD 89,062.01",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal("89062.01"),
                        dimension="currency",
                        canonical_unit="HKD",
                        currency="HKD",
                        temporal_scope="2026-07-29",
                        entity_scope="ledger",
                        measure="net_worth",
                        aggregation="snapshot",
                    ),
                    source_revision="balance-v1",
                    locator="net_worth.amount",
                ),
            ),
        )
        return {"summary": "Balance loaded"}

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"balance_read": _balance_read}),
            attribution_snapshot_provider=run.freeze,
        ).run(
            model="qwen-test",
            input=[{"role": "user", "content": "净资产是多少?"}],
            metadata={"run_id": "run-terminal-boundary", "provider": "qwen"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "high",
                }
            },
            max_output_tokens=81_920,
        )
    ]

    assert len(client.create_calls) == 2
    assert client.create_calls[0]["max_output_tokens"] == 81_920
    assert client.create_calls[1]["max_output_tokens"] == 81_920
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        free_draft
    ]
    assert isinstance(events[-1], RuntimeCompleted)


@pytest.mark.asyncio
async def test_reasoning_window_protocol_is_ordered_and_complete() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeReasoningDelta,
        RuntimeReasoningWindowCompleted,
        RuntimeReasoningWindowStarted,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseReasoningDelta(text="first"),
                ResponseReasoningDelta(text=" second"),
                ResponseReasoningUpdate(reasoning_tokens=5),
                *assistant_message_events("answer"),
                ResponseCompleted(
                    response_id="resp_reasoning",
                    usage={"reasoning_tokens": 5},
                    finish_reason="stop",
                ),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "Think"}],
            metadata={"run_id": "run-reasoning", "provider": "glm"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "max",
                }
            },
        )
    ]
    reasoning = [
        event
        for event in events
        if isinstance(
            event,
            RuntimeReasoningWindowStarted
            | RuntimeReasoningDelta
            | RuntimeReasoningWindowCompleted,
        )
    ]

    assert isinstance(reasoning[0], RuntimeReasoningWindowStarted)
    assert reasoning[0].requested_effort == "max"
    assert reasoning[0].effective_effort == "max"
    assert [event.chunk_seq for event in reasoning[1:3]] == [0, 1]
    assert isinstance(reasoning[-1], RuntimeReasoningWindowCompleted)
    assert reasoning[-1].provider_response_id == "resp_reasoning"
    assert reasoning[-1].finish_reason == "stop"
    assert reasoning[-1].status == "completed"
    assert reasoning[-1].reasoning_tokens == 5


@pytest.mark.asyncio
async def test_reasoning_only_incomplete_turn_does_not_repeat_exhausted_budget() -> (
    None
):
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeReasoningWindowCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseReasoningDelta(text="Working through the evidence."),
                ResponseReasoningUpdate(reasoning_tokens=7),
                ResponseCompleted(
                    response_id="resp-reasoning-incomplete",
                    usage={"reasoning_tokens": 7},
                    finish_reason="provider_limit",
                    terminal_status="incomplete",
                ),
            ],
            [
                *assistant_message_events("Complete answer."),
                ResponseCompleted(response_id="resp-reasoning-clean", usage={}),
            ],
        ]
    )

    events = []
    with pytest.raises(RuntimeError, match="Provider generation incomplete"):
        async for event in ModelToolLoop(client=client).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Analyze completely."}],
            metadata={"provider": "deepseek"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "high",
                }
            },
        ):
            events.append(event)

    reasoning_completed = [
        event for event in events if isinstance(event, RuntimeReasoningWindowCompleted)
    ]
    assert len(reasoning_completed) == 1
    assert (
        reasoning_completed[0].status,
        reasoning_completed[0].finish_reason,
    ) == ("truncated", "provider_limit")
    assert not any(isinstance(event, RuntimeTextDelta) for event in events)
    assert len(client.create_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "requested_effort", "effective_effort"),
    (
        ("deepseek", "low", "low"),
        ("deepseek", "high", "high"),
        ("deepseek", "max", "max"),
        ("glm", "low", "high"),
    ),
)
async def test_reasoning_window_uses_only_provider_owned_effort_aliases(
    provider: str,
    requested_effort: str,
    effective_effort: str,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeReasoningWindowStarted,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("answer"),
                ResponseCompleted(response_id="resp-reasoning-effort", usage={}),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model=f"{provider}-model",
            input=[{"role": "user", "content": "Think"}],
            metadata={"provider": provider},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": requested_effort,
                }
            },
        )
    ]

    started = next(
        event for event in events if isinstance(event, RuntimeReasoningWindowStarted)
    )
    assert started.requested_effort == requested_effort
    assert started.effective_effort == effective_effort


@pytest.mark.asyncio
async def test_missing_answer_recovery_is_bounded_when_provider_stays_empty() -> None:
    from vestry.runtime.loop.model_loop import LoopProgressPolicy, ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [ResponseCompleted(response_id="resp_empty", usage={})],
            [ResponseCompleted(response_id="resp_still_empty", usage={})],
        ]
    )

    with pytest.raises(
        RuntimeError, match="Provider repeatedly returned no complete action or answer"
    ):
        _ = [
            event
            async for event in ModelToolLoop(
                client=client,
                progress_policy=LoopProgressPolicy(max_empty_responses=2),
            ).run(
                model="test-model",
                input=[{"role": "user", "content": "Compare the periods."}],
                metadata={"run_id": "run-empty-closeout"},
            )
        ]

    assert len(client.create_calls) == 2
    assert client.create_calls[1]["tools"] is None
    assert client.create_calls[1]["tool_choice"] == "none"
    assert client.create_calls[1]["previous_response_id"] == "resp_empty"
    assert "Continue" in str(client.create_calls[1]["input"])


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal_status", ["incomplete", "completed"])
async def test_incomplete_tool_turn_discards_provisional_read_before_commit(
    terminal_status,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeToolEnd,
        RuntimeToolStart,
        RuntimeWorkUpdate,
    )

    class DelayedIncompleteToolClient:
        def __init__(self) -> None:
            self.create_calls: list[dict[str, object]] = []

        async def create(self, **kwargs: object) -> AsyncGenerator[object, None]:
            self.create_calls.append(kwargs)

            async def stream() -> AsyncGenerator[object, None]:
                yield ResponseToolCall(
                    call_id="call-uncommitted",
                    tool_name="read_data",
                    arguments="{}",
                )
                # Physical reads can overlap the rest of generation; they do
                # not become committed output until a successful terminal.
                await asyncio.sleep(0.02)
                yield ResponseCompleted(
                    response_id="resp-incomplete-tool",
                    usage={},
                    finish_reason="length",
                    terminal_status=terminal_status,
                )

            return stream()

    handler_calls = 0

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "provisional observation"}

    client = DelayedIncompleteToolClient()
    events = []
    with pytest.raises(RuntimeError, match="Provider generation incomplete: length"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _read}),
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2, base_delay_seconds=0, max_delay_seconds=0
            ),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Read and answer."}],
            metadata={"provider": "deepseek"},
        ):
            events.append(event)

    assert handler_calls == 1
    assert len(client.create_calls) == 1
    assert not any(
        isinstance(event, RuntimeToolStart | RuntimeToolEnd | RuntimeWorkUpdate)
        for event in events
    )


@pytest.mark.asyncio
async def test_provider_protocol_failure_never_commits_buffered_external_write() -> (
    None
):
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolRuntimeSpec,
    )
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeToolEnd,
        RuntimeToolStart,
        RuntimeWorkUpdate,
    )

    class ProtocolFailureClient:
        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            async def stream() -> AsyncGenerator[object, None]:
                yield ResponseToolCall(
                    call_id="call-uncommitted-write",
                    tool_name="external_write",
                    arguments="{}",
                )
                await asyncio.sleep(0.02)
                raise RuntimeError(
                    "provider terminal protocol error: undeclared tool call"
                )

            return stream()

    handler_calls = 0

    @_runtime_tool_handler
    async def _external_write(
        _arguments: dict[str, object],
    ) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "must not run"}

    tool_def = ToolDef(
        name="external_write",
        input_schema={"type": "object", "properties": {}},
        handler=_external_write,
        description_builder="Perform an external write.",
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("external", "*", "write"),),
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        display=ToolDisplaySpec(capability_kind="action"),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
    )
    events = []
    with pytest.raises(RuntimeError, match="undeclared tool call"):
        async for event in ModelToolLoop(
            client=ProtocolFailureClient(),
            tool_registry=_tool_snapshot(
                {"external_write": _external_write},
                tool_defs=(tool_def,),
            ),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Write and answer."}],
            metadata={"provider": "deepseek"},
        ):
            events.append(event)

    assert handler_calls == 0
    assert not any(
        isinstance(event, RuntimeToolStart | RuntimeToolEnd | RuntimeWorkUpdate)
        for event in events
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal_status", ["incomplete", "completed"])
async def test_incomplete_final_synthesis_is_bounded_and_fails_closed(
    terminal_status,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseCompleted(
                    response_id="resp-incomplete-first",
                    usage={},
                    finish_reason="length",
                    terminal_status=terminal_status,
                )
            ],
            [
                *assistant_message_events("Still truncated."),
                ResponseCompleted(
                    response_id="resp-incomplete-closeout",
                    usage={},
                    finish_reason="length",
                    terminal_status=terminal_status,
                ),
            ],
        ]
    )

    events = []
    with pytest.raises(RuntimeError, match="Provider generation incomplete: length"):
        async for event in ModelToolLoop(
            client=client,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2,
                base_delay_seconds=0,
                max_delay_seconds=0,
            ),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Give a complete answer."}],
            metadata={"provider": "deepseek"},
        ):
            events.append(event)

    assert len(client.create_calls) == 1
    assert not any(isinstance(event, RuntimeTextDelta) for event in events)
    assert not any(isinstance(event, RuntimeCompleted) for event in events)


@pytest.mark.asyncio
async def test_caller_tool_restriction_survives_empty_response() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
    )

    client = _FakeResponsesClient(
        streams=[
            [ResponseCompleted(response_id="resp-empty", usage={})],
            [
                *assistant_message_events("Invalid partial final."),
                ResponseToolCall(
                    call_id="call-forbidden",
                    tool_name="read_data",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-forbidden", usage={}),
            ],
        ]
    )
    handler_calls = 0

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "must not run"}

    events = []
    with pytest.raises(RuntimeError, match="tool execution is disabled"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _read}),
        ).run(
            model="test-model",
            tool_choice="none",
            input=[{"role": "user", "content": "Answer from current evidence."}],
        ):
            events.append(event)

    assert len(client.create_calls) == 2
    assert list(client.create_calls[1]["tools"]) == [_tool_schema("read_data")]
    assert client.create_calls[1]["tool_choice"] == "none"
    assert handler_calls == 0
    assert [
        (event.text, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [("Invalid partial final.", "retracted")]


@pytest.mark.asyncio
async def test_explicit_tool_choice_none_rejects_provider_call_without_execution() -> (
    None
):
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeAssistantMessage

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("Invalid partial final."),
                ResponseToolCall(
                    call_id="call-forbidden",
                    tool_name="read_data",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-forbidden", usage={}),
            ]
        ]
    )
    handler_calls = 0

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "must not run"}

    events = []
    with pytest.raises(RuntimeError, match="tool execution is disabled"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _read}),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Answer without tools."}],
            tool_choice="none",
        ):
            events.append(event)

    assert list(client.create_calls[0]["tools"]) == [_tool_schema("read_data")]
    assert client.create_calls[0]["tool_choice"] == "none"
    assert handler_calls == 0
    assert [
        (event.text, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [("Invalid partial final.", "retracted")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "artifact_chunks",
    (
        ("<\uff5c\uff5cDSML\uff5c\uff5ctool_calls>quant_eval_formula",),
        (" \u2003\n", "<||DS", "ML||tool_", "calls>quant_eval_formula"),
    ),
)
async def test_terminal_dsml_control_artifact_is_bounded_and_never_executes(
    artifact_chunks: tuple[str, ...],
) -> None:
    from vestry.runtime.loop.model_loop import (
        LoopProgressPolicy,
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    artifact_stream = [
        *assistant_message_events(*artifact_chunks),
        ResponseCompleted(response_id="resp-artifact", usage={}),
    ]
    client = _FakeResponsesClient(streams=[artifact_stream, artifact_stream])
    handler_calls = 0

    @_runtime_tool_handler
    async def _formula(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "must not run"}

    events = []
    with pytest.raises(
        RuntimeError, match="Provider repeatedly returned no complete action or answer"
    ):
        async for event in ModelToolLoop(
            client=client,
            progress_policy=LoopProgressPolicy(max_empty_responses=2),
            tool_registry=_tool_snapshot({"quant_eval_formula": _formula}),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Calculate the result."}],
            metadata={"provider": "deepseek"},
        ):
            events.append(event)

    assert handler_calls == 0
    assert len(client.create_calls) == 2
    assert list(client.create_calls[1]["tools"]) == [_tool_schema("quant_eval_formula")]
    assert client.create_calls[1]["tool_choice"] is None
    assert not any(isinstance(event, RuntimeTextDelta) for event in events)
    assert not any(isinstance(event, RuntimeCompleted) for event in events)


@pytest.mark.asyncio
async def test_terminal_dsml_control_artifact_recovers_with_one_clean_closeout() -> (
    None
):
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(
                    "\n<\uff5c\uff5cDSML\uff5c\uff5ctool_calls>analysis_exec"
                ),
                ResponseCompleted(response_id="resp-artifact", usage={}),
            ],
            [
                *assistant_message_events("Clean final answer."),
                ResponseCompleted(response_id="resp-clean", usage={}),
            ],
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Calculate the result."}],
            metadata={"provider": "deepseek"},
        )
    ]

    assert len(client.create_calls) == 2
    assert client.create_calls[1]["tool_choice"] == "none"
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Clean final answer."
    ]
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


@pytest.mark.asyncio
async def test_deepseek_budget_reallocation_recovers_after_dsml_leak() -> None:
    """Replay the production failure order through the current native loop."""

    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-skill",
                    tool_name="Skill",
                    arguments=(
                        '{"skill":"budget-reallocation","args":"rebalance categories"}'
                    ),
                ),
                ResponseToolCall(
                    call_id="call-balance",
                    tool_name="quant_get_balance",
                    arguments='{"include_breakdown":true}',
                ),
                ResponseToolCall(
                    call_id="call-cashflow",
                    tool_name="quant_get_cashflow",
                    arguments='{"months":3}',
                ),
                ResponseCompleted(response_id="resp-tools", usage={}),
            ],
            [
                *assistant_message_events(
                    (
                        "余额工具暂时不可用，但现金流数据已拿到。"  # noqa: RUF001
                        "我继续生成预算重新分配方案。\n\n"
                    ),
                    "<||DSML||tool_calls>analysis_exec",
                ),
                ResponseCompleted(response_id="resp-dsml-leak", usage={}),
            ],
            [
                *assistant_message_events("预算重新分配建议如下。"),
                ResponseCompleted(response_id="resp-clean", usage={}),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _skill(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Budget reallocation skill loaded"}

    @_runtime_tool_handler
    async def _balance(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "error": True,
            "error_code": "tool_internal_contract_invalid",
            "retryable": False,
            "summary": "Balance is temporarily unavailable.",
        }

    @_runtime_tool_handler
    async def _cashflow(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Cash flow analysis"}

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot(
                {
                    "Skill": _skill,
                    "quant_get_balance": _balance,
                    "quant_get_cashflow": _cashflow,
                }
            ),
        ).run(
            model="deepseek-v4-flash-vision-exp",
            input=[
                {
                    "role": "user",
                    "content": "请根据现金流重新分配这个月的预算",
                }
            ],
            metadata={"provider": "deepseek"},
        )
    ]

    assert len(client.create_calls) == 3
    assert client.create_calls[2]["tool_choice"] is None
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "预算重新分配建议如下。"
    ]
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


@pytest.mark.asyncio
async def test_explicit_deepseek_message_rejects_split_dsml_control_artifact() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg-artifact",
                    phase="final_answer",
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-artifact",
                    phase="final_answer",
                    text="\n<\uff5c\uff5cDS",
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg-artifact",
                    phase="final_answer",
                    text="ML\uff5c\uff5ctool_calls>analysis_exec",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg-artifact",
                    phase="final_answer",
                    text=("\n<\uff5c\uff5cDSML\uff5c\uff5ctool_calls>analysis_exec"),
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp-artifact", usage={}),
            ],
            [
                *assistant_message_events("Recovered answer."),
                ResponseCompleted(response_id="resp-clean", usage={}),
            ],
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Answer."}],
            metadata={"provider": "deepseek"},
        )
    ]

    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Recovered answer."
    ]
    assert not any(
        isinstance(
            event,
            RuntimeAssistantMessage
            | RuntimeAssistantMessageDelta
            | RuntimeAssistantMessageStart,
        )
        and event.item_id == "msg-artifact"
        for event in events
    )
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


@pytest.mark.asyncio
async def test_dsml_control_prefix_is_literal_text_for_other_providers() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    answer = (
        "<\uff5c\uff5cDSML\uff5c\uff5ctool_calls> is literal text from this provider."
    )
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(answer),
                ResponseCompleted(response_id="resp-literal", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="qwen-test",
            input=[{"role": "user", "content": "Repeat the literal."}],
            metadata={"provider": "qwen"},
        )
    ]

    assert RuntimeTextDelta(text=answer) in events
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


@pytest.mark.asyncio
async def test_plain_text_mentioning_dsml_is_not_a_control_artifact() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    answer = "DSML is discussed here as ordinary text, not a control tag."
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(answer),
                ResponseCompleted(response_id="resp-plain-dsml", usage={}),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Explain the term."}],
            metadata={"provider": "deepseek"},
        )
    ]

    assert RuntimeTextDelta(text=answer) in events
    assert any(isinstance(event, RuntimeCompleted) for event in events)


@pytest.mark.asyncio
async def test_function_only_turn_rejects_unadvertised_native_search() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeWebSearchActivity,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("Invalid partial final."),
                ResponseWebSearchActivity(
                    item_id="search-not-advertised",
                    status="started",
                    output_index=0,
                    action=ResponseWebSearchAction(
                        kind="search",
                        query="must not run",
                    ),
                ),
                ResponseCompleted(response_id="resp-forbidden", usage={}),
            ]
        ]
    )
    handler_calls = 0

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "must not run"}

    events = []
    with pytest.raises(RuntimeError, match="native web search capability"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _read}),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Answer with available tools."}],
        ):
            events.append(event)

    assert len(client.create_calls) == 1
    assert list(client.create_calls[0]["tools"]) == [_tool_schema("read_data")]
    assert handler_calls == 0
    assert not any(isinstance(event, RuntimeWebSearchActivity) for event in events)
    assert [
        (event.text, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [("Invalid partial final.", "retracted")]


@pytest.mark.asyncio
async def test_native_search_only_turn_rejects_unadvertised_function_call() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeWebSearchActivity,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseWebSearchActivity(
                    item_id="search-advertised",
                    status="started",
                    output_index=0,
                    action=ResponseWebSearchAction(
                        kind="search",
                        query="allowed search",
                    ),
                ),
                *assistant_message_events("Invalid partial final."),
                ResponseToolCall(
                    call_id="call-not-advertised",
                    tool_name="read_data",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-forbidden", usage={}),
            ]
        ]
    )
    events = []
    with pytest.raises(RuntimeError, match="advertised function"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({}, include_native_web_search=True),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Search only."}],
        ):
            events.append(event)

    assert len(client.create_calls) == 1
    assert list(client.create_calls[0]["tools"]) == [{"type": "web_search"}]
    activities = [
        event for event in events if isinstance(event, RuntimeWebSearchActivity)
    ]
    assert [(event.status, event.error) for event in activities] == [
        ("started", None),
        (
            "failed",
            "Provider emitted a tool call without an advertised function or "
            "custom capability",
        ),
    ]
    assert [
        (event.text, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [("Invalid partial final.", "retracted")]


@pytest.mark.asyncio
async def test_caller_tool_restriction_rejects_search_after_empty_response() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeWebSearchActivity,
    )

    client = _FakeResponsesClient(
        streams=[
            [ResponseCompleted(response_id="resp-empty", usage={})],
            [
                *assistant_message_events("Invalid partial final."),
                ResponseWebSearchActivity(
                    item_id="search-forbidden",
                    status="started",
                    output_index=0,
                    action=ResponseWebSearchAction(
                        kind="search",
                        query="must not run",
                    ),
                ),
                ResponseCompleted(response_id="resp-forbidden", usage={}),
            ],
        ]
    )
    handler_calls = 0

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "must not run"}

    events = []
    with pytest.raises(RuntimeError, match="native web search activity"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _read}),
        ).run(
            model="test-model",
            tool_choice="none",
            input=[{"role": "user", "content": "Answer from current evidence."}],
        ):
            events.append(event)

    assert len(client.create_calls) == 2
    assert list(client.create_calls[1]["tools"]) == [_tool_schema("read_data")]
    assert client.create_calls[1]["tool_choice"] == "none"
    assert handler_calls == 0
    assert not any(isinstance(event, RuntimeWebSearchActivity) for event in events)
    assert [
        (event.text, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [("Invalid partial final.", "retracted")]


@pytest.mark.asyncio
async def test_resumed_turn_forwards_durable_provider_continuation_state() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(
                    "Resumed answer.",
                    item_id="msg_final",
                    phase="final_answer",
                ),
                ResponseCompleted(response_id="resp_resumed", usage={}),
            ]
        ]
    )
    continuation_state = {
        "schema_version": 1,
        "provider": "gemini",
        "contents": [{"role": "model", "parts": [{"functionCall": {"name": "x"}}]}],
    }

    _ = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test-model",
            input=[
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": "{}",
                }
            ],
            previous_response_id="resp_before_restart",
            continuation_state=continuation_state,
        )
    ]

    assert client.create_calls[0]["previous_response_id"] == "resp_before_restart"
    assert client.create_calls[0]["continuation_state"] == continuation_state


@pytest.mark.asyncio
async def test_resumed_loop_accumulates_usage() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
    )
    from vestry.runtime.loop_state import ResponsesLoopState
    from vestry.runtime.run_usage import run_usage_registry

    run_id = "run-resumed-usage"

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("Resumed answer."),
                ResponseCompleted(
                    response_id="resp-after-permission",
                    usage={
                        "input_tokens": 7,
                        "cached_input_tokens": 4,
                        "output_tokens": 5,
                        "reasoning_tokens": 2,
                    },
                    usage_reported=True,
                ),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test-model",
            input=[],
            metadata={"run_id": run_id},
            resume_state=ResponsesLoopState.create(
                accumulated_usage={
                    "input_tokens": 11,
                    "cached_input_tokens": 0,
                    "output_tokens": 3,
                    "reasoning_tokens": 1,
                },
                turn_index=2,
            ).to_payload(),
        )
    ]

    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.usage == {
        "input_tokens": 18,
        "cached_input_tokens": 4,
        "output_tokens": 8,
        "reasoning_tokens": 3,
    }
    snapshot = run_usage_registry.get(run_id)
    assert snapshot is not None
    assert snapshot.usage.cached_input_tokens == 4
    assert snapshot.provider_model == "test-model"
    assert snapshot.provider_attempts.usage_reported_attempts == 1
    assert snapshot.provider_attempts.usage.model_dump() == {
        "input_tokens": 7,
        "cached_input_tokens": 4,
        "output_tokens": 5,
        "reasoning_tokens": 2,
    }
    assert snapshot.provider_attempts.provider_usage_evaluable is True
    run_usage_registry.discard(run_id)


@pytest.mark.asyncio
async def test_resumed_loop_enforces_cumulative_tool_call_limit() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.loop_state import ResponsesLoopState

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-over-limit",
                    tool_name="read_data",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-over-limit",
                    usage={},
                ),
            ]
        ]
    )
    handler_called = False

    @_runtime_tool_handler
    async def read_data(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_called
        handler_called = True
        return {"ok": True}

    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot({"read_data": read_data}),
    )

    with pytest.raises(RuntimeError, match="Tool call limit exceeded"):
        _ = [
            event
            async for event in loop.run(
                model="test-model",
                input=[],
                resume_state=ResponsesLoopState.create(
                    executed_tool_call_count=1,
                    turn_index=1,
                    resolved_max_tool_calls=1,
                ).to_payload(),
            )
        ]
    assert handler_called is False


@pytest.mark.asyncio
async def test_explicit_assistant_phases_preserve_item_identity() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg_commentary",
                    phase="commentary",
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg_commentary",
                    phase="commentary",
                    text="I'll inspect the evidence first.",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg_commentary",
                    phase="commentary",
                    text="I'll inspect the evidence first.",
                    output_index=0,
                ),
                ResponseAssistantMessageStart(
                    item_id="msg_final",
                    phase="final_answer",
                    output_index=1,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg_final",
                    phase="final_answer",
                    text="Here is the verified answer.",
                    output_index=1,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg_final",
                    phase="final_answer",
                    text="Here is the verified answer.",
                    output_index=1,
                ),
                ResponseCompleted(response_id="resp_explicit", usage={}),
            ]
        ]
    )
    loop = ModelToolLoop(client=client)

    events = [
        event
        async for event in loop.run(
            model="test-model",
            input=[{"role": "user", "content": "Analyze this"}],
            metadata={"run_id": "run-explicit"},
        )
    ]

    assert events == [
        RuntimeAssistantMessageStart(
            item_id="msg_commentary",
            phase="commentary",
            output_index=0,
        ),
        RuntimeAssistantMessageDelta(
            item_id="msg_commentary",
            phase="commentary",
            text="I'll inspect the evidence first.",
            output_index=0,
        ),
        RuntimeAssistantMessage(
            item_id="msg_commentary",
            phase="commentary",
            text="I'll inspect the evidence first.",
            output_index=0,
        ),
        RuntimeAssistantMessageStart(
            item_id="msg_final",
            phase="final_answer",
            output_index=1,
        ),
        RuntimeAssistantMessageDelta(
            item_id="msg_final",
            phase="final_answer",
            text="Here is the verified answer.",
            output_index=1,
        ),
        RuntimeTextDelta(text="Here is the verified answer."),
        RuntimeCompleted(
            response_id="resp_explicit",
            usage={
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
                "reasoning_tokens": 0,
            },
        ),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first_phase", "second_phase"),
    (
        ("final_answer", "final_answer"),
        (None, None),
        ("final_answer", None),
    ),
)
async def test_provider_turn_rejects_multiple_final_assistant_items_atomically(
    first_phase: str | None,
    second_phase: str | None,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg_final_1",
                    phase=first_phase,
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg_final_1",
                    phase=first_phase,
                    text="First final.",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg_final_1",
                    phase=first_phase,
                    text="First final.",
                    output_index=0,
                ),
                ResponseAssistantMessageStart(
                    item_id="msg_final_2",
                    phase=second_phase,
                    output_index=1,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg_final_2",
                    phase=second_phase,
                    text="Second final.",
                    output_index=1,
                ),
                ResponseCompleted(response_id="resp_multiple_final", usage={}),
            ]
        ]
    )
    events = []

    with pytest.raises(RuntimeError, match="multiple final assistant items"):
        async for event in ModelToolLoop(client=client).run(
            model="test-model",
            input=[{"role": "user", "content": "Answer once."}],
        ):
            events.append(event)

    assert client.create_calls[0]["tools"] is None
    assert client.create_calls[0]["tool_choice"] == "none"
    assert [
        (event.item_id, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [
        ("msg_final_1", "retracted"),
    ]
    assert [
        event.item_id
        for event in events
        if isinstance(event, RuntimeAssistantMessageStart)
    ] == ["msg_final_1"]
    assert not any(isinstance(event, RuntimeCompleted) for event in events)


@pytest.mark.asyncio
async def test_missing_done_keeps_start_output_index() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart(
                    item_id="msg_commentary_without_done",
                    phase="commentary",
                    output_index=7,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg_commentary_without_done",
                    phase="commentary",
                    text="I will inspect the evidence.",
                    output_index=7,
                ),
                ResponseCompleted(
                    response_id="resp_without_done",
                    usage={},
                ),
            ],
            [
                ResponseAssistantMessageStart(
                    item_id="msg_final",
                    phase="final_answer",
                    output_index=0,
                ),
                ResponseAssistantMessageDelta(
                    item_id="msg_final",
                    phase="final_answer",
                    text="Final answer.",
                    output_index=0,
                ),
                ResponseAssistantMessageDone(
                    item_id="msg_final",
                    phase="final_answer",
                    text="Final answer.",
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp_final", usage={}),
            ],
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="test-model",
            input=[{"role": "user", "content": "Analyze this"}],
        )
        if isinstance(
            event,
            RuntimeAssistantMessageStart
            | RuntimeAssistantMessageDelta
            | RuntimeAssistantMessage,
        )
        and event.phase == "commentary"
    ]

    assert events == [
        RuntimeAssistantMessageStart(
            item_id="msg_commentary_without_done",
            phase="commentary",
            output_index=7,
        ),
        RuntimeAssistantMessageDelta(
            item_id="msg_commentary_without_done",
            phase="commentary",
            text="I will inspect the evidence.",
            output_index=7,
        ),
        RuntimeAssistantMessage(
            item_id="msg_commentary_without_done",
            phase="commentary",
            text="I will inspect the evidence.",
            output_index=7,
        ),
    ]
    assert len(client.create_calls) == 2


@pytest.mark.asyncio
async def test_tool_only_turn_emits_runtime_work_update_before_visible_tools() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeToolStart,
        RuntimeWorkUpdate,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_match",
                    tool_name="transaction_match",
                    arguments="{}",
                    item_id="fc_match",
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp_match", usage={}),
            ],
            [
                *assistant_message_events("Matched the transaction."),
                ResponseCompleted(response_id="resp_final", usage={}),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "match found"}

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"transaction_match": _handler}),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "晚餐 128"}],
            metadata={"run_id": "run-tool-only"},
        )
    ]

    update_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, RuntimeWorkUpdate)
    )
    tool_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, RuntimeToolStart)
    )
    assert update_index < tool_index
    assert events[update_index] == RuntimeWorkUpdate(
        item_id="run-tool-only:work:provider-turn:0",
        provider_turn=0,
        state="working",
        label_key="working",
        related_call_ids=("call_match",),
    )
    start = events[tool_index]
    assert isinstance(start, RuntimeToolStart)
    assert start.item_id == "fc_match"
    assert start.output_index == 0
    assert start.provider_turn == 0
    result = next(
        event
        for event in events
        if type(event).__name__ == "RuntimeToolEnd" and event.call_id == "call_match"
    )
    assert result.item_id == "fc_match"
    assert result.output_index == 0
    assert result.provider_turn == 0
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert [item.type for item in completed.response_items] == [
        "function_call",
        "function_call_output",
    ]
    function_call, function_output = completed.response_items
    assert function_call.call_id == "call_match"
    assert function_call.item_id == "fc_match"
    assert function_call.output_index == 0
    assert function_call.provider_turn == 0
    assert function_output.call_id == "call_match"
    assert function_output.item_id == "fc_match:output"
    assert function_output.output_index == 0
    assert function_output.provider_turn == 0


@pytest.mark.asyncio
async def test_unvalidated_proposal_shaped_output_keeps_tools_available() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-proposal",
                    tool_name="propose_transaction",
                    arguments='{"amount":128}',
                    item_id="fc-proposal",
                    output_index=0,
                ),
                ResponseCompleted(
                    response_id="resp-proposal",
                    usage={},
                ),
            ],
            [
                *assistant_message_events("Please review the proposal below."),
                ResponseCompleted(
                    response_id="resp-closeout",
                    usage={},
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _propose(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Proposal ready",
            "proposal_group": {"group_id": "pg-1", "status": "pending"},
        }

    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"propose_transaction": _propose}),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "晚餐 128"}],
            metadata={"provider": "glm"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "max",
                    "top_p": 0.8,
                }
            },
        )
    ]

    assert list(client.create_calls[0]["tools"]) == [
        _tool_schema("propose_transaction")
    ]
    assert list(client.create_calls[1]["tools"]) == [
        _tool_schema("propose_transaction")
    ]
    assert client.create_calls[1]["tool_choice"] is None
    assert client.create_calls[1]["parallel_tool_calls"] is True
    assert client.create_calls[0]["extra_body"] == {
        "provider_options": {
            "thinking": True,
            "reasoning_effort": "max",
            "top_p": 0.8,
        }
    }


@pytest.mark.asyncio
async def test_automation_finalize_publishes_one_atomic_server_owned_answer() -> None:
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
        ToolRuntimeSpec,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-finalize",
                    tool_name="automation_finalize",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-finalize",
                    usage={},
                ),
            ],
        ]
    )
    state = ToolRuntimeState()
    compaction_attempts = 0

    async def _compact(_state):
        nonlocal compaction_attempts
        compaction_attempts += 1
        return None

    async def _finalize(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "schema_version": 1,
            "summary": "Finalized this Automation report and memory update.",
            "automation_id": "automation-1",
            "attempt_id": "attempt-1",
            "memory_status": "staged",
            "finalization": {
                "title": "Cash runway improved",
                "summary": "Lower discretionary spending extended the runway.",
                "body_markdown": "The complete standalone report.",
            },
        }

    def _resolve_completion(output: dict[str, object]) -> object:
        return output["finalization"]

    def _validate_completion(output: object) -> object:
        return output

    finalize_def = ToolDef(
        name="automation_finalize",
        input_schema={"type": "object", "properties": {}},
        handler=_finalize,
        description_builder="Run automation_finalize.",
        results=ToolResultSpec(
            output_schema={"type": "object"},
            validate_output=_validate_completion,
            automation_completion_resolver=_resolve_completion,
        ),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("automation_finalization", "*", "write"),),
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        display=ToolDisplaySpec(capability_kind="action"),
    )
    tool_snapshot = _tool_snapshot(
        {"automation_finalize": _finalize},
        tool_defs=(finalize_def,),
    )
    runtime_handlers = build_runtime_tool_handlers(
        custom_tool_handlers={"automation_finalize": _finalize},
        tool_defs=tool_snapshot.tool_defs,
        attribution_run=AttributionRun.open(
            run_id="run-automation-finalize",
            session_id="session-automation-finalize",
        ),
    )
    tool_snapshot = tool_snapshot.with_runtime_handlers(runtime_handlers)

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=tool_snapshot,
            tool_runtime_state=state,
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Prepare the report."}],
            metadata={"run_id": "run-automation-finalize"},
            frontier_compactor=_compact,
        )
    ]

    assert list(client.create_calls[0]["tools"]) == [
        _tool_schema("automation_finalize")
    ]
    assert len(client.create_calls) == 1
    assert compaction_attempts == 0
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "The complete standalone report."
    ]
    assert [
        (event.item_id, event.phase)
        for event in events
        if isinstance(event, RuntimeAssistantMessageStart)
    ] == [("run-automation-finalize:assistant:1:0", "final_answer")]
    assert [
        (event.item_id, event.phase, event.text)
        for event in events
        if isinstance(event, RuntimeAssistantMessageDelta)
    ] == [
        (
            "run-automation-finalize:assistant:1:0",
            "final_answer",
            "The complete standalone report.",
        )
    ]
    completed = events[-1]
    assert isinstance(completed, RuntimeCompleted)
    assert completed.final_response_identity == {
        "response_id": "resp-finalize",
        "item_id": "run-automation-finalize:assistant:1:0",
        "output_index": 0,
        "provider_turn": 1,
        "phase": "final_answer",
    }
    assert not any(
        getattr(item, "phase", None) == "final_answer"
        for item in completed.response_items
    )


@pytest.mark.asyncio
async def test_proposal_continues_to_financial_explanation_and_card() -> None:
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
        ToolRuntimeSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    answer_token = "[proposal:grp-production]"
    final_answer = (
        "The plan needs a monthly contribution and downside review.\n\n" + answer_token
    )
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(
                    "I prepared the proposal.",
                    item_id="msg-production-proposal",
                ),
                ResponseToolCall(
                    call_id="call-production-proposal",
                    tool_name="propose_transaction",
                    arguments='{"amount":128}',
                    item_id="fc-production-proposal",
                    output_index=0,
                ),
                ResponseCompleted(
                    response_id="resp-production-proposal",
                    usage={},
                ),
            ],
            [
                *assistant_message_events(
                    final_answer, item_id="msg-plan", phase="final_answer"
                ),
                ResponseCompleted(response_id="resp-plan", usage={}),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _propose(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Proposal ready",
            "proposal_group": {"group_id": "grp-production", "status": "pending"},
            "answer_part": {
                "type": "proposal_ref",
                "group_id": "grp-production",
            },
            "answer_token": answer_token,
            "render_contract": "proposal_anchor_v1",
        }

    tool_def = ToolDef(
        name="propose_transaction",
        input_schema={"type": "object", "properties": {}},
        handler=_propose,
        description_builder="Create a transaction proposal.",
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        results=ToolResultSpec(never_persist=True, model_view="interaction_ref"),
        display=ToolDisplaySpec(
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
            result_kind="approval",
        ),
    )
    registry = _tool_snapshot(
        {tool_def.name: _propose},
        tool_defs=(tool_def,),
        request=build_vestry_loop_tool_pool_request(
            provider="glm",
            model="glm-5.2",
        ),
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "晚餐 128"}],
            metadata={"provider": "glm", "run_id": "run-production-proposal"},
        )
    ]

    assert len(client.create_calls) == 2
    assert client.create_calls[1]["previous_response_id"] == "resp-production-proposal"
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        final_answer
    ]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.final_response_identity["response_id"] == "resp-plan"
    assert completed.final_response_identity["phase"] == "final_answer"
    assert [item.type for item in completed.response_items].count(
        "function_call_output"
    ) == 1


@pytest.mark.asyncio
async def test_permission_resumed_proposal_continues_with_its_committed_receipt() -> (
    None
):
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolResultSpec,
        ToolRuntimeSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeTextDelta,
        RuntimeToolPermissionRequest,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-permission-proposal",
                    tool_name="propose_transaction",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp-permission-proposal",
                    usage={},
                ),
            ],
            [
                *assistant_message_events(
                    "[proposal:grp-permission]", phase="final_answer"
                ),
                ResponseCompleted(response_id="resp-permission-answer", usage={}),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()

    @_runtime_tool_handler
    async def _propose(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Proposal ready",
            "proposal_group": {"group_id": "grp-permission", "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": "grp-permission"},
            "answer_token": "[proposal:grp-permission]",
        }

    tool_def = ToolDef(
        name="propose_transaction",
        input_schema={"type": "object", "properties": {}},
        handler=_propose,
        description_builder="Create a transaction proposal.",
        semantics=ToolSemanticsSpec(
            requires_user_interaction=True,
        ),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
        ),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        results=ToolResultSpec(never_persist=True, model_view="interaction_ref"),
        display=ToolDisplaySpec(
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
            result_kind="approval",
        ),
    )
    registry = _tool_snapshot(
        {tool_def.name: _propose},
        tool_defs=(tool_def,),
        request=build_vestry_loop_tool_pool_request(
            provider="glm",
            model="glm-5.2",
        ),
    )
    events: list[object] = []

    async def _collect() -> None:
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
            tool_permission_store=permission_store,
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "create it"}],
            metadata={
                "provider": "glm",
                "run_id": "run-permission-proposal",
                "session_id": "session-permission-proposal",
                "actor": "actor-permission-proposal",
                "original_query": "create it",
            },
        ):
            events.append(event)

    task = asyncio.create_task(_collect())
    for _ in range(100):
        if any(isinstance(event, RuntimeToolPermissionRequest) for event in events):
            break
        await asyncio.sleep(0.01)
    assert permission_store.resolve(
        session_id="session-permission-proposal",
        call_id="call-permission-proposal",
        actor="actor-permission-proposal",
        approved=True,
    )
    await asyncio.wait_for(task, timeout=1)

    assert len(client.create_calls) == 2
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "[proposal:grp-permission]"
    ]


@pytest.mark.asyncio
async def test_mixed_proposal_and_read_results_preserve_profile() -> None:
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
        ToolRuntimeSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-mixed-proposal",
                    tool_name="propose_transaction",
                    arguments="{}",
                ),
                ResponseToolCall(
                    call_id="call-mixed-read",
                    tool_name="read_data",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-mixed-tools", usage={}),
            ],
            [
                *assistant_message_events(
                    "synthesis with proposal context\n\n[proposal:grp-mixed]"
                ),
                ResponseCompleted(
                    response_id="resp-mixed-medium",
                    usage={},
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _propose(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Proposal ready",
            "proposal_group": {"group_id": "grp-mixed", "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": "grp-mixed"},
            "answer_token": "[proposal:grp-mixed]",
        }

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Analysis evidence ready", "evidence": [{"value": 42}]}

    proposal_def = ToolDef(
        name="propose_transaction",
        input_schema={"type": "object", "properties": {}},
        handler=_propose,
        description_builder="Create a transaction proposal.",
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        results=ToolResultSpec(never_persist=True, model_view="interaction_ref"),
        display=ToolDisplaySpec(
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
            result_kind="approval",
        ),
    )
    read_def = ToolDef(
        name="read_data",
        input_schema={"type": "object", "properties": {}},
        handler=_read,
        description_builder="Read evidence.",
        display=ToolDisplaySpec(capability_kind="read"),
    )
    tool_defs = (proposal_def, read_def)
    registry = _tool_snapshot(
        {
            proposal_def.name: _propose,
            read_def.name: _read,
        },
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(
            provider="glm",
            model="glm-5.2",
        ),
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "propose and analyze"}],
            metadata={"provider": "glm", "run_id": "run-mixed-proposal"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "max",
                }
            },
        )
    ]

    # The turn that stops calling tools is promoted without changing the
    # user-selected profile or adding a regeneration turn.
    assert [
        call["extra_body"]["provider_options"]["reasoning_effort"]
        for call in client.create_calls
    ] == ["max", "max"]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "synthesis with proposal context\n\n[proposal:grp-mixed]"
    ]


@pytest.mark.asyncio
async def test_glm_agentic_turns_preserve_effort_and_promote_text() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-read",
                    tool_name="read_data",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-tool", usage={}),
            ],
            [
                *assistant_message_events("final answer from selected profile"),
                ResponseCompleted(response_id="resp-candidate", usage={}),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "data ready"}

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read_data": _read}),
        ).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "analyze"}],
            metadata={"provider": "glm"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "max",
                }
            },
        )
    ]

    # The user-selected profile is immutable across provider turns. The turn
    # that stops calling tools ends the run, so no regeneration turn follows.
    assert [
        call["extra_body"]["provider_options"]["reasoning_effort"]
        for call in client.create_calls
    ] == ["max", "max"]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "final answer from selected profile"
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "transaction_type",
    [
        "expense",
        "income",
        "transfer",
        None,
    ],
)
async def test_bookkeeping_suggestion_preserves_full_followup_tool_capability(
    transaction_type: str | None,
) -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import ModelToolLoop

    arguments: dict[str, object] = {"query": "晚餐 128", "amount": 128}
    if transaction_type is not None:
        arguments["type"] = transaction_type
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-suggest",
                    tool_name="bookkeeping_suggest_defaults",
                    arguments=json.dumps(arguments, ensure_ascii=False),
                    item_id="fc-suggest",
                    output_index=0,
                ),
                ResponseCompleted(
                    response_id="resp-suggest",
                    usage={},
                ),
            ],
            [
                *assistant_message_events("Ready for the next bookkeeping step."),
                ResponseCompleted(
                    response_id="resp-followup",
                    usage={},
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Defaults ready"}

    names = (
        "Skill",
        "bookkeeping_suggest_defaults",
        "ask_user_question",
        "propose_transaction",
        "propose_transactions",
        "tool_result_fetch",
        "financial_health",
    )
    tool_defs = tuple(
        ToolDef(
            name=name,
            input_schema={"type": "object", "properties": {}},
            handler=_handler,
            description_builder=f"Run {name}.",
            display=ToolDisplaySpec(
                capability_kind=("analysis" if name == "financial_health" else "action"),
            ),
        )
        for name in names
    )
    registry = _tool_snapshot(
        dict.fromkeys(names, _handler),
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(
            provider="glm",
            model="glm-test",
        ),
    )

    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
        ).run(
            model="glm-test",
            input=[{"role": "user", "content": "晚餐 128"}],
        )
    ]

    first_names = [tool["name"] for tool in client.create_calls[0]["tools"]]
    followup_names = [tool["name"] for tool in client.create_calls[1]["tools"]]
    assert first_names == list(names)
    assert followup_names == list(names)


@pytest.mark.asyncio
async def test_tool_start_precedes_handler_and_cancel_stops_it() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeToolStart,
        RuntimeWorkUpdate,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_blocked",
                    tool_name="blocked_tool",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp_blocked", usage={}),
            ]
        ]
    )
    handler_started = asyncio.Event()
    handler_cancelled = asyncio.Event()

    @_runtime_tool_handler
    async def _blocked_handler(
        _arguments: dict[str, object],
    ) -> dict[str, object]:
        handler_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            handler_cancelled.set()
        return {"summary": "unreachable"}

    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot({"blocked_tool": _blocked_handler}),
    )
    stream = loop.run(
        model="test-model",
        input=[{"role": "user", "content": "Run it"}],
    )

    update = await asyncio.wait_for(anext(stream), timeout=0.5)
    assert isinstance(update, RuntimeWorkUpdate)
    start = await asyncio.wait_for(anext(stream), timeout=0.5)
    assert isinstance(start, RuntimeToolStart)
    await asyncio.wait_for(handler_started.wait(), timeout=0.5)

    await stream.aclose()
    await asyncio.wait_for(handler_cancelled.wait(), timeout=0.5)


@pytest.mark.asyncio
async def test_tool_cycle_resumes_previous_response() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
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
                ),
            ],
            [
                *assistant_message_events(
                    "Net worth is [value:e_aaaaaaaaaaaaaaaaaaaa]."
                ),
                ResponseReasoningUpdate(reasoning_tokens=1),
                ResponseCompleted(
                    response_id="resp_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 14,
                        "reasoning_tokens": 1,
                    },
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def quant_get_balance(arguments: dict[str, object]) -> dict[str, object]:
        assert arguments == {"include_breakdown": True}
        return {
            "summary": "Fetched balance snapshot",
            "evidence": [
                {
                    "handle": {
                        "alias": "e_aaaaaaaaaaaaaaaaaaaa",
                        "evidence_id": "ev_run_call_1",
                        "display_value": "HKD 100",
                    },
                    "item": {
                        "evidence_id": "ev_run_call_1",
                        "label": "Net Worth",
                        "display_value": "HKD 100",
                    },
                }
            ],
            "balance": {"net_worth": 100},
        }

    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot({"quant_get_balance": quant_get_balance}),
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "How much am I worth?"}],
        )
    ]
    non_reasoning_events = events

    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeWorkUpdate",
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeAssistantMessageStart",
        "RuntimeAssistantMessageDelta",
        "RuntimeTextDelta",
        "RuntimeCompleted",
    ]

    assert non_reasoning_events[1] == RuntimeToolStart(
        call_id="call_1",
        tool_name="quant_get_balance",
        is_native=False,
        arguments={"include_breakdown": True},
    )
    assert non_reasoning_events[2] == RuntimeToolEnd(
        call_id="call_1",
        tool_name="quant_get_balance",
        is_native=False,
        summary="Fetched balance snapshot",
        output={
            "summary": "Fetched balance snapshot",
            "evidence": [
                {
                    "handle": {
                        "alias": "e_aaaaaaaaaaaaaaaaaaaa",
                        "evidence_id": "ev_run_call_1",
                        "display_value": "HKD 100",
                    },
                    "item": {
                        "evidence_id": "ev_run_call_1",
                        "label": "Net Worth",
                        "display_value": "HKD 100",
                    },
                }
            ],
            "balance": {"net_worth": 100},
        },
        outcome=non_reasoning_events[2].outcome,
        duration_ms=non_reasoning_events[2].duration_ms,
    )
    assert non_reasoning_events[2].duration_ms >= 0
    assert non_reasoning_events[5] == RuntimeTextDelta(
        text="Net worth is [value:e_aaaaaaaaaaaaaaaaaaaa]."
    )
    assert non_reasoning_events[6] == RuntimeCompleted(
        response_id="resp_2",
        usage={
            "input_tokens": 14,
            "cached_input_tokens": 0,
            "output_tokens": 22,
            "reasoning_tokens": 3,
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
                    "evidence": [
                        {
                            "handle": {
                                "alias": "e_aaaaaaaaaaaaaaaaaaaa",
                                "evidence_id": "ev_run_call_1",
                                "display_value": "HKD 100",
                            },
                            "item": {
                                "evidence_id": "ev_run_call_1",
                                "label": "Net Worth",
                                "display_value": "HKD 100",
                            },
                        }
                    ],
                    "balance": {"net_worth": 100},
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]


@pytest.mark.asyncio
async def test_permission_request_persists_resume_state() -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeToolPermissionRequest,
    )
    from vestry.runtime.loop_state import ResponsesLoopState

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_ask_1",
                    tool_name="propose_transaction",
                    arguments='{"amount":88.2}',
                ),
                ResponseToolCall(
                    call_id="call_ready_after_ask",
                    tool_name="read_after_approval",
                    arguments='{"scope":"ledger"}',
                ),
                ResponseCompleted(
                    response_id="resp_ask_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    continuation_state={
                        "schema_version": 1,
                        "provider": "test",
                        "messages": [
                            {"role": "assistant", "tool_calls": ["call_ask_1"]}
                        ],
                    },
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()

    handler_called = False
    ready_handler_called = False

    @_runtime_tool_handler
    async def propose_transaction(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_called
        handler_called = True
        return {"arguments": arguments}

    @_runtime_tool_handler
    async def read_after_approval(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal ready_handler_called
        ready_handler_called = True
        return {"summary": "read complete", "arguments": arguments}

    tool_defs = (
        ToolDef(
            name="propose_transaction",
            input_schema={
                "type": "object",
                "properties": {"amount": {"type": "number"}},
            },
            handler=propose_transaction,
            description_builder="Prepare a transaction proposal.",
            semantics=ToolSemanticsSpec(requires_user_interaction=True),
        ),
        ToolDef(
            name="read_after_approval",
            input_schema={
                "type": "object",
                "properties": {"scope": {"type": "string"}},
            },
            handler=read_after_approval,
            description_builder="Read data after the approval gate.",
            semantics=ToolSemanticsSpec(requires_user_interaction=False),
        ),
    )
    registry = _tool_snapshot(
        {
            "propose_transaction": propose_transaction,
            "read_after_approval": read_after_approval,
        },
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(provider="xai", model="grok-test"),
    )

    tool_state = ToolRuntimeState(active_skills=["pf-finance-manager"])
    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
        tool_runtime_state=tool_state,
    )
    resume_state = ResponsesLoopState.create(
        accumulated_usage={
            "input_tokens": 5,
            "cached_input_tokens": 0,
            "output_tokens": 4,
            "reasoning_tokens": 3,
        },
        executed_tool_call_count=2,
        turn_index=3,
        resolved_max_tool_calls=10,
    ).to_payload()
    runtime_metadata = {
        "turn_resume_schema_version": 2,
        "timezone": "Asia/Shanghai",
        "business_date": "2026-08-05",
        "session_id": "sess-1",
        "actor": "dev-token",
        "user_id": "tenant-1",
        "provider": "xai",
        "provider_model": "grok-4.3-latest",
        "provider_options": {"reasoning_effort": "high"},
        "current_route": "/accounts",
        "active_ledger_id": "ledger-1",
        "web_search_enabled": True,
        "mentions": [
            {
                "type": "account",
                "id": "account-1",
                "label_snapshot": "Checking",
            }
        ],
        "mentioned_account_ids": ["account-1"],
        "original_query": "Record a transaction",
    }

    stream = loop.run(
        model="grok-4.3-latest",
        input=[{"role": "user", "content": "Record a transaction"}],
        metadata={
            "session_id": "sess-1",
            "actor": "dev-token",
            "provider": "xai",
        },
        runtime_metadata=runtime_metadata,
        resume_state=resume_state,
    )
    non_reasoning_events = []
    try:
        async for event in stream:
            non_reasoning_events.append(event)
            if isinstance(event, RuntimeToolPermissionRequest):
                break
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(anext(stream), timeout=0.01)
    finally:
        await stream.aclose()

    assert handler_called is False
    assert ready_handler_called is False
    assert non_reasoning_events[1] == RuntimeToolPermissionRequest(
        call_id="call_ask_1",
        tool_name="propose_transaction",
        arguments={"amount": 88.2},
        reason="This tool requires explicit user interaction before it can run.",
        matched_rule="requires-user-interaction",
    )
    assert type(non_reasoning_events[0]).__name__ == "RuntimeWorkUpdate"
    assert len(non_reasoning_events) == 2
    assert len(client.create_calls) == 1
    pending = permission_store.get(
        session_id="sess-1",
        call_id="call_ask_1",
        actor="dev-token",
    )
    assert pending.effective_tool_name == "propose_transaction"
    assert pending.wire_tool_name == "propose_transaction"
    assert pending.tool_ref == "propose_transaction@1"
    assert pending.arguments == {"amount": 88.2}
    assert pending.previous_response_id == "resp_ask_1"
    assert pending.provider == "xai"
    assert pending.provider_model == "grok-4.3-latest"
    assert pending.continuation_state == {
        "schema_version": 1,
        "provider": "test",
        "messages": [{"role": "assistant", "tool_calls": ["call_ask_1"]}],
    }
    assert pending.prepared_outputs == ()
    assert [call.call_id for call in pending.deferred_calls] == ["call_ready_after_ask"]
    assert pending.deferred_calls[0].arguments == {"scope": "ledger"}
    assert pending.item_id == "runtime:function-call:3:0"
    assert pending.output_index == 0
    assert pending.provider_turn == 3
    assert pending.raw_arguments == '{"amount":88.2}'
    assert pending.deferred_calls[0].item_id == "runtime:function-call:3:1"
    assert pending.deferred_calls[0].output_index == 1
    assert pending.deferred_calls[0].provider_turn == 3
    assert set(pending.runtime_metadata["pending_tool_contracts"]) == {
        "propose_transaction@1",
        "read_after_approval@1",
    }
    assert pending.runtime_metadata == {
        "pending_tool_contracts": pending.runtime_metadata["pending_tool_contracts"],
        **runtime_metadata,
        "tool_runtime_state": tool_state.to_dict(),
    }
    assert ToolRuntimeState.from_dict(
        pending.runtime_metadata["tool_runtime_state"]
    ).active_skills == ["pf-finance-manager"]
    assert pending.loop_state is not None
    assert pending.loop_state is not None
    assert pending.loop_state.turn_index == 4
    assert pending.loop_state.accumulated_usage == {
        "input_tokens": 15,
        "cached_input_tokens": 0,
        "output_tokens": 12,
        "reasoning_tokens": 3,
    }
    assert [item.type for item in pending.loop_state.response_items] == [
        "function_call",
        "function_call",
    ]


@pytest.mark.asyncio
async def test_live_permission_resolution_wakes_turn() -> None:
    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolResultSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolPermissionRequest,
        RuntimeToolPermissionResolved,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_ask_live",
                    tool_name="propose_transaction",
                    arguments='{"amount":88.2}',
                ),
                ResponseToolCall(
                    call_id="call_ask_second",
                    tool_name="propose_transfer",
                    arguments='{"amount":12.5}',
                ),
                ResponseToolCall(
                    call_id="call_followup_read",
                    tool_name="read_after_approval",
                    arguments='{"scope":"ledger"}',
                ),
                ResponseCompleted(
                    response_id="resp_ask_live",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
            [
                *assistant_message_events("Prepared the proposal."),
                ResponseCompleted(
                    response_id="resp_done_live",
                    usage={
                        "input_tokens": 12,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()
    handler_called = False
    second_handler_called = False
    followup_handler_called = False

    @_runtime_tool_handler
    async def propose_transaction(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_called
        handler_called = True
        return {
            "summary": "Prepared proposal",
            "arguments": arguments,
            "proposal_group": {"group_id": "grp-transaction", "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": "grp-transaction"},
            "answer_token": "[proposal:grp-transaction]",
        }

    @_runtime_tool_handler
    async def read_after_approval(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal followup_handler_called
        followup_handler_called = True
        return {"summary": "Read complete", "arguments": arguments}

    @_runtime_tool_handler
    async def propose_transfer(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal second_handler_called
        second_handler_called = True
        return {
            "summary": "Prepared transfer",
            "arguments": arguments,
            "proposal_group": {"group_id": "grp-transfer", "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": "grp-transfer"},
            "answer_token": "[proposal:grp-transfer]",
        }

    tool_defs = (
        ToolDef(
            name="propose_transaction",
            input_schema={
                "type": "object",
                "properties": {"amount": {"type": "number"}},
            },
            handler=propose_transaction,
            description_builder="Prepare a transaction proposal.",
            semantics=ToolSemanticsSpec(requires_user_interaction=True),
            catalog=ToolCatalogSpec(
                permission_class="write",
                resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
            ),
            results=ToolResultSpec(never_persist=True, model_view="interaction_ref"),
            display=ToolDisplaySpec(
                capability_kind="action",
                interaction_kind="proposal",
                result_surface="answer_body",
            ),
            runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        ),
        ToolDef(
            name="propose_transfer",
            input_schema={
                "type": "object",
                "properties": {"amount": {"type": "number"}},
            },
            handler=propose_transfer,
            description_builder="Prepare a transfer proposal.",
            semantics=ToolSemanticsSpec(requires_user_interaction=True),
            catalog=ToolCatalogSpec(
                permission_class="write",
                resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
            ),
            results=ToolResultSpec(never_persist=True, model_view="interaction_ref"),
            display=ToolDisplaySpec(
                capability_kind="action",
                interaction_kind="proposal",
                result_surface="answer_body",
            ),
            runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        ),
        ToolDef(
            name="read_after_approval",
            input_schema={
                "type": "object",
                "properties": {"scope": {"type": "string"}},
            },
            handler=read_after_approval,
            description_builder="Read after approval.",
            semantics=ToolSemanticsSpec(requires_user_interaction=False),
        ),
    )
    registry = _tool_snapshot(
        {
            "propose_transaction": propose_transaction,
            "propose_transfer": propose_transfer,
            "read_after_approval": read_after_approval,
        },
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(provider="xai", model="grok-test"),
    )

    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )

    events: list[object] = []

    async def collect_events() -> None:
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Record a transaction"}],
            metadata={
                "run_id": "run-live-permission",
                "session_id": "sess-live",
                "actor": "dev-token",
                "provider": "xai",
                "original_query": "Record a transaction",
            },
        ):
            events.append(event)

    task = asyncio.create_task(collect_events())
    for _ in range(50):
        if any(isinstance(event, RuntimeToolPermissionRequest) for event in events):
            break
        await asyncio.sleep(0.01)
    assert any(isinstance(event, RuntimeToolPermissionRequest) for event in events)
    assert permission_store.resolve(
        session_id="sess-live",
        call_id="call_ask_live",
        actor="dev-token",
        approved=True,
    )

    for _ in range(50):
        if any(
            isinstance(event, RuntimeToolPermissionRequest)
            and event.call_id == "call_ask_second"
            for event in events
        ):
            break
        await asyncio.sleep(0.01)
    assert any(
        isinstance(event, RuntimeToolPermissionRequest)
        and event.call_id == "call_ask_second"
        for event in events
    )
    assert permission_store.resolve(
        session_id="sess-live",
        call_id="call_ask_second",
        actor="dev-token",
        approved=True,
    )

    await asyncio.wait_for(task, timeout=1)

    # A proposal-only partial permission frontier cannot disable the tools
    # needed after the complete mixed proposal/read frontier.
    assert client.create_calls[1]["tool_choice"] is None
    assert handler_called is True
    assert second_handler_called is True
    assert followup_handler_called is True
    permission_requests = [
        event for event in events if isinstance(event, RuntimeToolPermissionRequest)
    ]
    permission_resolutions = [
        event for event in events if isinstance(event, RuntimeToolPermissionResolved)
    ]
    assert [event.call_id for event in permission_requests] == [
        "call_ask_live",
        "call_ask_second",
    ]
    assert [event.call_id for event in permission_resolutions] == [
        "call_ask_live",
        "call_ask_second",
    ]
    assert permission_resolutions[0] == RuntimeToolPermissionResolved(
        call_id="call_ask_live",
        tool_name="propose_transaction",
        decision="allow",
        reason="User approved the action.",
        matched_rule="user-decision",
    )
    assert {
        event.call_id for event in events if isinstance(event, RuntimeToolStart)
    } == {"call_ask_live", "call_ask_second", "call_followup_read"}
    assert {event.call_id for event in events if isinstance(event, RuntimeToolEnd)} == {
        "call_ask_live",
        "call_ask_second",
        "call_followup_read",
    }
    assert events[-2] == RuntimeTextDelta(text="Prepared the proposal.")
    assert events[-1] == RuntimeCompleted(
        response_id="resp_done_live",
        usage={
            "input_tokens": 22,
            "cached_input_tokens": 0,
            "output_tokens": 14,
            "reasoning_tokens": 0,
        },
    )
    assert [output["call_id"] for output in client.create_calls[1]["input"]] == [
        "call_ask_live",
        "call_ask_second",
        "call_followup_read",
    ]


@pytest.mark.asyncio
async def test_pending_question_defers_proposals() -> None:
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
        ToolRuntimeSpec,
        ToolSemanticsSpec,
    )
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeToolEnd,
        RuntimeToolPermissionRequest,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_proposal_1",
                    tool_name="propose_transaction",
                    arguments='{"amount":88.2}',
                ),
                ResponseToolCall(
                    call_id="call_ask_2",
                    tool_name="ask_user_question",
                    arguments=json.dumps(
                        {
                            "questions": [
                                {
                                    "header": "Account",
                                    "question": "Which account should record this?",
                                    "multiSelect": False,
                                    "options": [
                                        {"label": "Checking", "description": ""},
                                        {"label": "Credit", "description": ""},
                                    ],
                                }
                            ]
                        },
                        separators=(",", ":"),
                    ),
                ),
                ResponseCompleted(
                    response_id="resp_defer_ask_1",
                    usage={
                        "input_tokens": 12,
                        "output_tokens": 9,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()
    proposal_handler_called = False

    @_runtime_tool_handler
    async def propose_transaction(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal proposal_handler_called
        proposal_handler_called = True
        return {"summary": "Prepared proposal", "arguments": arguments}

    @_runtime_tool_handler
    async def ask_user_question(arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Asked user", "arguments": arguments}

    tool_defs = (
        ToolDef(
            name="propose_transaction",
            input_schema={
                "type": "object",
                "properties": {"amount": {"type": "number"}},
            },
            handler=propose_transaction,
            description_builder="Prepare a transaction proposal.",
            permissions=ToolPermissionSpec(check_permissions=lambda _ctx: "allow"),
            results=ToolResultSpec(model_view="interaction_ref"),
            catalog=ToolCatalogSpec(
                permission_class="write",
                resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
            ),
            runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
            display=ToolDisplaySpec(
                user_facing_name="Propose transaction",
                capability_kind="action",
                interaction_kind="proposal",
                result_surface="answer_body",
            ),
        ),
        ToolDef(
            name="ask_user_question",
            input_schema={
                "type": "object",
                "properties": {"questions": {"type": "array"}},
            },
            handler=ask_user_question,
            description_builder="Ask the user a follow-up question.",
            semantics=ToolSemanticsSpec(requires_user_interaction=True),
            display=ToolDisplaySpec(
                user_facing_name="Clarification",
                capability_kind="action",
                interaction_kind="question",
                result_surface="interaction",
            ),
        ),
    )
    registry = _tool_snapshot(
        {
            "propose_transaction": propose_transaction,
            "ask_user_question": ask_user_question,
        },
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(provider="xai", model="grok-test"),
    )

    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )

    stream = loop.run(
        model="grok-4.3-latest",
        input=[
            {"role": "user", "content": "Record the spend, ask if account is unclear"}
        ],
        metadata={
            "run_id": "run-defer-ask-1",
            "session_id": "sess-defer-ask-1",
            "actor": "dev-token",
            "provider": "xai",
            "original_query": "Record the spend, ask if account is unclear",
        },
    )
    non_reasoning_events = []
    try:
        async for event in stream:
            non_reasoning_events.append(event)
            if isinstance(event, RuntimeToolPermissionRequest):
                break
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(anext(stream), timeout=0.01)
    finally:
        await stream.aclose()

    assert proposal_handler_called is False
    assert type(non_reasoning_events[0]).__name__ == "RuntimeWorkUpdate"
    assert isinstance(non_reasoning_events[1], RuntimeToolStart)
    assert non_reasoning_events[1].call_id == "call_proposal_1"
    assert isinstance(non_reasoning_events[2], RuntimeToolEnd)
    assert non_reasoning_events[2].call_id == "call_proposal_1"
    assert non_reasoning_events[2].output == {
        "kind": "tool_deferred",
        "status": "not_executed",
        "tool_name": "propose_transaction",
        "reason": "requires_clarification",
        "summary": (
            "propose_transaction was deferred until the requested "
            "clarification is answered."
        ),
    }
    permission_event = non_reasoning_events[3]
    assert isinstance(permission_event, RuntimeToolPermissionRequest)
    assert permission_event.call_id == "call_ask_2"
    assert permission_event.tool_name == "ask_user_question"
    assert permission_event.arguments["request_id"] == "call_ask_2"
    assert permission_event.arguments["questions"] == [
        {
            "question_id": "question_31371caa14e694deee056216",
            "header": "Account",
            "question": "Which account should record this?",
            "multiSelect": False,
            "options": [
                {"label": "Checking", "description": ""},
                {"label": "Credit", "description": ""},
            ],
        }
    ]
    assert permission_event.reason == (
        "This tool requires explicit user interaction before it can run."
    )
    assert permission_event.matched_rule == "requires-user-interaction"
    assert len(non_reasoning_events) == 4
    pending = permission_store.get(
        session_id="sess-defer-ask-1",
        call_id="call_ask_2",
        actor="dev-token",
    )
    assert pending.effective_tool_name == "ask_user_question"
    assert [output["call_id"] for output in pending.prepared_outputs] == [
        "call_proposal_1"
    ]
    assert json.loads(pending.prepared_outputs[0]["output"])["kind"] == (
        "tool_deferred"
    )
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-defer-ask-1",
            call_id="call_proposal_1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_invalid_question_becomes_tool_error() -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
    from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_ask_invalid_1",
                    tool_name="ask_user_question",
                    arguments=json.dumps(
                        {
                            "questions": [
                                {
                                    "header": "支付账户",
                                    "question": (
                                        "这些收入(16600、16200)都是汇丰 One 吗?"
                                    ),
                                    "multiSelect": False,
                                    "options": [
                                        {
                                            "label": "是, 都是汇丰 One",
                                            "description": "两笔都入账到同一账户",
                                        },
                                        {
                                            "label": "是, 都是汇丰 One",
                                            "description": "至少有一笔不同",
                                        },
                                    ],
                                }
                            ]
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                ),
                ResponseCompleted(
                    response_id="resp_invalid_ask_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
            [
                *assistant_message_events(
                    "Need separate clarification questions for each transaction."
                ),
                ResponseCompleted(
                    response_id="resp_invalid_ask_2",
                    usage={
                        "input_tokens": 5,
                        "output_tokens": 7,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
        ]
    )
    permission_store = InMemoryToolPermissionStore()

    @_runtime_tool_handler
    async def ask_user_question(arguments: dict[str, object]) -> dict[str, object]:
        return {"arguments": arguments}

    tool_defs = (
        ToolDef(
            name="ask_user_question",
            input_schema={"type": "object", "properties": {}},
            handler=ask_user_question,
            description_builder="Ask the user to clarify a bookkeeping ambiguity.",
            semantics=ToolSemanticsSpec(requires_user_interaction=True),
        ),
    )
    registry = _tool_snapshot(
        {"ask_user_question": ask_user_question},
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(provider="xai", model="grok-test"),
    )

    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[
                {
                    "role": "user",
                    "content": "记账: 3 月 31 日收入 16600, 今天收入 16200",
                }
            ],
            metadata={
                "session_id": "sess-1",
                "actor": "dev-token",
                "provider": "xai",
            },
        )
    ]
    non_reasoning_events = events

    assert [type(event).__name__ for event in non_reasoning_events] == [
        "RuntimeWorkUpdate",
        "RuntimeToolStart",
        "RuntimeToolEnd",
        "RuntimeAssistantMessageStart",
        "RuntimeAssistantMessageDelta",
        "RuntimeTextDelta",
        "RuntimeCompleted",
    ]
    assert non_reasoning_events[1] == RuntimeToolStart(
        call_id="call_ask_invalid_1",
        tool_name="ask_user_question",
        is_native=False,
        arguments={
            "questions": [
                {
                    "header": "支付账户",
                    "question": "这些收入(16600、16200)都是汇丰 One 吗?",
                    "multiSelect": False,
                    "options": [
                        {
                            "label": "是, 都是汇丰 One",
                            "description": "两笔都入账到同一账户",
                        },
                        {
                            "label": "是, 都是汇丰 One",
                            "description": "至少有一笔不同",
                        },
                    ],
                }
            ]
        },
    )
    assert isinstance(non_reasoning_events[2], RuntimeToolEnd)
    assert non_reasoning_events[2].tool_name == "ask_user_question"
    assert non_reasoning_events[2].output["kind"] == "tool_error"
    assert non_reasoning_events[2].output["error_code"] == "tool_input_contract_invalid"
    assert non_reasoning_events[2].outcome.handler_executed is False
    assert "Option labels must be unique" in non_reasoning_events[2].output["summary"]
    assert non_reasoning_events[5] == RuntimeTextDelta(
        text="Need separate clarification questions for each transaction."
    )
    assert non_reasoning_events[6] == RuntimeCompleted(
        response_id="resp_invalid_ask_2",
        usage={
            "input_tokens": 15,
            "cached_input_tokens": 0,
            "output_tokens": 15,
            "reasoning_tokens": 0,
        },
    )
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-1",
            call_id="call_ask_invalid_1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_large_tool_output_keeps_live_output_and_uses_persisted_model_reference(
    tmp_path: Path,
) -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_heavy_1",
                    tool_name="financial_health",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp_heavy_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
            [
                *assistant_message_events("Referenced heavy result."),
                ResponseCompleted(
                    response_id="resp_heavy_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def financial_health(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": "Heavy ledger export",
            "metrics": {
                "runway_months": 7.5,
                "avg_burn": 12_500,
            },
            "rows": [
                {"month": f"2026-{index:02d}", "net_cash_flow": -18_000 - index}
                for index in range(1, 24)
            ],
        }

    tool_defs = (
        ToolDef(
            name="financial_health",
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            handler=financial_health,
            description_builder="Run deep financial scan.",
            results=ToolResultSpec(
                persist_above_chars=120,
                fetch_tool_name="tool_result_fetch",
            ),
        ),
    )
    registry = _tool_snapshot(
        {"financial_health": financial_health},
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(provider="xai", model="grok-test"),
    )
    result_store = FileToolResultStore(base_dir=tmp_path)
    runtime_state = ToolRuntimeState()
    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_result_store=result_store,
        tool_runtime_state=runtime_state,
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Review financial health"}],
            metadata={"session_id": "sess-1"},
        )
    ]
    non_reasoning_events = events

    assert type(non_reasoning_events[0]).__name__ == "RuntimeWorkUpdate"
    assert non_reasoning_events[1] == RuntimeToolStart(
        call_id="call_heavy_1",
        tool_name="financial_health",
        is_native=False,
    )
    assert isinstance(non_reasoning_events[2], RuntimeToolEnd)
    assert non_reasoning_events[2].tool_name == "financial_health"
    assert non_reasoning_events[2].output["summary"] == "Heavy ledger export"
    assert len(non_reasoning_events[2].output["rows"]) == 23
    assert non_reasoning_events[5] == RuntimeTextDelta(text="Referenced heavy result.")
    assert non_reasoning_events[6] == RuntimeCompleted(
        response_id="resp_heavy_2",
        usage={
            "input_tokens": 14,
            "cached_input_tokens": 0,
            "output_tokens": 14,
            "reasoning_tokens": 0,
        },
    )

    persisted = runtime_state.reference_for_call("call_heavy_1")
    assert persisted is not None
    assert (
        result_store.fetch(
            session_id="sess-1",
            reference_id=persisted.reference_id,
            view="full",
            select_path="metrics.runway_months",
        )["value"]
        == 7.5
    )
    assert client.create_calls[1]["previous_response_id"] == "resp_heavy_1"
    provider_output = json.loads(client.create_calls[1]["input"][0]["output"])
    assert provider_output["kind"] == "tool_result_reference"
    assert provider_output["tool_name"] == "financial_health"
    assert provider_output["fetch_tool"] == "tool_result_fetch"
    assert provider_output["reference_id"] == persisted.reference_id
    assert provider_output["preview"] == {
        "summary": "Heavy ledger export",
        "key_metrics": {
            "metrics.runway_months": 7.5,
            "metrics.avg_burn": 12_500,
            "rows.length": 23,
        },
    }


@pytest.mark.asyncio
async def test_model_tool_loop_handles_tool_result_fetch_calls(
    tmp_path: Path,
) -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolResultSpec
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolEnd,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_fetch_1",
                    tool_name="tool_result_fetch",
                    arguments='{"reference_id":"tr_fetch_1","view":"full","select_path":"metrics.change"}',
                ),
                ResponseCompleted(
                    response_id="resp_fetch_1",
                    usage={
                        "input_tokens": 6,
                        "output_tokens": 5,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
            [
                *assistant_message_events("Fetched persisted result."),
                ResponseCompleted(
                    response_id="resp_fetch_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 7,
                        "reasoning_tokens": 0,
                    },
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _placeholder_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {"arguments": arguments}

    tool_defs = (
        ToolDef(name="market_quote", handler=_placeholder_handler, input_schema={"type": "object"}),
        ToolDef(
            name="tool_result_fetch",
            input_schema={
                "type": "object",
                "properties": {
                    "reference_id": {"type": "string"},
                    "view": {"type": "string"},
                    "select_path": {"type": "string"},
                },
                "required": ["reference_id"],
                "additionalProperties": False,
            },
            handler=_placeholder_handler,
            description_builder="Fetch a persisted tool result reference.",
            results=ToolResultSpec(
                never_persist=True,
                persist_above_chars=None,
                fetch_tool_name=None,
            ),
        ),
    )
    registry = _tool_snapshot(
        {"tool_result_fetch": _placeholder_handler},
        tool_defs=tool_defs,
        request=build_vestry_loop_tool_pool_request(provider="xai", model="grok-test"),
    )
    result_store = FileToolResultStore(base_dir=tmp_path)
    result_store.persist(
        session_id="sess-1",
        call_id="call_heavy_1",
        tool_name="market_quote",
        output={
            "summary": "Market report",
            "metrics": {"change": 7.5},
        },
        summary="Market report",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
        reference_id="tr_fetch_1",
    )
    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_result_store=result_store,
        tool_runtime_state=ToolRuntimeState(),
    )

    events = [
        event
        async for event in loop.run(
            model="grok-4.3-latest",
            input=[{"role": "user", "content": "Fetch that persisted result"}],
            metadata={"session_id": "sess-1"},
        )
    ]
    non_reasoning_events = events

    assert type(non_reasoning_events[0]).__name__ == "RuntimeWorkUpdate"
    assert non_reasoning_events[1] == RuntimeToolStart(
        call_id="call_fetch_1",
        tool_name="tool_result_fetch",
        is_native=False,
        arguments={
            "reference_id": "tr_fetch_1",
            "view": "full",
            "select_path": "metrics.change",
        },
    )
    assert isinstance(non_reasoning_events[2], RuntimeToolEnd)
    assert non_reasoning_events[2].output == {
        "kind": "tool_result_fetch_result",
        "reference_id": "tr_fetch_1",
        "tool_name": "market_quote",
        "view": "full",
        "selected_path": "metrics.change",
        "value": 7.5,
    }
    assert non_reasoning_events[5] == RuntimeTextDelta(text="Fetched persisted result.")
    assert non_reasoning_events[6] == RuntimeCompleted(
        response_id="resp_fetch_2",
        usage={
            "input_tokens": 10,
            "cached_input_tokens": 0,
            "output_tokens": 12,
            "reasoning_tokens": 0,
        },
    )
    assert client.create_calls[1]["input"] == [
        {
            "type": "function_call_output",
            "call_id": "call_fetch_1",
            "output": json.dumps(
                non_reasoning_events[2].output,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]


@pytest.mark.asyncio
async def test_tool_result_fetch_unknown_id_returns_session_scoped_repair(tmp_path):
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.model_loop import ModelToolLoop

    store = FileToolResultStore(base_dir=tmp_path)
    state = ToolRuntimeState()
    for session in ("active", "other"):
        ref = store.persist(
            session_id=session,
            call_id=session,
            tool_name="read",
            output={"value": 1},
            summary="Read",
            reference_kind="json_ref",
            fetch_tool_name="tool_result_fetch",
        )
        state.record_reference(
            call_id=session,
            tool_name="read",
            original_char_count=30,
            model_char_count=10,
            reference=ref,
            replacement_reason="truncated",
        )
    loop = ModelToolLoop(
        client=_FakeResponsesClient(streams=[]),
        tool_registry=_tool_snapshot({"read": lambda _: None}),
        tool_result_store=store,
        tool_runtime_state=state,
    )
    outcome = await loop._execute_tool_result_fetch(
        {"reference_id": "tr_17733"}, metadata={"session_id": "active"}
    )
    payload = outcome.public_payload()
    assert payload["response_action"] == "repair_call"
    assert payload["recent_references"] == [
        {"reference_id": state.tool_result_refs[0].reference_id, "tool_name": "read"}
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "producer",
    [
        "vql_query",
        "vql_write",
        "vql_propose",
        "transaction.classification",
        "financial_health",
    ],
)
async def test_agent_cannot_reopen_ledger_json_from_a_previous_session_version(
    tmp_path, producer
):
    from tests.test_tools_registry_golden import _build_registry
    from vestry.orchestrator.tool_result_store import FileToolResultStore
    from vestry.runtime.loop.model_loop import ModelToolLoop

    store = FileToolResultStore(base_dir=tmp_path)
    ref = store.persist(
        session_id="session",
        call_id="old-call",
        tool_name=producer,
        output={"amount": "private-value"},
        summary="Old receipt",
        reference_kind="json_ref",
        fetch_tool_name="tool_result_fetch",
    )
    loop = ModelToolLoop(
        client=_FakeResponsesClient(streams=[]),
        tool_registry=_build_registry(),
        tool_result_store=store,
    )
    output = await loop._execute_tool_result_fetch(
        {"reference_id": ref.reference_id, "select_path": "amount"},
        metadata={"session_id": "session"},
    )
    assert output["error"] and "vql_query" in output["summary"]
    assert "private-value" not in str(output)


@pytest.mark.asyncio
async def test_tool_result_fetch_rejects_evidence_ref_with_native_result_guidance() -> (
    None
):
    from vestry.runtime.loop.model_loop import ModelToolLoop

    output = await ModelToolLoop(
        client=_FakeResponsesClient(streams=[]),
    )._execute_tool_result_fetch(
        {"reference_id": "v17", "view": "full"},
        metadata={"session_id": "sess-1"},
    )

    assert output["error_code"] == "evidence_ref_is_not_tool_result_reference"
    assert "VQL result references" in output["summary"]
    assert "scoped query" in output["summary"]


@pytest.mark.asyncio
async def test_accepted_steer_after_proposal_can_execute_another_proposal() -> None:
    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta
    from vestry.runtime.loop.models import PendingTurnInput

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id=f"call-{index}",
                    tool_name="propose_transaction",
                    arguments=json.dumps({"amount": amount}),
                ),
                ResponseCompleted(response_id=f"resp-{index}", usage={}),
            ]
            for index, amount in enumerate((190, 184))
        ]
        + [
            [
                *assistant_message_events("[proposal:grp-2]", phase="final_answer"),
                ResponseCompleted(response_id="resp-steered-answer", usage={}),
            ]
        ]
    )
    proposed_amounts = []

    @_runtime_tool_handler
    async def propose(arguments):
        proposed_amounts.append(arguments["amount"])
        group_id = f"grp-{len(proposed_amounts)}"
        return {
            "summary": "Proposal awaiting approval",
            "proposal_group": {"group_id": group_id, "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": group_id},
            "answer_token": f"[proposal:{group_id}]",
        }

    definition = ToolDef(
        name="propose_transaction",
        input_schema={"type": "object", "properties": {"amount": {"type": "number"}}},
        handler=propose,
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        description_builder="Prepare a transaction proposal.",
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
        ),
        results=ToolResultSpec(never_persist=True, model_view="interaction_ref"),
        display=ToolDisplaySpec(
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
        ),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
    )
    pending = [
        PendingTurnInput(
            client_user_message_id="lunch-followup",
            input=({"type": "text", "text": "再记午餐 184"},),
        )
    ]

    async def drain():
        return (pending.pop(),) if pending else ()

    checkpoints = []

    async def commit(frontier):
        checkpoints.append(frontier)

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot(
                {definition.name: propose}, tool_defs=(definition,)
            ),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "晚餐 190"}],
            metadata={"run_id": "steered-proposals"},
            pending_input_source=drain,
            frontier_checkpoint_sink=commit,
        )
    ]

    assert proposed_amounts == [190, 184]
    assert client.create_calls[1]["tool_choice"] is None
    assert client.create_calls[1]["input"][-1]["content"] == "再记午餐 184"
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "[proposal:grp-2]"
    ]
    assert len(checkpoints) == 3
    assert checkpoints[-1].previous_response_id == "resp-steered-answer"
    for checkpoint in checkpoints:
        assert "proposal_text_only_closeout" not in checkpoint.loop_state.to_payload()


@pytest.mark.asyncio
async def test_provider_turn_budget_has_no_tool_free_synthesis_grace() -> None:
    from vestry.runtime.loop.model_loop import (
        LoopProgressPolicy,
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        [
            [ResponseCompleted(response_id="empty", usage={})],
            [
                *assistant_message_events("Claimed completion."),
                ResponseCompleted(response_id="grace", usage={}),
            ],
        ]
    )
    events = []
    checkpoints = []

    async def checkpoint(frontier):
        checkpoints.append(frontier)

    with pytest.raises(RuntimeError, match="provider turn budget"):
        async for event in ModelToolLoop(
            client=client,
            progress_policy=LoopProgressPolicy(max_provider_turns=1),
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Prepare the transaction."}],
            frontier_checkpoint_sink=checkpoint,
        ):
            events.append(event)
    assert len(client.create_calls) == 1
    assert len(checkpoints) == 1
    assert checkpoints[0].loop_state.turn_index == 1
    assert not any(
        isinstance(event, RuntimeCompleted | RuntimeTextDelta) for event in events
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ("final", "function", "native_search"))
async def test_provisional_text_reaches_consumer_before_turn_shape_is_known(
    shape: str,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    release = asyncio.Event()
    received = asyncio.Event()
    handler_calls = 0

    @_runtime_tool_handler
    async def read(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal handler_calls
        handler_calls += 1
        return {"summary": "Evidence read"}

    class GatedClient:
        calls = 0

        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            self.calls += 1
            call = self.calls

            async def generate() -> AsyncGenerator[object, None]:
                if call == 1:
                    yield ResponseAssistantMessageStart("pending", None, 0)
                    yield ResponseAssistantMessageDelta(
                        "pending", None, "Live prose.", 0
                    )
                    await release.wait()
                    yield ResponseAssistantMessageDone(
                        "pending", None, "Live prose.", 0
                    )
                    if shape == "function":
                        yield ResponseToolCall(
                            call_id="read", tool_name="read_data", arguments="{}"
                        )
                    elif shape == "native_search":
                        yield ResponseWebSearchActivity(
                            item_id="search", status="started", output_index=1
                        )
                        yield ResponseWebSearchActivity(
                            item_id="search", status="completed", output_index=1
                        )
                        for event in assistant_message_events(
                            "Search answer.", item_id="answer", output_index=2
                        ):
                            yield event
                else:
                    for event in assistant_message_events(
                        "Tool answer.", item_id="answer"
                    ):
                        yield event
                yield ResponseCompleted(response_id=f"response-{call}", usage={})

            return generate()

    events: list[object] = []

    async def collect() -> None:
        async for event in ModelToolLoop(
            client=GatedClient(),
            tool_registry=_tool_snapshot(
                {"read_data": read}, include_native_web_search=True
            ),
        ).run(model="test-model", input=[{"role": "user", "content": "Answer."}]):
            events.append(event)
            if isinstance(event, RuntimeAssistantMessageDelta):
                received.set()

    task = asyncio.create_task(collect())
    try:
        await asyncio.wait_for(received.wait(), timeout=1)
        assert [
            event.phase
            for event in events
            if isinstance(event, RuntimeAssistantMessageStart)
        ] == [None]
        assert [
            event.text
            for event in events
            if isinstance(event, RuntimeAssistantMessageDelta)
        ] == ["Live prose."]
        assert not any(
            isinstance(
                event, RuntimeTextDelta | RuntimeCompleted | RuntimeAssistantMessage
            )
            for event in events
        )
        assert handler_calls == 0
    finally:
        release.set()
        await asyncio.wait_for(task, timeout=1)
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert completed.final_response_identity["item_id"] == (
        "pending" if shape == "final" else "answer"
    )
    assert completed.final_response_identity["phase"] == "final_answer"
    assert [
        (event.item_id, event.phase, event.text)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == ([] if shape == "final" else [("pending", "commentary", "Live prose.")])
    assert handler_calls == (1 if shape == "function" else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", (None, "final_answer", "commentary"))
@pytest.mark.parametrize("structured", (False, True))
@pytest.mark.parametrize(
    "artifact",
    (
        "<\uff5c\uff5cDSML\uff5c\uff5ctool_calls>hidden",
        "</\uff5cDSML\uff5cparameter></\uff5cDSML\uff5cinvoke></\uff5cDSML\uff5ccalls>",
        "</\uff5c\uff5cDSML\uff5c\uff5cparameter></\uff5c\uff5cDSML\uff5c\uff5cinvoke></\uff5c\uff5cDSML\uff5c\uff5ccalls>",
        "<original_code_end> <commit_begin> .\n@@ -1,4 +1,4 @@ "
        "-You are Vestry Strategist, the user's personal wealth adviser. "
        "Help them make financial decisions that support the life they want to lead."
        "\n## Work",
        "<commit_begin>\n@@ -1,4 +1,4 @@ hidden",
    ),
)
async def test_deepseek_control_marker_after_live_prose_is_not_published(
    phase: str | None,
    structured: bool,
    artifact: str,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import ModelAnswer

    @_runtime_tool_handler
    async def unused(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("text control artifacts must never execute")

    chunks = ("Normal prose. ", *artifact)
    if structured:
        chunks = tuple(json.dumps({"markdown": "Normal prose. " + artifact}))
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(
                    *chunks,
                    phase=phase,
                    item_id="bad",
                ),
                ResponseCompleted(response_id="bad", usage={}),
            ],
            [
                *assistant_message_events("Clean answer.", item_id="clean"),
                ResponseCompleted(response_id="clean", usage={}),
            ],
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({"read_data": unused})
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Answer."}],
            metadata={"provider": "deepseek"},
            text=ModelAnswer.response_format() if structured else None,
        )
    ]
    bad_deltas = [
        event.text
        for event in events
        if isinstance(event, RuntimeAssistantMessageDelta) and event.item_id == "bad"
    ]
    # Coalescing may deliver the marker and all preceding prose atomically.
    assert "Normal prose. ".startswith("".join(bad_deltas))
    started = any(
        isinstance(event, RuntimeAssistantMessageStart) and event.item_id == "bad"
        for event in events
    )
    assert [
        (event.item_id, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == ([("bad", "retracted")] if started else [])
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Clean answer."
    ]


@pytest.mark.asyncio
async def test_divergent_provisional_completion_retracts_live_text() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeCompleted,
    )

    @_runtime_tool_handler
    async def unused(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("no tool expected")

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart("pending", None, 0),
                ResponseAssistantMessageDelta("pending", None, "Live text.", 0),
                ResponseAssistantMessageDone("pending", None, "Different text.", 0),
                ResponseCompleted(response_id="bad", usage={}),
            ]
        ]
    )
    events = []
    with pytest.raises(RuntimeError, match="diverged"):
        async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({"read_data": unused})
        ).run(model="test-model", input=[{"role": "user", "content": "Answer."}]):
            events.append(event)
    assert [
        (event.item_id, event.phase, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [("pending", None, "retracted")]
    assert not any(isinstance(event, RuntimeCompleted) for event in events)


@pytest.mark.asyncio
async def test_multiple_unresolved_items_retract_all_without_committing_final() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    @_runtime_tool_handler
    async def unused(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("no tool expected")

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("First draft.", item_id="first"),
                *assistant_message_events("Second draft.", item_id="second"),
                ResponseCompleted(response_id="bad", usage={}),
            ]
        ]
    )
    events = []
    with pytest.raises(RuntimeError, match="multiple final assistant items"):
        async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({"read_data": unused})
        ).run(model="test-model", input=[{"role": "user", "content": "Answer."}]):
            events.append(event)
    assert [
        (event.item_id, event.status)
        for event in events
        if isinstance(event, RuntimeAssistantMessage)
    ] == [("first", "retracted"), ("second", "retracted")]
    assert not any(
        isinstance(event, RuntimeCompleted | RuntimeTextDelta) for event in events
    )


@pytest.mark.asyncio
async def test_commentary_resolution_preserves_withheld_literal_suffix() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
    )

    @_runtime_tool_handler
    async def read(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Ready"}

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageStart("pending", None, 0),
                ResponseAssistantMessageDelta("pending", None, "Literal <", 0),
                ResponseToolCall(call_id="read", tool_name="read_data", arguments="{}"),
                ResponseCompleted(response_id="tool", usage={}),
            ],
            [
                *assistant_message_events("Final answer.", item_id="answer"),
                ResponseCompleted(response_id="final", usage={}),
            ],
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({"read_data": read})
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Answer."}],
            metadata={"provider": "deepseek"},
        )
    ]
    assert [
        (event.text, event.phase)
        for event in events
        if isinstance(event, RuntimeAssistantMessageDelta)
        and event.item_id == "pending"
    ] == [("Literal ", None)]
    assert [
        (event.text, event.phase)
        for event in events
        if isinstance(event, RuntimeAssistantMessage) and event.item_id == "pending"
    ] == [("Literal <", "commentary")]


@pytest.mark.asyncio
async def test_continuation_wire_preserves_handles_without_exporting_rows():
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine

    runtime = NativeRuntime(engine(n=1)[0])
    result = await runtime.query(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )

    def payload(message):
        return json.loads(message["output"])

    from vestry.infrastructure.clients.deepseek_responses import _continuation_state
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(call_id="first", tool_name="read", arguments="{}"),
                ResponseCompleted(response_id="r1", usage={}),
            ],
            [
                ResponseToolCall(call_id="second", tool_name="read", arguments="{}"),
                ResponseCompleted(response_id="r2", usage={}),
            ],
            [
                *assistant_message_events("Complete."),
                ResponseCompleted(response_id="r3", usage={}),
            ],
        ]
    )

    @_runtime_tool_handler
    async def read(_arguments):
        return result.receipt["result"]

    async for _ in ModelToolLoop(
        client=client, tool_registry=_tool_snapshot({"read": read})
    ).run(
        model="deepseek-flash",
        input=[{"role": "user", "content": "Analyze"}],
        metadata={"provider": "deepseek", "run_id": "context-dictionary"},
        reasoning={"effort": "high"},
    ):
        pass
    first = client.create_calls[1]["input"]
    second = client.create_calls[2]["input"]
    assert "rows" not in next(iter(payload(first[0])["items"].values()))
    assert "rows" not in next(iter(payload(second[0])["items"].values()))
    # Exercise the actual continuation assembler, not just the projection helper.
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient

    transport = DeepSeekResponsesClient(api_key="test")
    state = _continuation_state(
        request_input=first, response_output=[], instructions=None
    )
    wire, _ = transport._turn_input(
        input_payload=second,
        previous_response_id="r2",
        continuation_state=state,
        instructions=None,
    )
    assert all("rows" not in next(iter(payload(m)["items"].values())) for m in wire)
    assert {next(iter(payload(m)["items"].values()))["result_id"] for m in wire} == {
        returned_item(result, "records")["result_id"]
    }
    assert all(call["reasoning"] == {"effort": "high"} for call in client.create_calls)


@pytest.mark.asyncio
async def test_native_tables_cross_repeated_frontiers_without_rewriting_evidence():
    from copy import deepcopy

    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    runtime = NativeRuntime(engine(n=4)[0])
    result = await runtime.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "outputs": ["tx"],
        }
    )
    snapshot, output = runtime.run.freeze(), result.receipt["result"]
    before = deepcopy(output)
    calls = []

    @_runtime_tool_handler
    async def read(_arguments):
        calls.append(True)
        return output

    client = _FakeResponsesClient(
        streams=[
            *[
                [
                    ResponseToolCall(
                        call_id=f"read-{i}", tool_name="read", arguments="{}"
                    ),
                    ResponseCompleted(response_id=f"r-{i}", usage={}),
                ]
                for i in range(4)
            ],
            [
                *assistant_message_events("Complete."),
                ResponseCompleted(response_id="final", usage={}),
            ],
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"read": read}),
            attribution_snapshot_provider=lambda: snapshot,
        ).run(
            model="test",
            input=[{"role": "user", "content": "Read"}],
            metadata={"run_id": "native-results"},
        )
    ]
    assert len(calls) == 4
    assert any(isinstance(event, RuntimeCompleted) for event in events)
    assert output == before
    root = runtime.run.reference_index().evidence_for_reference(
        next(iter(output["items"].values()))["ref"]
    )
    assert (
        root.metadata["vql_result"]["presentation_id"]
        == next(iter(output["items"].values()))["result_id"]
    )
    wire = [
        message
        for call in client.create_calls
        for message in call["input"]
        if message.get("type") == "function_call_output"
    ]
    assert all("evidence:" not in message["output"] for message in wire)


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["success", "failure", "cancel"])
async def test_item_done_read_overlaps_provider_and_has_run_owned_cleanup(finish):
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd

    started = asyncio.Event()
    released = asyncio.Event()
    stopped = asyncio.Event()
    calls = 0
    checkpoints = []
    events = []

    @_runtime_tool_handler
    async def read(_arguments):
        nonlocal calls
        calls += 1
        started.set()
        try:
            await released.wait()
            return {"summary": "observation"}
        finally:
            stopped.set()

    class Client:
        requests = 0

        async def create(self, **kwargs):
            self.requests += 1
            request = self.requests

            async def stream():
                if request == 1:
                    yield ResponseToolCall(
                        call_id="read", tool_name="read", arguments="{}"
                    )
                    # Deadlocks if shared loop still waits for response completion.
                    await asyncio.wait_for(started.wait(), timeout=1)
                    if finish == "cancel":
                        await asyncio.Event().wait()
                    if finish == "failure":
                        raise RuntimeError("provider lost after item_done")
                    released.set()
                    yield ResponseCompleted(response_id="read-response", usage={})
                else:
                    assert (
                        json.loads(kwargs["input"][0]["output"])["summary"]
                        == "observation"
                    )
                    for event in assistant_message_events("Done"):
                        yield event
                    yield ResponseCompleted(response_id="final", usage={})

            return stream()

    async def checkpoint(state):
        checkpoints.append(state)

    async def consume():
        async for event in ModelToolLoop(
            client=Client(), tool_registry=_tool_snapshot({"read": read})
        ).run(model="test", input="read", frontier_checkpoint_sink=checkpoint):
            events.append(event)

    task = asyncio.create_task(consume())
    await asyncio.wait_for(started.wait(), 1)
    if finish == "cancel":
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    elif finish == "failure":
        with pytest.raises(RuntimeError, match="provider lost"):
            await task
    else:
        await asyncio.wait_for(task, 1)
    assert calls == 1
    assert stopped.is_set()
    if finish == "success":
        assert sum(isinstance(event, RuntimeToolEnd) for event in events) == 1
        assert checkpoints
    else:
        assert not any(isinstance(event, RuntimeToolEnd) for event in events)
        assert checkpoints == []


@pytest.mark.asyncio
async def test_native_items_keep_exact_provider_order_and_final_identity():
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted
    from vestry.runtime.loop_state import ResponsesLoopState
    from vestry.runtime.transcript_items import provider_input_from_response_items

    native = (
        {"type": "reasoning", "id": "rs", "encrypted_content": "opaque", "summary": []},
        {
            "type": "message",
            "id": "note",
            "role": "assistant",
            "status": "completed",
            "phase": "commentary",
            "content": [{"type": "output_text", "text": "Checking", "annotations": []}],
        },
        {
            "type": "function_call",
            "id": "fc",
            "call_id": "call",
            "name": "read",
            "arguments": "{}",
            "status": "completed",
        },
    )
    final = {
        "type": "message",
        "id": "answer",
        "role": "assistant",
        "status": "completed",
        "phase": "final_answer",
        "content": [{"type": "output_text", "text": "Done", "annotations": []}],
    }

    @_runtime_tool_handler
    async def read(_arguments):
        return {"summary": "read"}

    client = _FakeResponsesClient(
        [
            [
                ResponseAssistantMessageDone("note", "commentary", "Checking", 1),
                ResponseToolCall(
                    call_id="call",
                    tool_name="read",
                    arguments="{}",
                    item_id="fc",
                    output_index=2,
                ),
                ResponseCompleted(
                    response_id="first", usage={}, provider_output=native
                ),
            ],
            [
                ResponseAssistantMessageDone("answer", "final_answer", "Done", 0),
                ResponseCompleted(
                    response_id="last", usage={}, provider_output=(final,)
                ),
            ],
        ]
    )
    events = [
        e
        async for e in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({"read": read})
        ).run(
            model="gpt-test",
            input="Read",
            metadata={"provider": "openai"},
        )
    ]
    terminal = next(e for e in events if isinstance(e, RuntimeCompleted))
    state = ResponsesLoopState.create(response_items=terminal.response_items)
    restored = ResponsesLoopState.from_payload(state.to_payload())
    projected = provider_input_from_response_items(
        restored.response_items, provider="openai"
    )
    assert projected[:3] == list(native)
    assert projected[3]["type"] == "function_call_output"
    assert terminal.final_response_identity["provider_item"] == final
    assert terminal.final_response_identity["native_provider"] == "openai"
    switched = provider_input_from_response_items(
        restored.response_items, provider="deepseek"
    )
    assert not any(item["type"] == "reasoning" for item in switched if "type" in item)
    assert "encrypted_content" not in repr(switched)


@pytest.mark.asyncio
@pytest.mark.parametrize("stale_notification", [False, True])
async def test_steer_preempts_waiting_sampling_and_keeps_one_turn(stale_notification):
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import (
        PendingTurnInput,
        SignalledPendingTurnInputSource,
    )

    entered = asyncio.Event()
    cancelled = asyncio.Event()
    activity = asyncio.Event()
    empty_drained = asyncio.Event()
    if stale_notification:
        activity.set()
    pending = []
    calls = []

    class Client:
        async def create(self, **kwargs):
            calls.append(kwargs)

            async def stream():
                if len(calls) == 1:
                    entered.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        cancelled.set()
                for event in assistant_message_events("steered answer"):
                    yield event
                yield ResponseCompleted(response_id="after-steer", usage={})

            return stream()

    async def drain():
        values = tuple(pending)
        if not values:
            empty_drained.set()
        pending.clear()
        return values

    async def run():
        return [
            event
            async for event in ModelToolLoop(client=Client()).run(
                model="test",
                input=[{"role": "user", "content": "original"}],
                metadata={"run_id": "same-run"},
                pending_input_source=SignalledPendingTurnInputSource(drain, activity),
            )
        ]

    task = asyncio.create_task(run())
    try:
        await asyncio.wait_for(entered.wait(), 1)
        if stale_notification:
            await asyncio.wait_for(empty_drained.wait(), 1)
            assert not cancelled.is_set()
            assert len(calls) == 1
        pending.append(
            PendingTurnInput(
                client_user_message_id="steer-1",
                input=({"type": "text", "text": "amend"},),
            )
        )
        activity.set()
        events = await asyncio.wait_for(task, 2)
        assert cancelled.is_set()
        assert len(calls) == 2
        assert calls[1]["input"][-1]["content"] == "amend"
        assert [
            event.text for event in events if isinstance(event, RuntimeTextDelta)
        ] == ["steered answer"]
        completed = [event for event in events if isinstance(event, RuntimeCompleted)]
        assert len(completed) == 1
        assert (
            sum(
                getattr(item, "client_user_message_id", None) == "steer-1"
                for item in completed[0].response_items
            )
            == 1
        )
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_final_frontier_resumes_late_steer_without_reexecuting_tools():
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta
    from vestry.runtime.loop.models import PendingTurnInput

    runs = []

    @_runtime_tool_handler
    async def lookup(_arguments):
        runs.append("lookup")
        return {"ok": True}

    client = _FakeResponsesClient(
        [
            [
                ResponseToolCall(call_id="once", tool_name="lookup", arguments="{}"),
                ResponseCompleted(response_id="tool-response", usage={}),
            ],
            [
                *assistant_message_events("first answer"),
                ResponseCompleted(response_id="first-final", usage={}),
            ],
            [
                *assistant_message_events("amended answer"),
                ResponseCompleted(response_id="second-final", usage={}),
            ],
        ]
    )
    pending = []
    checkpoints = []

    async def drain():
        values = tuple(pending)
        pending.clear()
        return values

    async def save(state):
        checkpoints.append(state)

    snapshot = _tool_snapshot({"lookup": lookup})
    _ = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=snapshot).run(
            model="test",
            input=[{"role": "user", "content": "lookup"}],
            pending_input_source=drain,
            frontier_checkpoint_sink=save,
        )
    ]
    frontier = checkpoints[-1]
    assert frontier.previous_response_id == "first-final"
    pending.append(
        PendingTurnInput(
            client_user_message_id="late",
            input=({"type": "text", "text": "late amendment"},),
        )
    )
    events = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=snapshot).run(
            model="test",
            input=frontier.next_input,
            previous_response_id=frontier.previous_response_id,
            resume_state=frontier.loop_state.to_payload(),
            pending_input_source=drain,
            frontier_checkpoint_sink=save,
        )
    ]
    assert runs == ["lookup"]
    assert client.create_calls[-1]["input"][-1]["content"] == "late amendment"
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "amended answer"
    ]


@pytest.mark.asyncio
async def test_stream_failure_after_provisional_tool_call_retries_before_write():
    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolPermissionSpec,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop, ProviderRetryPolicy

    runs = []

    @_runtime_tool_handler
    async def write(_arguments):
        runs.append("write")
        return {"ok": True}

    class Client:
        calls = 0

        async def create(self, **_kwargs):
            self.calls += 1
            number = self.calls

            async def stream():
                if number <= 2:
                    yield ResponseToolCall(
                        call_id=f"call-{number}", tool_name="write", arguments="{}"
                    )
                    if number == 1:
                        raise RuntimeError("stream closed")
                else:
                    for event in assistant_message_events("done"):
                        yield event
                yield ResponseCompleted(response_id=f"response-{number}", usage={})

            return stream()

    client = Client()
    _ = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot(
                {"write": write},
                tool_defs=(
                    ToolDef(
                        name="write",
                        input_schema={"type": "object", "properties": {}},
                        handler=write,
                        description_builder="Write once",
                        permissions=ToolPermissionSpec(
                            check_permissions=lambda _context: "allow"
                        ),
                        catalog=ToolCatalogSpec(
                            permission_class="write",
                            resource_claims=(
                                ResourceClaim("test", "fixture", "write"),
                            ),
                        ),
                        runtime=ToolRuntimeSpec(
                            execution_mode=ExecutionMode.EXTERNAL_WRITE
                        ),
                    ),
                ),
            ),
            provider_retry_policy=ProviderRetryPolicy(
                base_delay_seconds=0, max_delay_seconds=0
            ),
        ).run(model="test", input=[{"role": "user", "content": "write once"}])
    ]
    assert client.calls == 3
    assert runs == ["write"]


@pytest.mark.asyncio
async def test_context_error_after_visible_output_does_not_resample():
    from unittest.mock import AsyncMock

    from vestry.infrastructure.clients.deepseek_responses import DeepSeekHTTPError
    from vestry.runtime.loop.model_loop import ModelToolLoop

    class Client:
        requests = 0

        async def create(self, **_kwargs):
            self.requests += 1

            async def stream():
                for event in assistant_message_events("Visible partial response"):
                    yield event
                raise DeepSeekHTTPError(
                    status_code=400,
                    error_code="context_length_exceeded",
                    provider_request_id=None,
                    retry_after_seconds=None,
                    message="over limit",
                )

            return stream()

    client = Client()
    compact = AsyncMock()
    marker = AsyncMock()
    with pytest.raises(DeepSeekHTTPError):
        async for _ in ModelToolLoop(
            client=client, on_context_window_exceeded=marker
        ).run(
            model="deepseek-flash",
            input="hello",
            frontier_compactor=compact,
        ):
            pass
    assert client.requests == 1
    compact.assert_not_awaited()
    marker.assert_awaited_once_with("deepseek-flash")


@pytest.mark.asyncio
async def test_web_evidence_precedes_draft_check_and_repair_cannot_call_tools():
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.attribution.verification import check_citation_draft
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta
    from vestry.runtime.loop.source_evidence import TurnEvidenceReview

    run = AttributionRun.open(run_id="web-run", session_id="session")
    source = ResponseWebSearchSource(
        url="https://example.org/trade", title="Trade", snippet="Exports rose by 2.37%."
    )
    draft = "Exports rose by 2.37%. [Source](https://example.org/trade)"
    archived = []
    skill_loads = []

    async def save(snapshot):
        archived.append(snapshot.call_id)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    async def load_skill():
        skill_loads.append(True)
        return "Bind each claim to the retrieved source."

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseWebSearchActivity(
                    item_id="receipt",
                    status="completed",
                    output_index=0,
                    action=ResponseWebSearchAction(kind="search"),
                    sources=(source,),
                ),
                *assistant_message_events(
                    "Trade overview\n\nExports rose by 9%. 【0†L1-L2】",
                    phase="final_answer",
                    item_id="first",
                ),
                ResponseCompleted(response_id="draft", usage={}),
            ],
            [
                *assistant_message_events(
                    json.dumps({"claim_1": draft}), phase="final_answer", item_id="revision"
                ),
                ResponseCompleted(response_id="final", usage={}),
            ],
        ]
    )
    loop = ModelToolLoop(
        client=client,
        evidence_review=TurnEvidenceReview(run, "owner", None, save, load_skill),
        tool_registry=_tool_snapshot(
            {},
            include_native_web_search=True,
        ),
    )
    events = [
        e
        async for e in loop.run(
            model="test-model",
            input=[{"role": "user", "content": "Find trade news."}],
            metadata={"run_id": "web-run"},
        )
    ]
    assert archived == ["receipt"]
    checked = check_citation_draft(draft, run.freeze())
    assert checked["checked_citation_groups"] == 1
    assert checked["status"] == "passed"
    assert skill_loads == [True]
    assert len(client.create_calls) == 2
    assert client.create_calls[-1]["tool_choice"] == "none"
    assert "citation_review" in str(client.create_calls[-1]["input"])
    assert "Trade overview" not in str(client.create_calls[-1]["input"])
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == ["Trade overview\n\n" + draft]


@pytest.mark.asyncio
@pytest.mark.parametrize("with_image", [False, True])
async def test_revision_uses_user_request_diagnostics_and_accepted_receipts_only(
    with_image,
):
    from functools import partial
    from unittest.mock import AsyncMock, Mock

    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.source_evidence import capture_image_citation
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.execution import AgentTurnExecutor
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta
    from vestry.runtime.loop_state import ResponsesLoopState

    from vestry.runtime.loop.source_evidence import DraftReview
    from vestry.runtime.loop_state import CitationRevision

    class Review:
        start_checking = Mock()

        async def review(self, text, _identity, *, allow_revision, visible_evidence_ids):
            if text == "verified":
                return DraftReview(text)
            assert allow_revision
            return DraftReview(text, "revise", text, CitationRevision(draft=text, ranges=((0, len(text)),)))

    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(
                    json.dumps({"claim_1": text}) if n else text, phase="final_answer", item_id=f"answer-{n}"
                ),
                ResponseCompleted(
                    response_id=f"response-{n}",
                    usage={},
                    continuation_state={"opaque": "original history"},
                ),
            ]
            for n, text in enumerate(("draft", "needs one correction", "verified"))
        ]
    )
    user = {"role": "user", "content": "Confirm my lunch."}
    executor = object.__new__(AgentTurnExecutor)
    executor._provider_image_projector = AsyncMock()
    image_url = "data:image/png;base64,YQ=="
    executor._provider_image_projector.provider_image_data_url.return_value = image_url
    context = TurnContextSnapshot.from_chat_stream(
        run_id="image-edit",
        query="Confirm my lunch.",
        session_id="thread",
        actor="owner",
        provider="deepseek",
        provider_model="deepseek-flash",
    )
    if with_image:
        user["content"] = [
            {"type": "input_text", "text": "Confirm my lunch."},
            {
                "type": "input_image_ref",
                "sourceId": "receipt",
                "mediaType": "image/png",
                "sha256": "a" * 64,
                "byteLength": 1,
            },
        ]
    run = AttributionRun.open(run_id="image-edit", session_id="thread")
    persist = AsyncMock()
    publish = Mock()
    cite = partial(
        capture_image_citation,
        run=run,
        user_id="owner",
        ledger_id=None,
        snapshot_sink=persist,
        publish=publish,
    )
    events = [
        e
        async for e in ModelToolLoop(client=client, evidence_review=Review()).run(
            model="test-model",
            input=[user],
            provider_input_projector=lambda items: (
                executor._materialize_provider_images(items, context, cite)
            ),
        )
    ]
    Review.start_checking.assert_called()
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == ["verified"]
    assert len(client.create_calls) == 3
    for call, preceding in zip(
        client.create_calls[1:], ("draft", "needs one correction"), strict=True
    ):
        assert call["tool_choice"] == "none" and not call["tools"]
        assert call["previous_response_id"] is None and "continuation_state" not in call
        assert call["input"][0] == client.create_calls[0]["input"][0]
        assert preceding in call["input"][-1]["content"]
    if with_image:
        assert (
            client.create_calls[0]["input"][0]["content"][1]["image_url"] == image_url
        )
        assert user["content"][1]["type"] == "input_image_ref"
        assert "[cite:v1]" in client.create_calls[0]["input"][0]["content"][2]["text"]
        persist.assert_awaited_once()
        publish.assert_called_once()
        (item,) = run.freeze().evidence
        assert item.metadata["image_attachment"]["sha256"] == "a" * 64
        assert image_url not in str(persist.await_args)
    else:
        persist.assert_not_awaited()
    assert (
        ResponsesLoopState.create(
            citation_revision_requested=True
        ).citation_revision_count
        == 1
    )


@pytest.mark.asyncio
async def test_unfinished_research_resumes_author_before_editing_a_specific_claim():
    from unittest.mock import AsyncMock

    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta
    from vestry.runtime.loop.source_evidence import TurnEvidenceReview, native_search_evidence_sources

    url = "https://example.org/trade"
    run = AttributionRun.open(run_id="research", session_id="session")
    receipt, = native_search_evidence_sources(({
        "type": "web_search_call", "run_id": "research", "response_id": "source",
        "item_id": "search", "status": "completed", "action": {"sources": [
            {"url": url, "snippet": "Exports rose by 2.37%."},
        ]},
    },), run_id="research")
    run.ingest_tool_result(call_id="search", tool_name="web_search", drafts=receipt.drafts)
    original = {"provider": "deepseek", "input": [
        {"type": "function_call_output", "call_id": "accounts", "output": "account receipt"},
        {"type": "web_search_call", "id": "search", "url": url},
    ]}
    final = f"Exports rose by 2.37%. [Source]({url})"
    client = _FakeResponsesClient([
        [*assistant_message_events(body, phase="final_answer", item_id=f"m{n}"),
         ResponseCompleted(response_id=f"r{n}", usage={}, continuation_state=original)]
        for n, body in enumerate((
            "现在我去查最近的财经新闻，再对照你的账户来看。",
            final.replace("rose", "fell"), json.dumps({"claim_1": "Exports rose by 2.37%."}),
        ))
    ])
    review = TurnEvidenceReview(run, "owner", None, AsyncMock(), AsyncMock(return_value="Cite the receipt."))
    events = [e async for e in ModelToolLoop(client=client, evidence_review=review,
        tool_registry=_tool_snapshot({}, include_native_web_search=True),
    ).run(
        model="model", input=[{"role": "user", "content": "Relate trade news to my accounts."}],
        metadata={"provider": "deepseek", "run_id": "research"},
    )]
    _, author, editor = client.create_calls
    assert author["previous_response_id"] == "r0" and author["continuation_state"] == original
    assert author["tools"] == client.create_calls[0]["tools"] and author["tool_choice"] != "none"
    assert "answer_completion" in str(author["input"])
    assert editor["previous_response_id"] is None and "continuation_state" not in editor
    assert "WEB_DIRECTION_MISMATCH" in str(editor["input"]) and editor["tool_choice"] == "none"
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [final]


@pytest.mark.asyncio
async def test_late_commentary_seal_with_submission_is_never_published_as_progress():
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeAssistantMessage, RuntimeCompleted, RuntimeTextDelta
    from vestry.runtime.loop.models import ModelAnswer

    provisional = list(assistant_message_events("已记好了。买家具 — 499 HKD", item_id="prose"))
    provisional[-1] = replace(provisional[-1], phase="commentary")
    submitted = json.dumps({"markdown": "已入账。", "suggested_actions": []})
    client = _FakeResponsesClient([[
        *provisional, *assistant_message_events(submitted, item_id="submit", phase="final_answer", output_index=1),
        ResponseCompleted(response_id="confirmed", usage={}),
    ]])
    events = [event async for event in ModelToolLoop(client=client).run(
        model="model", input=[], text=ModelAnswer.response_format(),
    )]
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == ["已入账。"]
    assert [e.status for e in events if isinstance(e, RuntimeAssistantMessage) and e.item_id=="prose"] == ["retracted"]
    receipt = next(e for e in events if isinstance(e, RuntimeCompleted))
    assert all(getattr(i, "item_id", None) != "prose" for i in receipt.response_items)


@pytest.mark.asyncio
async def test_successive_native_tool_receipts_continue_the_same_author():
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta

    # Four provider-only operations exceed the empty-response retry budget.
    streams = [
        [
            ResponseWebSearchActivity(
                item_id=f"page-{index}", status="completed", output_index=0,
                action=ResponseWebSearchAction(kind="open_page", url=f"https://example.org/{index}"),
                sources=(ResponseWebSearchSource(url=f"https://example.org/{index}"),),
            ),
            ResponseCompleted(response_id=f"r{index}", usage={}),
        ]
        for index in range(4)
    ]
    streams.append([
        *assistant_message_events("Compared all four manuals.", phase="final_answer"),
        ResponseCompleted(response_id="done", usage={}),
    ])
    client = _FakeResponsesClient(streams)
    events = [
        event async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({}, include_native_web_search=True),
        ).run(model="test-model", input="Compare the four manuals.")
    ]
    for index, call in enumerate(client.create_calls[1:]):
        assert call["previous_response_id"] == f"r{index}"
        assert call["tools"] == client.create_calls[0]["tools"]
        assert "provider_tool_results" in str(call["input"])
        assert "runtime_provider_output_recovery" not in str(call["input"])
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == ["Compared all four manuals."]


@pytest.mark.asyncio
@pytest.mark.parametrize("intervening_empty_response", [False, True])
async def test_repeated_web_warning_preserves_answer_for_final_verification(intervening_empty_response):
    from unittest.mock import AsyncMock

    from vestry.attribution.run import AttributionRun
    from vestry.attribution.verification import check_citation_draft
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta
    from vestry.runtime.loop.source_evidence import TurnEvidenceReview, native_search_evidence_sources

    run = AttributionRun.open(run_id="trip", session_id="session")
    receipt, = native_search_evidence_sources(({
        "type": "web_search_call", "run_id": "trip", "item_id": "search", "status": "completed",
        "action": {"sources": [{"url": "https://example.org/news", "snippet": "Bank news."}]},
    },), run_id="trip")
    run.ingest_tool_result(call_id="search", tool_name="web_search", drafts=receipt.drafts)
    draft = "Which currency should I use?"
    streams = [
        [*assistant_message_events(draft, phase="final_answer", item_id=f"m{n}"),
         ResponseCompleted(response_id=f"r{n}", usage={})]
        for n in range(2)
    ]
    if intervening_empty_response:
        streams.insert(1, [ResponseCompleted(response_id="empty", usage={})])
    client = _FakeResponsesClient(streams)
    review = TurnEvidenceReview(run, "owner", None, AsyncMock())
    events = [event async for event in ModelToolLoop(client=client, evidence_review=review).run(
        model="test-model", input=[{"role": "user", "content": "Help budget my trip."}],
    )]
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [draft]
    assert len(client.create_calls) == 2 + int(intervening_empty_response)
    assert check_citation_draft(draft, run.freeze())["issue_counts"]["UNBOUND_WEB_RESEARCH"] == 1
