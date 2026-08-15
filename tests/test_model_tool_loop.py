from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import replace
from functools import wraps
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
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
async def test_accepted_steer_forces_same_turn_provider_follow_up() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeCompleted,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import PendingTurnInput

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseTextDelta(text="第一段"),
                ResponseCompleted(response_id="resp-1", usage={}, sources=[]),
            ],
            [
                ResponseTextDelta(text="结合补充后的回答"),
                ResponseCompleted(response_id="resp-2", usage={}, sources=[]),
            ],
        ]
    )
    pending = [
        PendingTurnInput(
            client_user_message_id="message-2",
            input=({"type": "text", "text": "补充条件"},),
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
        async for event in ModelToolLoop(client=client).run(
            model="qwen-test",
            input=[{"role": "user", "content": "原始问题"}],
            metadata={"run_id": "turn-1", "provider": "qwen"},
            pending_input_source=pending_input_source,
        )
    ]

    assert len(client.create_calls) == 2
    assert client.create_calls[1]["input"][-1] == {
        "role": "user",
        "content": "补充条件",
    }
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
                yield ResponseTextDelta(text="recovered")
                yield ResponseCompleted(
                    response_id="resp-recovered",
                    usage={},
                    sources=[],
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
async def test_unlabeled_answer_delta_is_published_before_provider_terminal() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    release_terminal = asyncio.Event()

    class GatedDeepSeekClient:
        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            async def stream() -> AsyncGenerator[object, None]:
                yield ResponseTextDelta(text="streamed now")
                await release_terminal.wait()
                yield ResponseCompleted(
                    response_id="resp-streamed",
                    usage={},
                    sources=[],
                )

            return stream()

    stream = ModelToolLoop(client=GatedDeepSeekClient()).run(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "hello"}],
        metadata={"provider": "deepseek", "run_id": "run-streamed"},
    )

    started = await anext(stream)
    delta = await anext(stream)
    assert isinstance(started, RuntimeAssistantMessageStart)
    assert isinstance(delta, RuntimeAssistantMessageDelta)
    assert delta.text == "streamed now"
    assert not release_terminal.is_set()

    release_terminal.set()
    remaining = [event async for event in stream]
    assert len(remaining) == 2
    assert remaining[0] == RuntimeTextDelta(text="streamed now")
    assert isinstance(remaining[1], RuntimeCompleted)
    assert remaining[1].response_id == "resp-streamed"
    assert remaining[1].final_response_identity == {
        "response_id": "resp-streamed",
        "item_id": started.item_id,
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }


