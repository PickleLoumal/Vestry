"""Exercise provider recovery at the real tool-loop/commit boundary."""

import pytest

from tests.test_model_tool_loop import (
    _FakeResponsesClient,
    _runtime_tool_handler,
    _tool_snapshot,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDone,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseToolCall,
)
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    ProviderRetryPolicy,
    RuntimeAssistantMessage,
    RuntimeCompleted,
    RuntimeReasoningWindowCompleted,
)
from vestry.runtime.loop.models import PendingTurnInput
from vestry.runtime.run_usage import run_usage_registry


def retry_policy():
    return ProviderRetryPolicy(
        max_attempts=2, base_delay_seconds=0, max_delay_seconds=0
    )


def answer(text="Done."):
    return [
        ResponseAssistantMessageDone(
            item_id="answer", phase="final_answer", text=text, output_index=0
        ),
        ResponseCompleted(response_id="final", usage={}),
    ]


@pytest.mark.asyncio
async def test_incomplete_generation_fails_without_replaying_committed_tools_or_steer():
    calls = []

    @_runtime_tool_handler
    async def lookup(arguments):
        calls.append(("lookup", arguments))
        return {"matched": True}

    @_runtime_tool_handler
    async def finish_work(arguments):
        calls.append(("finish_work", arguments))
        return {"prepared": True}

    committed = {"provider": "deepseek", "schema_version": 3, "input": []}
    failed = {"provider": "deepseek", "schema_version": 3, "input": ["uncommitted"]}
    client = _FakeResponsesClient(
        [
            [
                ResponseToolCall(call_id="read", tool_name="lookup", arguments="{}"),
                ResponseCompleted(
                    response_id="read-result", usage={}, continuation_state=committed
                ),
            ],
            [
                ResponseReasoningDelta(text="Unfinished reasoning"),
                ResponseCompleted(
                    response_id="truncated",
                    usage={"output_tokens": 7, "reasoning_tokens": 7},
                    usage_reported=True,
                    continuation_state=failed,
                    terminal_status="incomplete",
                    finish_reason="length",
                ),
            ],
            [
                ResponseToolCall(
                    call_id="finish", tool_name="finish_work", arguments="{}"
                ),
                ResponseCompleted(response_id="work-result", usage={}),
            ],
            answer(),
        ]
    )
    pending = [
        PendingTurnInput(
            client_user_message_id="steer-1",
            input=({"type": "text", "text": "Also handle the additional item."},),
        )
    ]

    async def drain():
        if pending:
            return (pending.pop(),)
        return ()

    run_id = "incomplete-recovery-usage"
    run_usage_registry.discard(run_id)
    checkpoints = []

    async def checkpoint(state):
        checkpoints.append(state)

    events = []
    # Codex ResponseIncomplete.retry_delay() is None: record usage and fail,
    # retaining the last accepted frontier instead of replaying generation.
    with pytest.raises(RuntimeError, match="incomplete: length"):
        async for e in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot(
                {"lookup": lookup, "finish_work": finish_work}
            ),
            provider_retry_policy=retry_policy(),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Handle an item."}],
            metadata={"provider": "deepseek", "run_id": run_id},
            pending_input_source=drain,
            extra_body={
                "provider_options": {"thinking": True, "reasoning_effort": "high"}
            },
            frontier_checkpoint_sink=checkpoint,
        ):
            events.append(e)

    assert calls == [("lookup", {})]
    assert len(client.create_calls) == 2
    assert client.create_calls[1]["previous_response_id"] == "read-result"
    assert client.create_calls[1]["continuation_state"] == committed
    assert checkpoints and all(
        c.previous_response_id != "truncated" for c in checkpoints
    )
    assert not any(isinstance(e, RuntimeCompleted) for e in events)
    usage = run_usage_registry.get(run_id)
    assert usage is not None
    assert usage.provider_attempts.started == 2
    assert usage.provider_attempts.completed == 1
    assert usage.provider_attempts.failed == 1
    assert usage.provider_attempts.retried == 0
    assert usage.provider_attempts.usage.output_tokens == 7
    run_usage_registry.discard(run_id)
    assert (
        sum(
            getattr(item, "client_user_message_id", None) == "steer-1"
            for item in checkpoints[-1].loop_state.response_items
        )
        == 1
    )
    truncated = [
        e
        for e in events
        if isinstance(e, RuntimeReasoningWindowCompleted) and e.status == "truncated"
    ]
    assert len(truncated) == 1
    assert truncated[0].provider_response_id == "truncated"
    assert truncated[0].reasoning_tokens == 7


@pytest.mark.asyncio
async def test_incomplete_generation_is_terminal_even_with_retry_budget():
    client = _FakeResponsesClient(
        [
            [
                ResponseAssistantMessageDone(
                    item_id=f"partial-{i}",
                    phase="final_answer",
                    text="Unfinished.",
                    output_index=0,
                ),
                ResponseCompleted(
                    response_id=f"incomplete-{i}",
                    usage={},
                    terminal_status="incomplete",
                    finish_reason="length",
                ),
            ]
            for i in range(2)
        ]
    )
    events = []
    with pytest.raises(RuntimeError, match="incomplete"):
        async for e in ModelToolLoop(
            client=client, provider_retry_policy=retry_policy()
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Work."}],
            metadata={"provider": "deepseek"},
        ):
            events.append(e)
    assert len(client.create_calls) == 1
    assert not any(isinstance(e, RuntimeCompleted) for e in events)
    assert (
        len(
            [
                e
                for e in events
                if isinstance(e, RuntimeAssistantMessage) and e.status == "retracted"
            ]
        )
        == 1
    )


@pytest.mark.asyncio
async def test_incomplete_call_cannot_execute_or_be_replayed():
    calls = []

    @_runtime_tool_handler
    async def mutate(arguments):
        calls.append(arguments)
        return {"changed": True}

    client = _FakeResponsesClient(
        [
            [
                ResponseToolCall(
                    call_id="uncommitted", tool_name="mutate", arguments="{}"
                ),
                ResponseCompleted(
                    response_id="incomplete",
                    usage={},
                    terminal_status="incomplete",
                    finish_reason="length",
                ),
            ],
            answer(),
            answer(),
        ]
    )
    from vestry.orchestrator.tool_contract import (
        ExecutionMode,
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
        ToolPermissionSpec,
        ToolRuntimeSpec,
    )

    write_def = ToolDef(
        name="mutate",
        input_schema={"type": "object", "properties": {}},
        handler=mutate,
        description_builder="Write external state",
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("external", "*", "write"),),
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
    )
    events = []
    with pytest.raises(RuntimeError, match="incomplete: length"):
        async for e in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"mutate": mutate}, tool_defs=(write_def,)),
            provider_retry_policy=retry_policy(),
        ).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Work."}],
            metadata={"provider": "deepseek"},
        ):
            events.append(e)
    assert calls == []
    assert len(client.create_calls) == 1
    assert not any(isinstance(event, RuntimeCompleted) for event in events)
