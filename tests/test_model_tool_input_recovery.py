"""Model-authored argument defects stay inside the native tool result cycle."""

from __future__ import annotations

import json

import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import (
    _FakeResponsesClient,
    _runtime_tool_handler,
    _tool_snapshot,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.tool_contract import ExecutionMode, ToolRuntimeSpec
from vestry.orchestrator.tool_outcome import ToolOutcomeKind
from vestry.runtime.loop.model_loop import (
    LoopProgressPolicy,
    ModelToolLoop,
    RuntimeCompleted,
    RuntimeToolEnd,
)

_PREFIX = '{"values":['
_LONG_INVALID = _PREFIX + " " * (5294 - len(_PREFIX) - 2) + "1 2]}"


@pytest.mark.asyncio
@pytest.mark.parametrize("wire_name", ["calculate", "unknown_capability"])
@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        (_LONG_INVALID, "invalid_arguments_json"),
        ('{"amount":1\n"currency":"HKD"}', "invalid_arguments_json"),
        ("[]", "invalid_arguments_envelope"),
        ("null", "invalid_arguments_envelope"),
    ],
    ids=["long-missing-comma", "multiline-missing-comma", "array", "null"],
)
async def test_invalid_call_is_repairable_without_replaying_valid_sibling(
    wire_name: str, arguments: str, code: str
) -> None:
    executed: list[dict] = []

    @_runtime_tool_handler
    async def calculate(arguments):
        executed.append(arguments)
        return {"result": arguments["amount"]}

    client = _FakeResponsesClient(
        streams=[
            [
                ResponseToolCall(
                    call_id="valid-sibling",
                    tool_name="calculate",
                    arguments='{"amount": 100}',
                ),
                ResponseToolCall(
                    call_id="invalid", tool_name=wire_name, arguments=arguments
                ),
                ResponseCompleted(response_id="batch", usage={"input_tokens": 10}),
            ],
            [
                ResponseToolCall(
                    call_id="corrected",
                    tool_name="calculate",
                    arguments='{"amount": 80}',
                ),
                ResponseCompleted(response_id="correction", usage={}),
            ],
            [
                *assistant_message_events("Analysis complete."),
                ResponseCompleted(response_id="answer", usage={}),
            ],
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({"calculate": calculate})
        ).run(model="test", input=[{"role": "user", "content": "Stress test."}])
    ]
    assert executed == [{"amount": 100}, {"amount": 80}]
    failed = next(
        event
        for event in events
        if isinstance(event, RuntimeToolEnd) and event.call_id == "invalid"
    )
    assert failed.outcome.kind == ToolOutcomeKind.INPUT_REJECTED
    assert failed.outcome.execution_state.value == "not_started"
    assert failed.outcome.side_effect_state.value == "none"
    assert failed.outcome.response_action.value == "repair_call"
    outputs = client.create_calls[1]["input"]
    error = json.loads(
        next(x["output"] for x in outputs if x.get("call_id") == "invalid")
    )
    assert error["retryable"] is True
    recovery = error["recovery"]
    assert recovery["code"] == code and recovery["validation_path"] == "$"
    if arguments == _LONG_INVALID:
        assert recovery["line"] == 1 and recovery["column"] == 5295
        assert recovery["position"] == 5294
    terminal = next(event for event in events if isinstance(event, RuntimeCompleted))
    assert terminal.usage["input_tokens"] == 10
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1
    calls = [x for x in terminal.response_items if x.type == "function_call"]
    assert next(x.arguments for x in calls if x.call_id == "invalid") == arguments
    result_ids = [
        x.call_id for x in terminal.response_items if x.type == "function_call_output"
    ]
    assert result_ids == ["valid-sibling", "invalid", "corrected"]


