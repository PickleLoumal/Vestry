"""Goal intents use native VQL schemas and the existing card boundary."""

from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
)
from tests.support.vql_commands import invoke_proposal
from tests.test_loop_execution import _execution_context
from vestry.application.services.ledger_commands.approval_catalog import (
    PROPOSAL_COMMANDS,
)
from vestry.application.services.ledger_commands.service import LedgerCommandService
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.application.services.vql import build_catalog
from vestry.orchestrator.prompts.fragments import SystemPromptInputs
from vestry.orchestrator.prompts.fragments.permissions import (
    render_permissions_fragment,
)
from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.orchestrator.tool_policy import (
    AutomationToolPolicyEngine,
    ToolPermissionContext,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_result_store import project_model_output
from vestry.orchestrator.tools.registry import create_tool_registry
from vestry.orchestrator.tools.vql import make_vql_proposal_tool
from vestry.prompts.registry import get_prompt
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import AgentTurnExecutor, _derive_permission_summary


def proposal_tool():
    return make_vql_proposal_tool(
        None, ProposalService(store=InMemoryProposalStore(), executors={})
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "expected_status"), [("manual", "pending"), ("approve_for_me", "approved")]
)
async def test_goal_proposal_keeps_one_card_approval_boundary(mode, expected_status):
    execute = AsyncMock(return_value={"goal_id": "test-goal"})
    service = ProposalService(
        store=InMemoryProposalStore(), executors={"create_goal": execute}
    )
    tool = make_vql_proposal_tool(None, service)
    registry = compile_tool_execution_snapshot(ToolRegistry((tool,)))
    executor = AgentTurnExecutor(
        tool_registry=registry,
        proposal_service=service,
        system_prompt_builder=build_unified_system_prompt,
    )
    context = _execution_context()
    turn = TurnContextSnapshot.from_turn_request(context.request)
    await service.set_approval_mode(actor=turn.actor, mode=mode)
    request = await executor.prepare_tool_pool(context.request, context.provider)
    admitted = await executor._prepare_admitted_turn(
        context=replace(context, tool_pool_request=request), turn_context=turn
    )
    assert get_prompt("strategist/ledger-workflows-v1") in admitted.system_prompt
    assert tool.name in admitted.tool_registry.prepared_provider_tools().function_names
    summary = _derive_permission_summary(admitted.tool_registry)
    assert "vql_propose" in summary.ledger_tools
    fragment = render_permissions_fragment(SystemPromptInputs(permissions=summary))
    assert "approval card" in fragment
    assert "proposal_state" in fragment
    assert "saved approval preference" in " ".join(
        tool.render_tool()["description"].split()
    )
    assert tool.display.interaction_kind == "proposal"
    assert tool.results.model_view == "interaction_ref"

    result = await invoke_proposal(
        tool,
        {
            "domain": "goal",
            "action": "define",
            "parameters": {
                "action": "create",
                "definition": {
                    "title": "Emergency fund",
                    "effective_from": "2026-08-08",
                    "funding_plan": {"currency": "HKD", "target_amount": "10000"},
                },
            },
        },
        session_id=context.request.session_id,
        actor=turn.actor,
        auto_approval_grant=admitted.tool_registry.request.auto_approval_grant,
    )
    state = project_model_output(result, tool.results.model_view)["proposal_state"]
    assert state["status"] == result["proposal_group"]["status"] == expected_status
    if expected_status == "pending":
        assert state["next_action"] == "await_card_approval"
        execute.assert_not_awaited()
    else:
        assert "next_action" not in state
        execute.assert_awaited_once()


def test_goal_actions_are_domain_commands_with_resolvable_schemas():
    commands = [d for d in PROPOSAL_COMMANDS if d.domain == "goal"]
    assert {d.action for d in commands} == {
        "define",
        "transition",
        "funding",
        "transfer",
        "archive",
    }
    for command in commands:
        Draft202012Validator.check_schema(command.parameters.model_json_schema())
    Draft202012Validator.check_schema(proposal_tool().input_schema)
    catalog = build_catalog(None)
    assert {r.view for r in catalog if r.domain == "goal"} >= {
        "default",
        "funding",
        "rules",
        "factors",
        "health",
        "catalog",
    }


@pytest.mark.parametrize(
    "action,parameters",
    [
        (
            "define",
            {
                "action": "create",
                "definition": {
                    "title": "Emergency fund",
                    "effective_from": "2026-08-08",
                    "funding_plan": {"currency": "HKD", "target_amount": "10000"},
                },
            },
        ),
        ("funding", {"action": "bind", "goal_id": "goal", "funding_mode": "virtual"}),
        (
            "funding",
            {
                "action": "rebind",
                "goal_id": "goal",
                "funding_mode": "existing",
                "existing_account_id": "account",
                "reason": "Move funding",
                "funds_disposition": "transfer",
            },
        ),
        ("funding", {"action": "unbind", "goal_id": "goal", "reason": "Close funding"}),
        (
            "transition",
            {"goal_id": "goal", "to_state": "paused", "reason": "Pause contributions"},
        ),
    ],
)
def test_valid_goal_intent_agrees_between_public_schema_and_domain_parser(
    action, parameters
):
    request = {"domain": "goal", "action": action, "parameters": parameters}
    Draft202012Validator(proposal_tool().input_schema).validate(request)
    command, parsed = LedgerCommandService(None).parse(request)
    assert command.action == action
    assert parsed is not None