@pytest.mark.asyncio
async def test_retryable_midstream_disconnect_retracts_partial_item_and_resumes() -> (
    None
):
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeStreamError,
        RuntimeTextDelta,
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
                    yield ResponseTextDelta(text="partial")
                    raise RuntimeError("connection reset by peer")
                yield ResponseTextDelta(text="answer")
                yield ResponseCompleted(
                    response_id="resp-recovered",
                    usage={"input_tokens": 3, "output_tokens": 2},
                    sources=[],
                    usage_reported=True,
                )

            return stream()

    client = MidstreamClient()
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
    assert observed_errors == [("connection reset by peer", 1, 0)]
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
                    yield ResponseTextDelta(text="partial")
                    yield ResponseCompleted(
                        response_id="resp-resource-limited",
                        usage={"input_tokens": 3, "output_tokens": 1},
                        sources=[],
                        usage_reported=True,
                        finish_reason="insufficient_system_resource",
                    )
                    return
                yield ResponseTextDelta(text="answer")
                yield ResponseCompleted(
                    response_id="resp-recovered",
                    usage={"input_tokens": 3, "output_tokens": 2},
                    sources=[],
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
                ResponseTextDelta(text="blocked preview"),
                ResponseCompleted(
                    response_id="resp-filtered",
                    usage={"input_tokens": 3, "output_tokens": 1},
                    sources=[],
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
                        sources=[],
                        continuation_state={
                            "schema_version": 1,
                            "provider": "glm",
                            "messages": [{"role": "assistant", "tool_calls": []}],
                        },
                    )
                    return
                yield ResponseTextDelta(text="done")
                yield ResponseCompleted(
                    response_id="resp_final",
                    usage={},
                    sources=[],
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
async def test_frontier_keeps_estimated_prefill_when_usage_is_unreported() -> None:
    from vestry.runtime.loop.compaction import estimate_provider_input_budget
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.loop_state import CompactionPrefill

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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="done"),
                ResponseCompleted(
                    response_id="resp-final",
                    usage={"input_tokens": 0},
                    usage_reported=False,
                    sources=[],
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
    assert committed[0].loop_state.compaction_prefill == CompactionPrefill(
        source="estimated",
        input_tokens=estimate_provider_input_budget(
            [{"role": "user", "content": "lookup"}]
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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="done"),
                ResponseCompleted(
                    response_id="resp-final",
                    usage={"input_tokens": 130, "output_tokens": 2},
                    usage_reported=True,
                    sources=[],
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
async def test_frontier_compaction_checkpoint_reaches_durable_commit_sink() -> None:
    from vestry.runtime.durable_intent import (
        IntentFrontierCompaction,
        stable_payload_sha256,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.loop_state import CompactionPrefill
    from vestry.runtime.transcript_items import (
        ContextCheckpointCapsule,
        ContextCheckpointItem,
        response_item_from_message,
    )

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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="done"),
                ResponseCompleted(
                    response_id="resp-final",
                    usage={"input_tokens": 100},
                    sources=[],
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def lookup(_arguments: dict[str, object]) -> dict[str, object]:
        return {"ok": True}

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
    assert len(committed) == 1
    assert committed[0].compacted is True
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
                yield ResponseTextDelta(text="fallback answer")
                yield ResponseCompleted(
                    response_id="resp-fallback",
                    usage={},
                    sources=[],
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
):
    """Compile runtime-handler fixtures through the production contract seam."""

    from vestry.orchestrator.tool_contract import (
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
    )
    from vestry.orchestrator.tool_pool import (
        ToolPoolRequest,
        ToolRegistry,
        compile_tool_execution_snapshot,
    )

    raw_defs = (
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
async def test_nonretryable_tool_failure_preserves_other_tools_for_recovery() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeTextDelta,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call-sim-failed",
                    tool_name="quant_simulate_spending",
                    arguments='{"expense_amount":1000}',
                ),
                ResponseCompleted(
                    response_id="resp-sim-failed",
                    usage={},
                    sources=[],
                ),
            ],
            [
                ResponseToolCall(
                    call_id="call-formula",
                    tool_name="quant_eval_formula",
                    arguments='{"expression":"1000 / 250"}',
                ),
                ResponseCompleted(
                    response_id="resp-formula",
                    usage={},
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(
                    text="模拟服务暂不可用；我用公式工具完成了可支持的计算。"
                ),
                ResponseCompleted(
                    response_id="resp-formula-answer",
                    usage={},
                    sources=[],
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _simulate(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "error": True,
            "error_type": "tool_output_contract_validation",
            "retryable": False,
            "summary": (
                "Simulation output is unavailable. Do not retry with different "
                "arguments."
            ),
        }

    formula_calls = 0

    @_runtime_tool_handler
    async def _formula(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal formula_calls
        formula_calls += 1
        return {"value": 4}

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot(
                {
                    "quant_simulate_spending": _simulate,
                    "quant_eval_formula": _formula,
                }
            ),
        ).run(
            model="qwen-test",
            input=[{"role": "user", "content": "给我一个安全预算"}],
            metadata={"run_id": "run-sim-closeout", "provider": "qwen"},
        )
    ]

    assert len(client.create_calls) == 3
    assert client.create_calls[1]["tools"] == [
        _tool_schema("quant_simulate_spending"),
        _tool_schema("quant_eval_formula"),
    ]
    assert "non-retryable" in client.create_calls[1]["input"][-1]["content"]
    assert formula_calls == 1
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "模拟服务暂不可用；我用公式工具完成了可支持的计算。"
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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text=free_draft),
                ResponseCompleted(
                    response_id="resp-free-draft",
                    usage={},
                    sources=[],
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
                ResponseTextDelta(text="answer"),
                ResponseCompleted(
                    response_id="resp_reasoning",
                    usage={"reasoning_tokens": 5},
                    sources=[],
                    finish_reason="length",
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
    assert reasoning[-1].finish_reason == "length"
    assert reasoning[-1].status == "truncated"
    assert reasoning[-1].reasoning_tokens == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("finish_reason", ["length", None])
async def test_deepseek_reasoning_only_terminal_closes_out_with_low_effort(
    finish_reason: str | None,
) -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseReasoningDelta(text="分析到输出上限"),
                ResponseReasoningUpdate(reasoning_tokens=32_768),
                ResponseCompleted(
                    response_id="resp_truncated",
                    usage={"output_tokens": 32_768, "reasoning_tokens": 32_768},
                    sources=[],
                    finish_reason=finish_reason,
                ),
            ],
            [
                ResponseTextDelta(text="这是最终答案。"),
                ResponseCompleted(
                    response_id="resp_closeout",
                    usage={"output_tokens": 8},
                    sources=[],
                    finish_reason="stop",
                ),
            ],
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "分析季度支出"}],
            metadata={"run_id": "run-deepseek-closeout", "provider": "deepseek"},
            max_output_tokens=32_768,
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "high",
                }
            },
        )
    ]

    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "这是最终答案。"
    ]
    assert client.create_calls[0]["max_output_tokens"] == 32_768
    assert client.create_calls[0]["extra_body"] == {
        "provider_options": {
            "thinking": True,
            "reasoning_effort": "high",
        }
    }
    assert client.create_calls[1]["tools"] is None
    assert client.create_calls[1]["extra_body"] == {
        "provider_options": {"thinking": True, "reasoning_effort": "low"}
    }