@pytest.mark.asyncio
@pytest.mark.parametrize("empty_closeout", [False, True])
async def test_repeated_invalid_arguments_use_existing_progress_bound(
    empty_closeout,
) -> None:
    executed = []

    @_runtime_tool_handler
    async def calculate(arguments):
        executed.append(arguments)
        return {"result": 1}

    client = _FakeResponsesClient(
        streams=[
            *[
                [
                    ResponseToolCall(
                        call_id=f"bad-{index}",
                        tool_name="calculate",
                        arguments='{"amount":',
                    ),
                    ResponseCompleted(response_id=f"attempt-{index}", usage={}),
                ]
                for index in range(2)
            ],
            [ResponseCompleted(response_id="empty", usage={})]
            if empty_closeout
            else [
                *assistant_message_events("The calculation is unavailable."),
                ResponseCompleted(response_id="answer", usage={}),
            ],
        ]
    )
    stream = ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot({"calculate": calculate}),
        progress_policy=LoopProgressPolicy(
            max_provider_turns=20, max_empty_responses=1
        ),
    ).run(model="test", input=[{"role": "user", "content": "Calculate."}])
    if empty_closeout:
        with pytest.raises(RuntimeError, match="no complete action or answer"):
            async for _ in stream:
                pass
    else:
        events = [event async for event in stream]
        assert any(isinstance(event, RuntimeCompleted) for event in events)
    assert executed == []
    assert len(client.create_calls) == 3
    assert client.create_calls[-1]["tool_choice"] == "none"


@pytest.mark.asyncio
@pytest.mark.parametrize("resume_between_states", [False, True])
async def test_alternating_rejected_constraints_stop_after_revisiting_prior_work(
    resume_between_states,
):
    from vestry.orchestrator.tool_contract import ToolDef
    from vestry.runtime.loop_state import ResponsesLoopState

    @_runtime_tool_handler
    async def calculate(_arguments):
        pytest.fail("Rejected constraints must never execute")

    registry = _tool_snapshot(
        {"calculate": calculate},
        tool_defs=(
            ToolDef(
                name="calculate",
                handler=calculate,
                description_builder="Calculate.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "amount": {
                            "type": "integer",
                            "enum": [1, 2],
                        }
                    },
                    "required": ["amount"],
                },
            ),
        ),
    )
    streams = [
        [
            ResponseToolCall(
                call_id=f"call-{index}", tool_name="calculate", arguments=arguments
            ),
            ResponseCompleted(response_id=f"attempt-{index}", usage={}),
        ]
        for index, arguments in enumerate(
            [
                '{"amount":"bad"}',
                '{"amount":3}',
                '{"amount":"bad"}',
                '{"amount":3}',
            ]
        )
    ]
    streams.append(
        [
            *assistant_message_events("Unable to complete the calculation."),
            ResponseCompleted(response_id="answer", usage={}),
        ]
    )
    client = _FakeResponsesClient(streams=streams)
    committed = []

    class Restart(Exception):
        pass

    async def persist(state):
        committed.append(state)
        if resume_between_states and len(committed) == 2:
            raise Restart

    async def consume(**kwargs):
        return [
            event
            async for event in ModelToolLoop(
                client=client,
                tool_registry=registry,
                progress_policy=LoopProgressPolicy(
                    max_provider_turns=20, max_empty_responses=2
                ),
            ).run(model="test", metadata={"run_id": "cycling"}, **kwargs)
        ]

    try:
        await consume(
            input=[{"role": "user", "content": "Calculate."}],
            frontier_checkpoint_sink=persist,
        )
    except Restart:
        state = committed[-1]
        restored = ResponsesLoopState.model_validate_json(
            state.loop_state.model_dump_json()
        )
        await consume(
            input=state.next_input,
            resume_state=restored.to_payload(),
            previous_response_id=state.previous_response_id,
            continuation_state=state.continuation_state,
        )
    assert len(client.create_calls) == 5
    assert client.create_calls[-1]["tool_choice"] == "none"
    assert committed[1].loop_state.empty_response_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("progress", ["new_result", "accepted_steer"])
