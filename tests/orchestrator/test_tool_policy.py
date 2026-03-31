from __future__ import annotations

from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
from vestry.orchestrator.tool_policy import (
    PermissionDecision,
    ToolPermissionContext,
    ToolPermissionRule,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import build_orchestrator_tool_pool_request


async def _noop_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def _context_for(tool_def: ToolDef) -> ToolPermissionContext:
    return ToolPermissionContext(
        call_id="call-1",
        tool_name=tool_def.name,
        arguments={},
        tool_def=tool_def,
        request_ctx=build_orchestrator_tool_pool_request(provider="xai", model="grok-test"),
    )


def test_default_policy_allows_read_only_tools() -> None:
    engine = build_default_tool_policy_engine()
    tool = ToolDef(
        name="quant_get_balance",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        description_builder="Get balance.",
    )

    decision = engine.evaluate(_context_for(tool))

    assert decision == PermissionDecision.allow()


def test_default_policy_asks_for_tools_requiring_user_interaction() -> None:
    engine = build_default_tool_policy_engine()
    tool = ToolDef(
        name="propose_transaction",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        description_builder="Prepare transaction proposal.",
        semantics=ToolSemanticsSpec(requires_user_interaction=True),
    )

    decision = engine.evaluate(_context_for(tool))

    assert decision.decision == "ask"
    assert decision.rule_id == "requires-user-interaction"


def test_policy_rules_can_deny_specific_tools() -> None:
    engine = build_default_tool_policy_engine(
        rules=(
            ToolPermissionRule(
                rule_id="deny-code-interpreter",
                tool_names=("code_interpreter",),
                decision="deny",
                reason="Code execution is disabled for this session.",
            ),
        )
    )
    tool = ToolDef(
        name="code_interpreter",
        input_schema={},
        handler=_noop_handler,
        description_builder="Execute code.",
        semantics=ToolSemanticsSpec(is_read_only=lambda _request: False),
    )

    decision = engine.evaluate(_context_for(tool))

    assert decision == PermissionDecision.deny(
        reason="Code execution is disabled for this session.",
        rule_id="deny-code-interpreter",
    )
