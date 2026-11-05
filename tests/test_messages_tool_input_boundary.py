"""Messages wire input uses the ordinary repairable tool-call boundary."""

from __future__ import annotations

import json
from dataclasses import replace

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
from vestry.orchestrator.tool_contract import ToolEvidenceSpec, ToolResultSpec
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    validate_tool_arguments,
)
from vestry.orchestrator.tool_outcome import ToolOutcomeKind
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tools.messages import make_messages_tools
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeCompleted,
    RuntimeToolEnd,
)

DATE_OPERATIONS = (
    ("find_chats", {}),
    ("read_messages", {"chat_guid": "synthetic-chat"}),
    ("search_messages", {"text": "synthetic query"}),
    ("count_message_activity", {}),
)


async def run_messages_call(operation, arguments, *, repair_arguments=None):
    tool = next(
        tool for tool in make_messages_tools() if tool.name == f"messages_{operation}"
    )
    steps = []
    inputs = []
    validate = tool.permissions.validate_input

    def validate_input(value):
        steps.append("validate")
        return validate(value)

    def permission(context):
        steps.append("permission")
        inputs.append(context.arguments)
        return PermissionDecision.allow()

    @_runtime_tool_handler
    async def handler(value):
        steps.append("handler")
        inputs.append(value)
        return {"ok": True}

    # Use the shipped input contract and the real admission/policy/scheduler
    # path; replace only discovery and native effects for this synthetic call.
    tool = replace(
        tool,
        catalog=replace(tool.catalog, exposure="direct"),
        permissions=replace(
            tool.permissions,
            validate_input=validate_input,
            check_permissions=permission,
        ),
        results=ToolResultSpec(),
        evidence=ToolEvidenceSpec(),
    )
    streams = [
        [
            ResponseToolCall(
                call_id="messages-call",
                tool_name=tool.name,
                arguments=json.dumps(arguments),
            ),
            ResponseCompleted(response_id="tool-turn", usage={}),
        ],
        [
            *assistant_message_events("Completed."),
            ResponseCompleted(response_id="answer", usage={}),
        ],
    ]
    if repair_arguments is not None:
        streams.insert(
            1,
            [
                ResponseToolCall(
                    call_id="messages-repair",
                    tool_name=tool.name,
                    arguments=json.dumps(repair_arguments),
                ),
                ResponseCompleted(response_id="repaired-turn", usage={}),
            ],
        )
    client = _FakeResponsesClient(streams=streams)
    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=_tool_snapshot({tool.name: handler}, tool_defs=(tool,)),
        ).run(model="test", input=[{"role": "user", "content": "Synthetic read."}])
    ]
    end = [event for event in events if isinstance(event, RuntimeToolEnd)][-1]
    assert any(isinstance(event, RuntimeCompleted) for event in events)
    output = json.loads(
        next(
            item["output"]
            for item in client.create_calls[1]["input"]
            if item.get("call_id") == "messages-call"
        )
    )
    return steps, inputs, end.outcome, output


@pytest.mark.asyncio
@pytest.mark.parametrize(("operation", "required"), DATE_OPERATIONS)
@pytest.mark.parametrize("date", ["2026-09-01T00:00:00Z", "2026-09-01T08:00:00+08:00"])
async def test_iso_dates_reach_permission_and_execution_after_one_validation(
    operation, required, date
):
    arguments = {**required, "from": date}
    steps, inputs, outcome, _ = await run_messages_call(operation, arguments)
    assert steps == ["validate", "permission", "handler"]
    assert inputs == [arguments, arguments]
    assert outcome.kind is ToolOutcomeKind.SUCCEEDED