@pytest.mark.asyncio
async def test_missing_answer_closeout_is_bounded_when_provider_stays_empty() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [ResponseCompleted(response_id="resp_empty", usage={}, sources=[])],
            [ResponseCompleted(response_id="resp_still_empty", usage={}, sources=[])],
        ]
    )

    with pytest.raises(RuntimeError, match="final-synthesis turn"):
        _ = [
            event
            async for event in ModelToolLoop(client=client).run(
                model="deepseek-v4-pro",
                input=[{"role": "user", "content": "Compare the periods."}],
                metadata={"run_id": "run-empty-closeout", "provider": "deepseek"},
                extra_body={
                    "provider_options": {
                        "thinking": False,
                        "reasoning_effort": "none",
                    }
                },
            )
        ]

    assert len(client.create_calls) == 2
    assert client.create_calls[1]["tools"] is None
    assert client.create_calls[1]["extra_body"] == {
        "provider_options": {"thinking": True, "reasoning_effort": "low"}
    }


@pytest.mark.asyncio
async def test_resumed_turn_forwards_durable_provider_continuation_state() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseAssistantMessageDone(
                    item_id="msg_final",
                    phase="final_answer",
                    text="Resumed answer.",
                    output_index=0,
                ),
                ResponseCompleted(response_id="resp_resumed", usage={}, sources=[]),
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
async def test_resumed_loop_accumulates_usage_and_deduplicates_prior_sources() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeSource,
    )
    from vestry.runtime.loop_state import ResponsesLoopState
    from vestry.runtime.run_usage import run_usage_registry

    run_id = "run-resumed-usage"

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseCompleted(
                    response_id="resp-after-permission",
                    usage={
                        "input_tokens": 7,
                        "cached_input_tokens": 4,
                        "output_tokens": 5,
                        "reasoning_tokens": 2,
                    },
                    sources=[
                        ResponseSource(
                            url="https://example.com/prior",
                            title="Prior",
                        ),
                        ResponseSource(
                            url="https://example.com/new",
                            title="New",
                        ),
                    ],
                    usage_reported=True,
                )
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
                emitted_source_urls=("https://example.com/prior",),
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

    assert [event.url for event in events if isinstance(event, RuntimeSource)] == [
        "https://example.com/new"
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
                    sources=[],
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
                ResponseCompleted(response_id="resp_explicit", usage={}, sources=[]),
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
                    sources=[],
                ),
            ]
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


@pytest.mark.asyncio
async def test_unlabeled_tool_preambles_complete_as_commentary_before_tools() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeCompleted,
        RuntimeTextDelta,
        RuntimeToolStart,
    )

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseTextDelta(text="I'll inspect the ledger first."),
                ResponseToolCall(
                    call_id="call_first",
                    tool_name="first_tool",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp_first", usage={}, sources=[]),
            ],
            [
                ResponseTextDelta(
                    text="The first check is complete; I'll verify the forecast."
                ),
                ResponseToolCall(
                    call_id="call_second",
                    tool_name="second_tool",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp_second", usage={}, sources=[]),
            ],
            [
                ResponseTextDelta(text="This is the final verified answer."),
                ResponseCompleted(response_id="resp_final", usage={}, sources=[]),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "done"}

    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot({"first_tool": _handler, "second_tool": _handler}),
    )

    events = [
        event
        async for event in loop.run(
            model="test-model",
            input=[{"role": "user", "content": "Analyze this"}],
            metadata={"run_id": "run-commentary"},
        )
    ]

    messages = [event for event in events if isinstance(event, RuntimeAssistantMessage)]
    assert [event.phase for event in messages] == ["commentary", "commentary"]
    assert [event.text for event in messages] == [
        "I'll inspect the ledger first.",
        "The first check is complete; I'll verify the forecast.",
    ]
    assert len({event.item_id for event in messages}) == 2
    starts = [
        event for event in events if isinstance(event, RuntimeAssistantMessageStart)
    ]
    deltas = [
        event for event in events if isinstance(event, RuntimeAssistantMessageDelta)
    ]
    assert [event.phase for event in starts] == [
        "commentary",
        "commentary",
        "final_answer",
    ]
    assert [event.phase for event in deltas] == [
        "commentary",
        "commentary",
        "final_answer",
    ]
    tool_starts = [event for event in events if isinstance(event, RuntimeToolStart)]
    for message, tool_start in zip(messages, tool_starts, strict=True):
        assert events.index(message) < events.index(tool_start)
    assert RuntimeTextDelta(text="This is the final verified answer.") in events
    assert isinstance(events[-1], RuntimeCompleted)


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
                ResponseCompleted(response_id="resp_match", usage={}, sources=[]),
            ],
            [
                ResponseTextDelta(text="Matched the transaction."),
                ResponseCompleted(response_id="resp_final", usage={}, sources=[]),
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
async def test_successful_proposal_uses_schema_free_text_closeout() -> None:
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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Please review the proposal below."),
                ResponseCompleted(
                    response_id="resp-closeout",
                    usage={},
                    sources=[],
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

    assert client.create_calls[0]["tools"] == [_tool_schema("propose_transaction")]
    assert client.create_calls[1]["tools"] is None
    assert client.create_calls[1]["tool_choice"] is None
    assert client.create_calls[1]["parallel_tool_calls"] is None
    assert client.create_calls[0]["extra_body"] == {
        "provider_options": {
            "thinking": True,
            "reasoning_effort": "max",
            "top_p": 0.8,
        }
    }


@pytest.mark.asyncio
async def test_automation_finalize_publishes_one_atomic_server_owned_answer() -> None:
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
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
                    sources=[],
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

    @_runtime_tool_handler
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

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"automation_finalize": _finalize}),
            tool_runtime_state=state,
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Prepare the report."}],
            frontier_compactor=_compact,
        )
    ]

    assert client.create_calls[0]["tools"] == [_tool_schema("automation_finalize")]
    assert len(client.create_calls) == 1
    assert compaction_attempts == 0
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "The complete standalone report."
    ]
    completed = events[-1]
    assert isinstance(completed, RuntimeCompleted)
    assert any(
        getattr(item, "role", None) == "assistant"
        and getattr(item, "content", None) == "The complete standalone report."
        for item in completed.response_items
    )


