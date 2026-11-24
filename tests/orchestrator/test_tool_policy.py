from __future__ import annotations

from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ToolCatalogSpec,
    ToolDef,
    ToolPermissionSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import (
    AutomationToolPolicyEngine,
    PermissionDecision,
    ToolPermissionContext,
    ToolPermissionRule,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    build_vestry_loop_tool_pool_request,
)


async def _noop_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def _context_for(tool_def: ToolDef) -> ToolPermissionContext:
    return ToolPermissionContext(
        call_id="call-1",
        tool_name=tool_def.name,
        arguments={},
        tool_def=tool_def,
        request_ctx=build_vestry_loop_tool_pool_request(
            provider="xai", model="grok-test"
        ),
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


def test_registered_analysis_tools_use_the_session_policy():
    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    tools = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    policy = build_default_tool_policy_engine()
    restricted = build_default_tool_policy_engine(
        rules=(
            ToolPermissionRule(
                rule_id="session-rule", tool_names=("analysis_exec",), decision="deny"
            ),
        ),
    )
    execute, control = map(_context_for, tools)
    assert (
        policy.evaluate(execute)
        == policy.evaluate(control)
        == PermissionDecision.allow()
    )
    assert restricted.evaluate(execute).rule_id == "session-rule"
    assert restricted.evaluate(control) == PermissionDecision.allow()


def test_policy_uses_permission_class_not_execution_mode() -> None:
    workspace = ToolDef(
        name="analysis_exec",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.WORKSPACE_WRITE),
    )
    external = ToolDef(
        name="ledger_write",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        catalog=ToolCatalogSpec(permission_class="write"),
    )
    engine = build_default_tool_policy_engine()

    assert engine.evaluate(_context_for(workspace)) == PermissionDecision.allow()
    decision = engine.evaluate(_context_for(external))
    assert decision.decision == "ask"
    assert decision.rule_id == "mutating-tool"

    assert (
        AutomationToolPolicyEngine().evaluate(_automation_context(workspace))
        == PermissionDecision.allow()
    )
    automation_external = AutomationToolPolicyEngine().evaluate(
        _automation_context(external)
    )
    assert automation_external.decision == "ask"
    assert automation_external.rule_id == "automation-grant-required"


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
                rule_id="deny-external-export",
                tool_names=("external_export",),
                decision="deny",
                reason="External export is disabled for this session.",
            ),
        )
    )
    tool = ToolDef(
        name="external_export",
        input_schema={},
        handler=_noop_handler,
        description_builder="Export data.",
        catalog=ToolCatalogSpec(permission_class="write"),
    )

    decision = engine.evaluate(_context_for(tool))

    assert decision == PermissionDecision.deny(
        reason="External export is disabled for this session.",
        rule_id="deny-external-export",
    )


def _automation_context(
    tool_def: ToolDef,
    *,
    arguments: dict[str, object] | None = None,
    grants: tuple[dict[str, object], ...] = (),
) -> ToolPermissionContext:
    return ToolPermissionContext(
        call_id="automation-call-1",
        tool_name=tool_def.name,
        arguments=arguments or {},
        tool_def=tool_def,
        request_ctx=ToolPoolRequest(
            provider="xai",
            model="grok-test",
            route="vestry_loop",
            mode="automation",
            enabled_tool_names=frozenset({tool_def.name}),
            automation_id="automation-1",
            automation_user_id="tenant-1",
            automation_grants=grants,
        ),
    )


def test_automation_policy_allows_matching_mutating_grant() -> None:
    tool = ToolDef(
        name="dream_profile_commit",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        catalog=ToolCatalogSpec(permission_class="write"),
    )
    engine = AutomationToolPolicyEngine()

    decision = engine.evaluate(
        _automation_context(
            tool,
            grants=(
                {
                    "tool_name": tool.name,
                    "actions": ["invoke"],
                    "resource_scope": {"user_id": "tenant-1"},
                },
            ),
        )
    )

    assert decision.decision == "allow"
    assert decision.rule_id == "automation-grant"


def test_automation_policy_rejects_grant_without_invoke_action() -> None:
    tool = ToolDef(
        name="write_account_note",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        catalog=ToolCatalogSpec(permission_class="write"),
    )

    decision = AutomationToolPolicyEngine().evaluate(
        _automation_context(
            tool,
            grants=(
                {
                    "tool_name": tool.name,
                    "actions": [],
                    "resource_scope": {},
                },
            ),
        )
    )

    assert decision.decision == "ask"
    assert decision.rule_id == "automation-grant-required"


def test_automation_policy_denies_read_only_tool_outside_empty_allowlist() -> None:
    tool = ToolDef(
        name="quant_get_balance",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
    )
    context = ToolPermissionContext(
        call_id="automation-call-1",
        tool_name=tool.name,
        arguments={},
        tool_def=tool,
        request_ctx=ToolPoolRequest(
            provider="xai",
            model="grok-test",
            route="vestry_loop",
            mode="automation",
            automation_id="automation-1",
            automation_user_id="tenant-1",
        ),
    )

    decision = AutomationToolPolicyEngine().evaluate(context)

    assert decision.decision == "deny"
    assert decision.rule_id == "automation-tool-not-enabled"


def test_automation_policy_asks_when_resource_scope_does_not_match() -> None:
    tool = ToolDef(
        name="write_account_note",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        catalog=ToolCatalogSpec(permission_class="write"),
    )
    engine = AutomationToolPolicyEngine()

    decision = engine.evaluate(
        _automation_context(
            tool,
            arguments={"account_id": "account-2"},
            grants=(
                {
                    "tool_name": tool.name,
                    "resource_scope": {"account_id": ["account-1"]},
                },
            ),
        )
    )

    assert decision.decision == "ask"
    assert decision.rule_id == "automation-grant-required"


def test_automation_grant_cannot_override_explicit_tool_denial() -> None:
    tool = ToolDef(
        name="dangerous_write",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        catalog=ToolCatalogSpec(permission_class="write"),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _context: PermissionDecision.deny(
                reason="Globally disabled",
                rule_id="global-deny",
            )
        ),
    )
    engine = AutomationToolPolicyEngine()

    decision = engine.evaluate(
        _automation_context(
            tool,
            grants=(({"tool_name": tool.name, "resource_scope": {}}),),
        )
    )

    assert decision.rule_id == "global-deny"


def test_automation_passthrough_checker_cannot_bypass_grant_requirement() -> None:
    tool = ToolDef(
        name="future_mutating_tool",
        input_schema={"type": "object", "properties": {}},
        handler=_noop_handler,
        catalog=ToolCatalogSpec(permission_class="write"),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _context: PermissionDecision.passthrough(
                reason="No global decision",
                rule_id="global-passthrough",
            )
        ),
    )

    decision = AutomationToolPolicyEngine().evaluate(_automation_context(tool))

    assert decision.decision == "ask"
    assert decision.rule_id == "automation-grant-required"