@pytest.mark.asyncio
@pytest.mark.parametrize(("operation", "required"), DATE_OPERATIONS)
@pytest.mark.parametrize(
    ("dates", "path", "keyword"),
    [
        ({"from": "2026-09-01T00:00:00"}, "$.from", "timezone_aware"),
        (
            {"from": "2026-09-02T00:00:00Z", "to": "2026-09-01T00:00:00Z"},
            "$",
            "value_error",
        ),
    ],
)
async def test_typed_rejection_is_a_tool_result_before_permission_or_execution(
    operation, required, dates, path, keyword
):
    steps, inputs, outcome, output = await run_messages_call(
        operation, {**required, **dates}
    )
    assert steps == ["validate"] and inputs == []
    assert outcome.kind is ToolOutcomeKind.INPUT_REJECTED
    assert outcome.execution_state.value == "not_started"
    assert outcome.side_effect_state.value == "none"
    assert outcome.response_action.value == "repair_call"
    assert output["recovery"]["code"] == "schema_validation_failed"
    assert output["recovery"]["validation_path"] == path
    assert output["recovery"]["validation_keyword"] == keyword
    assert all(value not in json.dumps(output) for value in dates.values())


@pytest.mark.asyncio
@pytest.mark.parametrize(("operation", "required"), DATE_OPERATIONS)
@pytest.mark.parametrize("field", ["from", "to"])
async def test_missing_timezone_can_be_repaired_in_the_same_tool_loop(
    operation, required, field
):
    invalid = {**required, field: "2026-09-01T00:00:00"}
    repaired = {**required, field: "2026-09-01T00:00:00+08:00"}
    steps, inputs, outcome, error_output = await run_messages_call(
        operation, invalid, repair_arguments=repaired
    )
    assert steps == ["validate", "validate", "permission", "handler"]
    assert inputs == [repaired, repaired]
    assert outcome.kind is ToolOutcomeKind.SUCCEEDED
    assert error_output["recovery"]["validation_path"] == f"$.{field}"
    summary = error_output["summary"]
    assert "explicit timezone" in summary
    assert "Z for UTC" in summary and "+08:00" in summary
    assert "Preserve the intended timezone" in summary
    assert invalid[field] not in summary
    tool = next(
        tool for tool in make_messages_tools() if tool.name == f"messages_{operation}"
    )
    description = tool.input_schema["properties"][field]["description"]
    assert "A timezone is required" in description
    assert "Z for UTC" in description and "+08:00" in description


def test_schema_encoded_arrays_still_normalize_before_typed_validation():
    tool = next(
        tool
        for tool in make_messages_tools()
        if tool.name == "messages_search_messages"
    )
    assert validate_tool_arguments(
        tool, {"text": "receipt", "chat_guids": '["synthetic-chat"]'}
    ) == {"text": "receipt", "chat_guids": ["synthetic-chat"]}


@pytest.mark.parametrize(
    ("operation", "arguments"),
    [
        ("find_chats", {"limit": "20"}),
        ("find_chats", {"unread_only": 1}),
        ("find_chats", {"participants": [""]}),
        ("find_chats", {"participants": ["a"] * 21}),
        ("read_messages", {}),
        ("search_messages", {"text": ""}),
        ("search_messages", {"text": "receipt", "from": None}),
        ("search_messages", {"text": "receipt", "limit": 101}),
        ("send_message", {"text": "receipt"}),
        ("send_message", {"chat_guid": "chat", "recipients": ["a"], "text": "receipt"}),
        ("send_message", {"recipients": ["a"]}),
        ("send_message", {"recipients": ["a"], "attachments": []}),
        ("count_message_activity", {"limit": 20}),
        ("count_message_activity", {"chat_guids": []}),
        ("count_message_activity", {"interval": "hour"}),
        ("read_image", {"id": 123}),
    ],
)
def test_typed_owner_retains_reference_contract_rejections(operation, arguments):
    tool = next(
        tool for tool in make_messages_tools() if tool.name == f"messages_{operation}"
    )
    with pytest.raises(ToolInvocationResolutionError) as error:
        validate_tool_arguments(tool, arguments)
    assert error.value.code == "schema_validation_failed"