@pytest.mark.asyncio
async def test_production_proposal_completes_from_server_owned_answer_token() -> None:
    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
    )
    from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    answer_token = "[proposal:grp-production]"
    client = _FakeResponsesClient(
        streams=[
            [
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
                    sources=[],
                ),
            ]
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

    assert len(client.create_calls) == 1
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        answer_token
    ]
    completed = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert [item.type for item in completed.response_items] == [
        "function_call",
        "function_call_output",
    ]


@pytest.mark.asyncio
async def test_permission_resumed_proposal_uses_same_server_completion_protocol() -> (
    None
):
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
                    sources=[],
                ),
            ]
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

    assert len(client.create_calls) == 1
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "[proposal:grp-permission]"
    ]


@pytest.mark.asyncio
async def test_mixed_proposal_and_read_results_preserve_profile() -> None:
    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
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
                ResponseCompleted(response_id="resp-mixed-tools", usage={}, sources=[]),
            ],
            [
                ResponseTextDelta(
                    text="synthesis with proposal context\n\n[proposal:grp-mixed]"
                ),
                ResponseCompleted(
                    response_id="resp-mixed-medium",
                    usage={},
                    sources=[],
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
                ResponseCompleted(response_id="resp-tool", usage={}, sources=[]),
            ],
            [
                ResponseTextDelta(text="final answer from selected profile"),
                ResponseCompleted(response_id="resp-candidate", usage={}, sources=[]),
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
async def test_direct_opening_keeps_tools_and_selected_profile() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta

    @_runtime_tool_handler
    async def _unused(_arguments: dict[str, object]) -> dict[str, object]:
        raise AssertionError("opening route should not execute tools")

    registry = _tool_snapshot({"read_data": _unused, "propose_transaction": _unused})
    tools = registry.provider_tools()
    client = _FakeResponsesClient(
        streams=[
            [
                ResponseTextDelta(text="Hi! How can I help?"),
                ResponseCompleted(response_id="resp-direct-high", usage={}, sources=[]),
            ]
        ]
    )

    events = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=registry).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "hi"}],
            metadata={"provider": "glm"},
            extra_body={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "max",
                }
            },
            opening_route="direct",
        )
    ]

    assert len(client.create_calls) == 1
    assert client.create_calls[0]["tools"] == tools
    # Routing a conversational opening directly must not mutate the model
    # profile. Tools stay available in case the route was misclassified.
    assert client.create_calls[0]["extra_body"]["provider_options"] == {
        "thinking": True,
        "reasoning_effort": "max",
    }
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Hi! How can I help?"
    ]