async def test_new_work_or_user_steer_allows_a_legitimate_revisit(progress):
    from vestry.runtime.loop.models import PendingTurnInput

    executed = []

    @_runtime_tool_handler
    async def calculate(arguments):
        executed.append(arguments["value"])
        return {"result": arguments["value"]}

    values = [1, 2, 1, 3 if progress == "new_result" else 2, 1]
    streams = [
        [
            ResponseToolCall(
                call_id=f"call-{index}",
                tool_name="calculate",
                arguments=json.dumps({"value": value}),
            ),
            ResponseCompleted(response_id=f"attempt-{index}", usage={}),
        ]
        for index, value in enumerate(values)
    ]
    streams.append(
        [
            *assistant_message_events("Completed the requested comparison."),
            ResponseCompleted(response_id="answer", usage={}),
        ]
    )
    client = _FakeResponsesClient(streams=streams)

    async def pending_input_source():
        if progress == "accepted_steer" and len(executed) == 3:
            return (
                PendingTurnInput(
                    client_user_message_id="repeat-request",
                    input=(
                        {"type": "text", "text": "Please repeat the comparison once."},
                    ),
                ),
            )
        return ()

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"calculate": calculate}),
            progress_policy=LoopProgressPolicy(max_provider_turns=8),
        ).run(
            model="test",
            input=[{"role": "user", "content": "Compare."}],
            pending_input_source=pending_input_source,
        )
    ]
    assert executed == values
    assert sum(isinstance(event, RuntimeCompleted) for event in events) == 1


@pytest.mark.asyncio
async def test_malformed_write_never_reaches_permission_or_business_handler() -> None:
    from unittest.mock import Mock

    from vestry.orchestrator.tool_contract import (
        ResourceClaim,
        ToolCatalogSpec,
        ToolDef,
    )

    @_runtime_tool_handler
    async def write_record(_arguments):
        pytest.fail("Malformed call entered the write handler")

    policy = Mock()
    policy.evaluate.side_effect = AssertionError("Malformed call requested permission")
    loop = ModelToolLoop(
        client=_FakeResponsesClient(streams=[]),
        tool_registry=_tool_snapshot(
            {"write_record": write_record},
            tool_defs=(
                ToolDef(
                    name="write_record",
                    input_schema={"type": "object", "properties": {}},
                    handler=write_record,
                    description_builder="Write a record.",
                    catalog=ToolCatalogSpec(
                        permission_class="write",
                        resource_claims=(ResourceClaim("test_record", "*", "write"),),
                    ),
                    runtime=ToolRuntimeSpec(
                        execution_mode=ExecutionMode.EXTERNAL_WRITE
                    ),
                ),
            ),
        ),
        tool_policy_engine=policy,
    )
    call = await loop._buffer_tool_call(
        ResponseToolCall(
            call_id="malformed-write", tool_name="write_record", arguments='{"x":'
        ),
        metadata=None,
        index=0,
        provider_turn=0,
        advertised_names=loop._resolved_tools().function_names,
    )
    outcome = await call.handler(call.arguments, call_id=call.call_id)
    assert outcome.kind == ToolOutcomeKind.INPUT_REJECTED
    assert outcome.side_effect_state.value == "none"
    assert call.permission is None
    policy.evaluate.assert_not_called()


@pytest.mark.asyncio
async def test_repeated_sandbox_query_error_uses_same_progress_policy():
    @_runtime_tool_handler
    async def run_query(_arguments):
        return {
            "error": True,
            "status": "failed",
            "ledger_errors": [
                {"type": "ToolInputRepairError", "message": "Unknown VQL field 'date'"}
            ],
        }

    client = _FakeResponsesClient(
        streams=[
            *[
                [
                    ResponseToolCall(
                        call_id=f"call-{i}",
                        tool_name="analysis_exec",
                        arguments='{"cmd":"python same_query.py"}',
                    ),
                    ResponseCompleted(response_id=f"batch-{i}", usage={}),
                ]
                for i in range(2)
            ],
            [
                *assistant_message_events("Query failed before posting."),
                ResponseCompleted(response_id="answer", usage={}),
            ],
        ]
    )
    events = [
        e
        async for e in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({"analysis_exec": run_query}),
            progress_policy=LoopProgressPolicy(
                max_provider_turns=20, max_empty_responses=1
            ),
        ).run(model="test", input=[{"role": "user", "content": "Run query."}])
    ]
    assert client.create_calls[-1]["tool_choice"] == "none"
    assert any(isinstance(e, RuntimeCompleted) for e in events)
