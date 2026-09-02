from __future__ import annotations

from uuid import uuid4

import pytest

from vestry.orchestrator.mission_tool_names import (
    FINANCIAL_MISSION_MANAGE_TOOL_NAME,
    FINANCIAL_MISSION_QUERY_TOOL_NAME,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tools_mission import make_financial_mission_tool_defs
from vestry.runtime.loop.context import TurnContextSnapshot


def _mission_tool_defs() -> tuple:
    return make_financial_mission_tool_defs(object())


def test_financial_tool_unions_project_as_deepseek_object_parameters() -> None:
    tool_defs = _mission_tool_defs()
    names = frozenset(
        {FINANCIAL_MISSION_QUERY_TOOL_NAME, FINANCIAL_MISSION_MANAGE_TOOL_NAME}
    )
    snapshot = compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=tool_defs),
        ToolPoolRequest(
            provider="deepseek",
            mode="financial_mission",
            enabled_tool_names=names,
        ),
    )

    declarations = snapshot.provider_tools()
    assert {item["name"] for item in declarations} == names
    assert all(item["parameters"]["type"] == "object" for item in declarations)
    assert (
        compile_tool_execution_snapshot(
            ToolRegistry(tool_defs=tool_defs),
            ToolPoolRequest(provider="deepseek", mode="chat"),
        ).provider_tools()
        == []
    )


def test_financial_mission_turn_opens_with_planning_only_tools() -> None:
    context = TurnContextSnapshot.from_chat_stream(
        run_id="chat-run-1",
        query="Break down last month's expenses",
        session_id="chat-session-1",
        provider="deepseek",
        provider_model="deepseek-chat",
        actor="user-1",
        active_ledger_id=str(uuid4()),
        enable_web_search=True,
        extra_metadata={
            "financial_mission_mode": "required",
            "turn_execution_kind": "financial_mission",
        },
    )

    request = context.tool_pool_request()
    assert request.mode == "financial_mission_planning"
    assert request.enabled_tool_names == frozenset(
        {FINANCIAL_MISSION_QUERY_TOOL_NAME, FINANCIAL_MISSION_MANAGE_TOOL_NAME}
    )


@pytest.mark.asyncio
async def test_claims_resolution_failure_publishes_a_model_recoverable_error() -> None:
    from dataclasses import replace

    from vestry.infrastructure.clients.responses_types import ResponseToolCall
    from vestry.runtime.loop.model_loop import ModelToolLoop

    tool_def = next(
        item
        for item in _mission_tool_defs()
        if item.name == FINANCIAL_MISSION_QUERY_TOOL_NAME
    )

    def _exploding_claims(_arguments):
        raise ValueError("claims resolution failed on purpose")

    exploding = replace(
        tool_def,
        catalog=replace(tool_def.catalog, resource_claims=_exploding_claims),
    )
    loop = ModelToolLoop(
        client=object(),
        tool_registry=compile_tool_execution_snapshot(
            ToolRegistry((exploding,)),
            ToolPoolRequest(mode="financial_mission"),
        ),
    )
    buffered = loop._buffer_tool_call(
        ResponseToolCall(
            call_id="claims-failure",
            tool_name=exploding.name,
            arguments='{"action": "by_session"}',
        ),
        metadata=None,
        index=0,
        provider_turn=0,
    )

    output = await buffered.handler({}, call_id="claims-failure")
    assert output["error"] is True
    assert output["kind"] == "tool_invocation_resolution_error"
    assert output["code"] == "resource_claims_resolution_failed"
    assert "claims resolution failed on purpose" in output["summary"]