@pytest.mark.parametrize(
    ("provider", "model", "typed_unlabeled_item"),
    (
        ("glm", "glm-5.2", False),
        ("deepseek", "deepseek-v4-pro", False),
        ("qwen", "Qwen3.6-27B", False),
        ("xai", "grok-4.3-latest", True),
    ),
)
@pytest.mark.asyncio
async def test_unlabeled_tool_preamble_uses_commentary_phase(
    provider: str,
    model: str,
    typed_unlabeled_item: bool,
) -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
        RuntimeTextDelta,
        RuntimeToolStart,
    )

    preamble_events = (
        [
            ResponseAssistantMessageStart(
                item_id="provider-message",
                phase=None,
                output_index=0,
            ),
            ResponseAssistantMessageDelta(
                item_id="provider-message",
                phase=None,
                text="\n\nChecking your ",
                output_index=0,
            ),
            ResponseAssistantMessageDelta(
                item_id="provider-message",
                phase=None,
                text="recent spending.\n\n\n",
                output_index=0,
            ),
            ResponseAssistantMessageDone(
                item_id="provider-message",
                phase=None,
                text="\n\nChecking your recent spending.\n\n\n",
                output_index=0,
            ),
        ]
        if typed_unlabeled_item
        else [
            ResponseTextDelta(text="\n\nChecking your "),
            ResponseTextDelta(text="recent spending.\n\n\n"),
        ]
    )
    client = _FakeResponsesClient(
        streams=[
            [
                *preamble_events,
                ResponseToolCall(
                    call_id="call-read",
                    tool_name="read_data",
                    arguments="{}",
                ),
                ResponseCompleted(response_id="resp-tool", usage={}, sources=[]),
            ],
            [
                ResponseTextDelta(text="Answer from the closing turn."),
                ResponseCompleted(response_id="resp-answer", usage={}, sources=[]),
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
            model=model,
            input=[{"role": "user", "content": "analyze"}],
            metadata={"provider": provider},
        )
    ]

    # Providers may omit Codex's phase field on raw deltas or on a typed item.
    # Vestry waits for the tool-enabled turn shape before publishing that item,
    # so its phase is stable from lifecycle start through completion. The
    # closing turn is published directly as the final-answer candidate.
    assert [event.text for event in events if isinstance(event, RuntimeTextDelta)] == [
        "Answer from the closing turn.",
    ]
    starts = [
        event for event in events if isinstance(event, RuntimeAssistantMessageStart)
    ]
    assert [event.phase for event in starts] == ["commentary", "final_answer"]
    deltas = [
        event for event in events if isinstance(event, RuntimeAssistantMessageDelta)
    ]
    assert [event.text for event in deltas] == [
        "\n\nChecking your ",
        "recent spending.\n\n\n",
        "Answer from the closing turn.",
    ]
    assert [event.phase for event in deltas] == [
        "commentary",
        "commentary",
        "final_answer",
    ]
    closes = [event for event in events if isinstance(event, RuntimeAssistantMessage)]
    assert [event.phase for event in closes] == ["commentary"]
    assert [event.text for event in closes] == [
        "\n\nChecking your recent spending.\n\n\n"
    ]
    close_index = events.index(closes[0])
    tool_start_index = next(
        index
        for index, event in enumerate(events)
        if isinstance(event, RuntimeToolStart)
    )
    assert close_index < tool_start_index
    # The turn that stops calling tools ends the run: its text is the answer,
    # not commentary, and no forced regeneration turn follows.
    assert len(client.create_calls) == 2


@pytest.mark.asyncio
async def test_tool_enabled_unlabeled_text_is_not_published_before_phase_is_known() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeAssistantMessage,
        RuntimeAssistantMessageDelta,
        RuntimeAssistantMessageStart,
    )

    text_received = asyncio.Event()
    release_tool_call = asyncio.Event()

    class GatedToolTurnClient:
        def __init__(self) -> None:
            self.calls = 0

        async def create(self, **_kwargs: object) -> AsyncGenerator[object, None]:
            self.calls += 1
            call_number = self.calls

            async def stream() -> AsyncGenerator[object, None]:
                if call_number == 1:
                    yield ResponseTextDelta(text="Checking the ledger.")
                    text_received.set()
                    await release_tool_call.wait()
                    yield ResponseToolCall(
                        call_id="call-read",
                        tool_name="read_data",
                        arguments="{}",
                    )
                    yield ResponseCompleted(
                        response_id="resp-tool",
                        usage={},
                        sources=[],
                    )
                    return
                yield ResponseTextDelta(text="Final answer.")
                yield ResponseCompleted(
                    response_id="resp-final",
                    usage={},
                    sources=[],
                )

            return stream()

    @_runtime_tool_handler
    async def _read(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "ready"}

    stream = ModelToolLoop(
        client=GatedToolTurnClient(),
        tool_registry=_tool_snapshot({"read_data": _read}),
    ).run(
        model="deepseek-v4-pro",
        input=[{"role": "user", "content": "analyze"}],
        metadata={"provider": "deepseek"},
    )

    first_public_event = asyncio.create_task(anext(stream))
    await asyncio.wait_for(text_received.wait(), timeout=1)
    await asyncio.sleep(0)
    assert not first_public_event.done()

    release_tool_call.set()
    first = await asyncio.wait_for(first_public_event, timeout=1)
    remaining = [event async for event in stream]
    events = [first, *remaining]

    starts = [
        event for event in events if isinstance(event, RuntimeAssistantMessageStart)
    ]
    deltas = [
        event for event in events if isinstance(event, RuntimeAssistantMessageDelta)
    ]
    completed = [
        event for event in events if isinstance(event, RuntimeAssistantMessage)
    ]
    assert [event.phase for event in starts] == ["commentary", "final_answer"]
    assert starts[0].item_id != starts[1].item_id
    assert [event.phase for event in deltas] == ["commentary", "final_answer"]
    assert [(event.phase, event.text) for event in completed] == [
        ("commentary", "Checking the ledger.")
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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Ready for the next bookkeeping step."),
                ResponseCompleted(
                    response_id="resp-followup",
                    usage={},
                    sources=[],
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
        "quant_deep_scan",
    )
    tool_defs = tuple(
        ToolDef(
            name=name,
            input_schema={"type": "object", "properties": {}},
            handler=_handler,
            description_builder=f"Run {name}.",
            display=ToolDisplaySpec(
                capability_kind=("analysis" if name == "quant_deep_scan" else "action"),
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
                ResponseCompleted(response_id="resp_blocked", usage={}, sources=[]),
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
async def test_onboarding_route_closes_out_gracefully_at_total_tool_limit() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        RuntimeCompleted,
        RuntimeTextDelta,
    )

    streams = [
        [
            ResponseToolCall(
                call_id=f"call_{index}",
                tool_name="onboarding_stage_review",
                arguments="{}",
            ),
            ResponseCompleted(
                response_id=f"resp_{index}",
                usage={
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "reasoning_tokens": 0,
                },
                sources=[],
            ),
        ]
        for index in range(7)
    ]
    streams.append(
        [
            ResponseTextDelta(
                text="I saved the progress from this turn. Please continue."
            ),
            ResponseCompleted(
                response_id="resp_closeout",
                usage={
                    "input_tokens": 1,
                    "output_tokens": 8,
                    "reasoning_tokens": 0,
                },
                sources=[],
            ),
        ]
    )
    client = _FakeResponsesClient(streams)
    executed = 0

    @_runtime_tool_handler
    async def review(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal executed
        executed += 1
        return {"error": True, "summary": "invalid draft"}

    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot({"onboarding_stage_review": review}),
    )

    events = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "30/50/20"}],
            max_tool_calls=6,
            metadata={"current_route": "/onboarding"},
        )
    ]

    assert executed == 6
    assert len(client.create_calls) == 8
    closeout_call = client.create_calls[-1]
    assert closeout_call["tools"] is None
    assert closeout_call["tool_choice"] is None
    assert closeout_call["max_tool_calls"] is None
    assert closeout_call["parallel_tool_calls"] is None
    assert closeout_call["previous_response_id"] == "resp_6"
    assert isinstance(closeout_call["input"], list)
    synthetic_output = closeout_call["input"][0]
    assert synthetic_output["type"] == "function_call_output"
    assert synthetic_output["call_id"] == "call_6"
    assert json.loads(synthetic_output["output"]) == {
        "kind": "onboarding_tool_limit_reached",
        "status": "not_executed",
        "summary": "No further onboarding actions were executed in this turn.",
        "instruction": (
            "Give the user a concise progress update and ask them to continue "
            "in a new message. Do not mention internal tool-call limits, "
            "operation limits, or restrictions. Do not call any more tools "
            "in this turn."
        ),
    }
    assert (
        RuntimeTextDelta(text="I saved the progress from this turn. Please continue.")
        in events
    )
    assert isinstance(events[-1], RuntimeCompleted)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "tool_output"),
    [
        (
            "onboarding_stage_review",
            {"kind": "onboarding_stage_review", "reviewed_step": "baseline"},
        ),
        (
            "onboarding_complete",
            {"kind": "onboarding_completion", "state": {"status": "completed"}},
        ),
    ],
)
async def test_successful_onboarding_transition_forces_text_only_closeout(
    tool_name: str,
    tool_output: dict[str, object],
) -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_transition",
                    tool_name=tool_name,
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp_transition",
                    usage={
                        "input_tokens": 1,
                        "output_tokens": 1,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="The stage is ready. Here is what comes next."),
                ResponseCompleted(
                    response_id="resp_closeout",
                    usage={
                        "input_tokens": 1,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )
    executed = 0

    @_runtime_tool_handler
    async def handler(_arguments: dict[str, object]) -> dict[str, object]:
        nonlocal executed
        executed += 1
        return tool_output

    loop = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot({tool_name: handler}),
    )

    _ = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "Looks good"}],
            metadata={"current_route": "/onboarding"},
        )
    ]

    assert executed == 1
    assert len(client.create_calls) == 2
    assert client.create_calls[1]["tools"] is None
    assert client.create_calls[1]["tool_choice"] is None
    assert client.create_calls[1]["max_tool_calls"] is None
    assert client.create_calls[1]["parallel_tool_calls"] is None
    assert client.create_calls[1]["previous_response_id"] == "resp_transition"


