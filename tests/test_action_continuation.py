"""Action execution remains possible across clarification and native recovery."""

import json

import pytest

from tests.support.responses import assistant_message_events
from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_commands import command_harness
from tests.test_clarification_recovery import question_args
from tests.test_model_tool_loop import (
    _FakeResponsesClient,
    _runtime_tool_handler,
    _tool_snapshot,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.ask_user_question import ask_user_question_handler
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
from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
from vestry.orchestrator.tools.spec import (
    _ASK_USER_QUESTION_TOOL,
    _ask_user_question_tool_def,
)
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeTextDelta,
    RuntimeToolPermissionRequest,
)


def action_tools(proposals, *, clarification_handler=ask_user_question_handler):
    """Real input schemas and Q&A handler; substitute ONLY the ledger write."""
    schemas, _ = command_harness(
        None, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    schema = next((s for s in schemas if s["name"] == "transaction.insert"))

    @_runtime_tool_handler
    async def propose(arguments):
        proposals.append(arguments)
        return {
            "summary": "Draft awaiting approval",
            "proposal_group": {"group_id": "dry-run-proposal", "status": "pending"},
            "answer_part": {"type": "proposal_ref", "group_id": "dry-run-proposal"},
            "answer_token": "[proposal:dry-run-proposal]",
        }

    proposal = ToolDef(
        name="vql_propose",
        input_schema=schema["parameters"],
        handler=propose,
        permissions=ToolPermissionSpec(check_permissions=lambda _: "allow"),
        description_builder=schema["description"],
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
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
    )
    question = _ask_user_question_tool_def(
        _ASK_USER_QUESTION_TOOL, handler=_runtime_tool_handler(clarification_handler)
    )
    return (proposal, question)


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal_status", ["completed"])
async def test_clarification_then_empty_or_truncated_response_can_still_propose(
    terminal_status,
):
    rows = [
        {
            "type": "expense",
            "amount": amount,
            "currency": "CNY",
            "source_account_id": "account",
            "category_id": category,
            "description": description,
            "date": "2026-09-12",
            "tags": ["Daily Expenses"],
        }
        for amount, category, description in [
            (190, "social", "和gyx晚餐"),
            (184, "dining", "深圳午餐"),
        ]
    ]
    client = _FakeResponsesClient(
        [
            [
                ResponseToolCall(
                    call_id="clarify",
                    tool_name="ask_user_question",
                    arguments=json.dumps(question_args()),
                ),
                ResponseCompleted(response_id="question", usage={}),
            ],
            [
                ResponseCompleted(
                    response_id="empty",
                    usage={},
                    terminal_status=terminal_status,
                    finish_reason="length"
                    if terminal_status == "incomplete"
                    else "stop",
                )
            ],
            [
                ResponseToolCall(
                    call_id="propose",
                    tool_name="vql_propose",
                    arguments=json.dumps({"rows": rows}),
                ),
                ResponseCompleted(response_id="proposal", usage={}),
            ],
            [
                *assistant_message_events("Review the prepared change."),
                ResponseCompleted(response_id="final", usage={}),
            ],
        ]
    )
    proposals = []
    definitions = action_tools(proposals)
    permissions = InMemoryToolPermissionStore()
    checkpoints = []

    async def save(frontier):
        checkpoints.append(frontier)

    events = []
    async for event in ModelToolLoop(
        client=client,
        tool_registry=_tool_snapshot(
            {d.name: d.handler for d in definitions}, tool_defs=definitions
        ),
        tool_permission_store=permissions,
    ).run(
        model="test-model",
        input=[{"role": "user", "content": "请记这两笔账"}],
        metadata={
            "provider": "glm",
            "actor": "test",
            "session_id": "action",
            "run_id": "action",
            "original_query": "请记这两笔账",
        },
        frontier_checkpoint_sink=save,
    ):
        events.append(event)
        if isinstance(event, RuntimeToolPermissionRequest):
            permissions.resolve(
                session_id="action",
                actor="test",
                call_id=event.call_id,
                approved=True,
                answers={event.arguments["questions"][0]["question_id"]: "社交"},
            )
    assert len(proposals) == 1
    assert proposals[0]["rows"] == rows
    assert all((call["tool_choice"] != "none" for call in client.create_calls))
    assert [e.text for e in events if isinstance(e, RuntimeTextDelta)] == [
        "Review the prepared change."
    ]
    assert checkpoints[-1].loop_state.empty_response_count == 0
    assert len([e for e in events if isinstance(e, RuntimeToolPermissionRequest)]) == 1
