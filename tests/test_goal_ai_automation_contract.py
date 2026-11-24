"""Goal intents use native VQL schemas, discovery, and the existing card boundary."""

from dataclasses import replace

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
)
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
from vestry.orchestrator.tool_policy import (
    AutomationToolPolicyEngine,
    ToolPermissionContext,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tools.registry import create_tool_registry
from vestry.orchestrator.tools.vql import make_vql_proposal_tool
from vestry.runtime.loop.execution import _derive_permission_summary


def proposal_tool():
    return make_vql_proposal_tool(
        None, ProposalService(store=InMemoryProposalStore(), executors={})
    )


def test_goal_proposal_keeps_one_card_approval_boundary():
    tool = proposal_tool()
    request = ToolPoolRequest(route="vestry_loop", mode="chat")
    summary = _derive_permission_summary(
        compile_tool_execution_snapshot(ToolRegistry((tool,)), request),
    )
    assert summary.has_propose_tools
    fragment = render_permissions_fragment(SystemPromptInputs(permissions=summary))
    assert "Approve for me" in fragment
    assert tool.display.interaction_kind == "proposal"
    assert tool.results.model_view == "interaction_ref"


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
        web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        proposal_service=ProposalService(store=InMemoryProposalStore(), executors={}),
    )
    snapshot = compile_tool_execution_snapshot(registry)
    ledger = {t.name for t in snapshot.tool_defs if t.catalog.namespace == "ledger"}
    assert ledger == {"vql_propose"}
    direct = {
        t["name"] for t in snapshot.provider_tools() if t.get("type") == "function"
    }
    assert {"analysis_exec", "analysis_write"} <= direct
    assert "vql_propose" not in direct
    assert registry.get("vql_propose").catalog.exposure == "searchable"


def test_discovered_vql_accepts_factor_goal_without_dedicated_goal_tools():
    from vestry.orchestrator.tool_invocation import resolve_effective_tool_call
    from vestry.orchestrator.tool_runtime_state import (
        DiscoveredCapability,
        ToolRuntimeState,
    )

    target = proposal_tool()
    target = replace(target, catalog=replace(target.catalog, exposure="searchable"))
    registry = ToolRegistry((target,))
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest=target.schema_digest,
            catalog_revision=registry.discovery_catalog_revision,
            discovered_at_turn=1,
            source="exact",
        )
    )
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
    resolved = resolve_effective_tool_call(
        call_id="goal",
        wire_tool_name=target.name,
        wire_arguments=payload,
        snapshot=compile_tool_execution_snapshot(
            registry, ToolPoolRequest(provider="xai")
        ),
        runtime_state=state,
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