@pytest.mark.asyncio
async def test_onboarding_stage_transition_consumes_next_stage_facts() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_review",
                    tool_name="onboarding_stage_review",
                    arguments='{"step":"baseline","expected_version":1}',
                ),
                ResponseCompleted(
                    response_id="resp_review",
                    usage={"input_tokens": 1, "output_tokens": 1},
                    sources=[],
                ),
            ],
            [
                ResponseToolCall(
                    call_id="call_profile",
                    tool_name="onboarding_profile_draft_update",
                    arguments='{"draft":{"age_band":"35_44"},"expected_version":0}',
                ),
                ResponseCompleted(
                    response_id="resp_profile",
                    usage={"input_tokens": 1, "output_tokens": 1},
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(
                    text="I saved both stages from your original message."
                ),
                ResponseCompleted(
                    response_id="resp_done",
                    usage={"input_tokens": 1, "output_tokens": 8},
                    sources=[],
                ),
            ],
        ]
    )
    executed: list[str] = []

    @_runtime_tool_handler
    async def review(_arguments: dict[str, object]) -> dict[str, object]:
        executed.append("review")
        return {
            "kind": "onboarding_stage_review",
            "reviewed_step": "baseline",
            "state": {"status": "in_progress", "current_step": "profile"},
        }

    @_runtime_tool_handler
    async def update_profile(_arguments: dict[str, object]) -> dict[str, object]:
        executed.append("profile")
        return {"kind": "onboarding_draft_update", "step": "profile"}

    registry = _tool_snapshot(
        {
            "onboarding_stage_review": review,
            "onboarding_profile_draft_update": update_profile,
        }
    )
    tools = registry.provider_tools()
    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
    )
    committed_frontiers = []

    async def commit_frontier(state):
        committed_frontiers.append(state)

    _ = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[
                {
                    "role": "user",
                    "content": "Fix the percentages; I am 35-44 and employed.",
                }
            ],
            metadata={"current_route": "/onboarding"},
            frontier_checkpoint_sink=commit_frontier,
        )
    ]

    assert executed == ["review", "profile"]
    assert len(client.create_calls) == 3
    assert client.create_calls[1]["tools"] == tools
    assert client.create_calls[1]["previous_response_id"] == "resp_review"
    assert committed_frontiers
    assert committed_frontiers[0].tool_snapshot_id != registry.snapshot_id
    assert (
        committed_frontiers[-1].tool_snapshot_id == loop._execution_snapshot.snapshot_id
    )
    assert committed_frontiers[-1].tool_pool_request["enabled_tool_names"] == tuple(
        sorted(loop._execution_snapshot.request.enabled_tool_names)
    )


