from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn


@pytest.mark.asyncio
@pytest.mark.parametrize("account_id", [None, "explicit-id", "unresolved-name"])
async def test_turn_compilation_preserves_the_authored_vql_plan(account_id):
    import json

    from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec

    handler = AsyncMock(return_value={"ok": True})
    tool = ToolDef(
        name="analysis_exec",
        handler=handler,
        input_schema={
            "type": "object",
            "additionalProperties": False,
            "properties": {"cmd": {"type": "string"}},
            "required": ["cmd"],
        },
        display=ToolDisplaySpec(capability_kind="command"),
    )
    registry = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    scoped = compile_tool_snapshot_for_turn(
        registry, request_metadata={"mentioned_account_ids": ["mentioned-id"]}
    )
    arguments = {
        "cmd": "query("
        + json.dumps(
            {
                "queries": [
                    {
                        "name": "account",
                        "domain": "account",
                        "view": "default",
                    }
                ],
                "views": [
                    {
                        "name": "selected",
                        "source": "account",
                        "where": [{"field": "id", "op": "eq", "value": account_id}],
                    }
                ]
                if account_id
                else [],
            }
        )
        + ")"
    }
    await scoped.handlers["analysis_exec"](arguments)
    handler.assert_awaited_once_with(arguments)


def test_account_mention_identity_is_in_the_session_environment():
    from vestry.runtime.loop.execution import _derive_session_environment

    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-mentions",
        query="Review @HSBC One",
        session_id="session",
        provider="xai",
        provider_model="grok-test",
        actor="dev-token",
        mentions=[{"type": "account", "id": "acc-ctx-1", "label_snapshot": "HSBC One"}],
    )
    environment = _derive_session_environment(context)
    assert environment.mentions[0]["id"] == "acc-ctx-1"