@pytest.mark.parametrize(
    "action,parameters",
    [
        (
            "define",
            {
                "action": "create",
                "goal_id": "goal",
                "definition": {
                    "title": "Invalid",
                    "effective_from": "2026-08-08",
                    "funding_plan": {"currency": "HKD"},
                },
            },
        ),
        (
            "define",
            {
                "action": "revise",
                "definition": {
                    "title": "Invalid",
                    "effective_from": "2026-08-08",
                    "funding_plan": {"currency": "HKD"},
                },
            },
        ),
        ("funding", {"action": "bind", "goal_id": "goal", "funding_mode": "existing"}),
        ("funding", {"action": "unbind", "goal_id": "goal", "funding_mode": "virtual"}),
        (
            "transfer",
            {
                "action": "contribute",
                "goal_id": "goal",
                "amount": 100.0,
                "source_account_id": "account",
            },
        ),
        (
            "transfer",
            {
                "action": "release",
                "goal_id": "goal",
                "amount": "100",
                "source_account_id": "account",
                "destination_account_id": "other",
            },
        ),
        ("archive", {"goal_id": "goal", "fx_overrides": {"source": {}}}),
    ],
)
def test_invalid_goal_intent_is_rejected_before_preparation(action, parameters):
    request = {"domain": "goal", "action": action, "parameters": parameters}
    command = next(
        c for c in PROPOSAL_COMMANDS if c.domain == "goal" and c.action == action
    )
    assert list(
        Draft202012Validator(command.describe()["parameters"]).iter_errors(parameters)
    )
    with pytest.raises(ValidationError):
        LedgerCommandService(None).parse(request)


def test_goal_reads_and_writes_use_one_native_registry():
    registry = create_tool_registry(
        analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        proposal_service=ProposalService(store=InMemoryProposalStore(), executors={}),
    )
    snapshot = compile_tool_execution_snapshot(registry)
    ledger = {t.name for t in snapshot.tool_defs if t.catalog.namespace == "ledger"}
    assert ledger == {"vql_describe", "vql_query", "vql_propose", "vql_write"}
    direct = {
        t["name"] for t in snapshot.provider_tools() if t.get("type") == "function"
    }
    assert {"analysis_exec", "analysis_write"} <= direct
    assert "vql_propose" in direct
    assert registry.get("vql_propose").catalog.exposure == "direct"


def test_direct_vql_proposal_accepts_factor_goal_without_dedicated_goal_tools():
    from vestry.orchestrator.tool_invocation import resolve_effective_tool_call
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    target = proposal_tool()
    registry = ToolRegistry((target,))
    payload = {
        "domain": "goal",
        "action": "define",
        "parameters": {
            "action": "create",
            "definition": {
                "title": "Savings rate",
                "effective_from": "2026-08-09",
                "factors": [
                    {
                        "metric_key": "savings_rate_percent",
                        "scope": {"type": "ledger"},
                        "window": {"kind": "trailing_months", "months": 3},
                        "presentation_role": "primary",
                        "health_effect": "required",
                        "direction": "at_least",
                        "healthy_boundary": "20",
                        "critical_boundary": "10",
                    }
                ],
            },
        },
    }
    snapshot = compile_tool_execution_snapshot(
        registry, ToolPoolRequest(provider="xai")
    )
    resolved = resolve_effective_tool_call(
        call_id="goal",
        wire_tool_name=target.name,
        wire_arguments={**payload, "activity_title": "Propose a savings goal"},
        snapshot=snapshot,
        advertised_names=snapshot.prepared_provider_tools().function_names,
        runtime_state=ToolRuntimeState(),
    )
    assert resolved.effective_tool_name == "vql_propose"
    assert resolved.arguments == payload


def test_automation_grant_prepares_card_without_direct_execution():
    tool = proposal_tool()
    request = ToolPoolRequest(
        route="vestry_loop",
        mode="automation",
        enabled_tool_names=frozenset({tool.name}),
        automation_id="automation",
        automation_user_id="owner",
        automation_grants=(
            {"tool_name": tool.name, "actions": ["invoke"], "resource_scope": {}},
        ),
    )
    decision = AutomationToolPolicyEngine().evaluate(
        ToolPermissionContext(
            call_id="goal",
            tool_name=tool.name,
            arguments={"domain": "goal", "action": "define"},
            tool_def=tool,
            request_ctx=request,
        )
    )
    assert decision.decision == "allow"
    assert tool.display.interaction_kind == "proposal"