@pytest.mark.asyncio
async def test_onboarding_review_validation_result_keeps_tools_available() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="call_validation",
                    tool_name="onboarding_stage_review",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp_validation",
                    usage={"input_tokens": 1, "output_tokens": 1},
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="One detail is still missing."),
                ResponseCompleted(
                    response_id="resp_followup",
                    usage={"input_tokens": 1, "output_tokens": 5},
                    sources=[],
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def review(_arguments: dict[str, object]) -> dict[str, object]:
        return {
            "kind": "onboarding_stage_review_validation",
            "reviewed": False,
        }

    registry = _tool_snapshot({"onboarding_stage_review": review})
    tool = registry.provider_tools()[0]
    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
    )

    _ = [
        event
        async for event in loop.run(
            model="gemini-test",
            input=[{"role": "user", "content": "Looks good"}],
            metadata={"current_route": "/onboarding"},
        )
    ]

    assert client.create_calls[1]["tools"] == [tool]
    assert client.create_calls[1]["tool_choice"] is None


@pytest.mark.asyncio
async def test_tool_cycle_resumes_previous_response() -> None:
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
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
                ResponseTextDelta(text="Net worth is [value:e_aaaaaaaaaaaaaaaaaaaa]."),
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
        "RuntimeSource",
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
    assert non_reasoning_events[5] == RuntimeSource(
        url="https://example.com/runway",
        title="Runway note",
        source_type="web",
    )
    assert non_reasoning_events[6] == RuntimeTextDelta(
        text="Net worth is [value:e_aaaaaaaaaaaaaaaaaaaa]."
    )
    assert non_reasoning_events[7] == RuntimeCompleted(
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
                    sources=[],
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

    loop = ModelToolLoop(
        client=client,
        tool_registry=registry,
        tool_permission_store=permission_store,
    )
    resume_state = ResponsesLoopState.create(
        emitted_source_urls=("https://example.com/already-seen",),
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
        "native_web_search_enabled": True,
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
    assert pending.runtime_metadata == runtime_metadata
    assert pending.loop_state is not None
    assert pending.loop_state is not None
    assert pending.loop_state.turn_index == 4
    assert pending.loop_state.accumulated_usage == {
        "input_tokens": 15,
        "cached_input_tokens": 0,
        "output_tokens": 12,
        "reasoning_tokens": 3,
    }
    assert [item["type"] for item in pending.loop_state.response_items] == [
        "function_call",
        "function_call",
    ]


@pytest.mark.asyncio
async def test_live_permission_resolution_wakes_turn() -> None:
    from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Prepared the proposal."),
                ResponseCompleted(
                    response_id="resp_done_live",
                    usage={
                        "input_tokens": 12,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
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
        return {"summary": "Prepared proposal", "arguments": arguments}

    @_runtime_tool_handler
    async def read_after_approval(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal followup_handler_called
        followup_handler_called = True
        return {"summary": "Read complete", "arguments": arguments}

    @_runtime_tool_handler
    async def propose_transfer(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal second_handler_called
        second_handler_called = True
        return {"summary": "Prepared transfer", "arguments": arguments}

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
            name="propose_transfer",
            input_schema={
                "type": "object",
                "properties": {"amount": {"type": "number"}},
            },
            handler=propose_transfer,
            description_builder="Prepare a transfer proposal.",
            semantics=ToolSemanticsSpec(requires_user_interaction=True),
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
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolDisplaySpec,
        ToolPermissionSpec,
        ToolResultSpec,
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
                    sources=[],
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
                                            "label": "不是, 需要分别确认",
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
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(
                    text="Need separate clarification questions for each transaction."
                ),
                ResponseCompleted(
                    response_id="resp_invalid_ask_2",
                    usage={
                        "input_tokens": 5,
                        "output_tokens": 7,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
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
                            "label": "不是, 需要分别确认",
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
    assert "one amount or line-item choice" in non_reasoning_events[2].output["summary"]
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
async def test_large_tool_output_uses_persisted_reference(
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
                    tool_name="quant_deep_scan",
                    arguments="{}",
                ),
                ResponseCompleted(
                    response_id="resp_heavy_1",
                    usage={
                        "input_tokens": 10,
                        "output_tokens": 8,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Referenced heavy result."),
                ResponseCompleted(
                    response_id="resp_heavy_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 6,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def quant_deep_scan(_arguments: dict[str, object]) -> dict[str, object]:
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
            name="quant_deep_scan",
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            handler=quant_deep_scan,
            description_builder="Run deep financial scan.",
            results=ToolResultSpec(
                persist_above_chars=120,
                fetch_tool_name="tool_result_fetch",
            ),
        ),
    )
    registry = _tool_snapshot(
        {"quant_deep_scan": quant_deep_scan},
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
            input=[{"role": "user", "content": "Run the deep scan"}],
            metadata={"session_id": "sess-1"},
        )
    ]
    non_reasoning_events = events

    assert type(non_reasoning_events[0]).__name__ == "RuntimeWorkUpdate"
    assert non_reasoning_events[1] == RuntimeToolStart(
        call_id="call_heavy_1",
        tool_name="quant_deep_scan",
        is_native=False,
    )
    assert isinstance(non_reasoning_events[2], RuntimeToolEnd)
    assert non_reasoning_events[2].tool_name == "quant_deep_scan"
    assert non_reasoning_events[2].output["kind"] == "tool_result_reference"
    assert non_reasoning_events[2].output["tool_name"] == "quant_deep_scan"
    assert non_reasoning_events[2].output["fetch_tool"] == "tool_result_fetch"
    assert non_reasoning_events[2].output["preview"] == {
        "summary": "Heavy ledger export",
        "key_metrics": {
            "metrics.runway_months": 7.5,
            "metrics.avg_burn": 12_500,
            "rows.length": 23,
        },
    }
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

    reference_id = non_reasoning_events[2].output["reference_id"]
    persisted = runtime_state.reference_for_call("call_heavy_1")
    assert persisted is not None
    assert persisted.reference_id == reference_id
    assert Path(persisted.path).exists()
    assert client.create_calls[1]["previous_response_id"] == "resp_heavy_1"
    assert client.create_calls[1]["input"] == [
        {
            "type": "function_call_output",
            "call_id": "call_heavy_1",
            "output": json.dumps(
                non_reasoning_events[2].output,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
    ]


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
                    arguments='{"reference_id":"tr_fetch_1","view":"full","select_path":"metrics.runway_months"}',
                ),
                ResponseCompleted(
                    response_id="resp_fetch_1",
                    usage={
                        "input_tokens": 6,
                        "output_tokens": 5,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
            [
                ResponseTextDelta(text="Fetched persisted result."),
                ResponseCompleted(
                    response_id="resp_fetch_2",
                    usage={
                        "input_tokens": 4,
                        "output_tokens": 7,
                        "reasoning_tokens": 0,
                    },
                    sources=[],
                ),
            ],
        ]
    )

    @_runtime_tool_handler
    async def _placeholder_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {"arguments": arguments}

    tool_defs = (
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
        tool_name="quant_deep_scan",
        output={
            "summary": "Heavy ledger export",
            "metrics": {"runway_months": 7.5, "avg_burn": 12_500},
        },
        summary="Heavy ledger export",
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
            "select_path": "metrics.runway_months",
        },
    )
    assert isinstance(non_reasoning_events[2], RuntimeToolEnd)
    assert non_reasoning_events[2].output == {
        "kind": "tool_result_fetch_result",
        "reference_id": "tr_fetch_1",
        "tool_name": "quant_deep_scan",
        "view": "full",
        "selected_path": "metrics.runway_months",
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
async def test_tool_result_fetch_rejects_evidence_ref_with_cursor_guidance() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop

    output = await ModelToolLoop(
        client=_FakeResponsesClient(streams=[]),
    )._execute_tool_result_fetch(
        {"reference_id": "v17", "view": "full"},
        metadata={"session_id": "sess-1"},
    )

    assert output["error_code"] == "evidence_ref_is_not_tool_result_reference"
    assert "ledger_transactions_query" in output["summary"]
    assert "pagination.next_cursor" in output["summary"]


def test_tool_frontier_fingerprint_ignores_volatile_call_ids() -> None:
    from vestry.runtime.loop.model_loop import _tool_frontier_fingerprint

    calls_a = [
        SimpleNamespace(
            effective_tool_name="tool_search",
            arguments={"exact": "market_fx_rates"},
        )
    ]
    calls_b = [
        SimpleNamespace(
            effective_tool_name="tool_search",
            arguments={"exact": "market_fx_rates"},
        )
    ]
    outputs_a = [
        {
            "type": "function_call_output",
            "call_id": "call-first",
            "output": '{"tool_ref":"market_fx_rates@1"}',
        }
    ]
    outputs_b = [
        {
            "type": "function_call_output",
            "call_id": "call-second",
            "output": '{"tool_ref":"market_fx_rates@1"}',
        }
    ]

    assert _tool_frontier_fingerprint(calls_a, outputs_a) == (
        _tool_frontier_fingerprint(calls_b, outputs_b)
    )
    assert _tool_frontier_fingerprint(calls_a, outputs_a) != (
        _tool_frontier_fingerprint(
            calls_b,
            [{**outputs_b[0], "output": '{"tool_ref":"different@1"}'}],
        )
    )
    assert _tool_frontier_fingerprint(calls_a, outputs_a) != (
        _tool_frontier_fingerprint(
            calls_b,
            [{**outputs_b[0], "id": "semantic-result-id"}],
        )
    )
