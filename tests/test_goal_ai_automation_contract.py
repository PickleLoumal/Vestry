from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.orchestrator.prompts.fragments import SystemPromptInputs
from vestry.orchestrator.prompts.fragments.permissions import (
    render_permissions_fragment,
)
from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import (
    AutomationToolPolicyEngine,
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.orchestrator.tools.spec import _proposal_tool_def
from vestry.runtime.loop.execution import _derive_permission_summary


async def _noop_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def _turn_context(request: ToolPoolRequest):
    return SimpleNamespace(tool_pool_request=lambda: request)


def test_goal_prompt_and_permission_summary_use_single_proposal_confirmation() -> None:
    direct_write = ToolDef(
        name="direct_write",
        input_schema={"type": "object"},
        handler=_noop_handler,
        semantics=ToolSemanticsSpec(is_read_only=lambda _request: False),
        display=ToolDisplaySpec(capability_kind="action"),
    )
    proposal = ToolDef(
        name="propose_goal_funds_transfer",
        input_schema={"type": "object"},
        handler=_noop_handler,
        semantics=ToolSemanticsSpec(is_read_only=lambda _request: False),
        permissions=ToolPermissionSpec(check_permissions=lambda _ctx: "allow"),
        display=ToolDisplaySpec(
            capability_kind="action",
            interaction_kind="proposal",
        ),
    )
    request = ToolPoolRequest(route="vestry_loop", mode="chat")

    without_proposal = _derive_permission_summary(
        ResponseToolRegistry(
            tools=[direct_write.render_tool()],
            custom_tool_handlers={},
            tool_defs=(direct_write,),
            request_ctx=request,
        ),
        _turn_context(request),
    )
    assert without_proposal is not None
    assert without_proposal.has_propose_tools is False

    with_proposal = _derive_permission_summary(
        ResponseToolRegistry(
            tools=[direct_write.render_tool(), proposal.render_tool()],
            custom_tool_handlers={},
            tool_defs=(direct_write, proposal),
            request_ctx=request,
        ),
        _turn_context(request),
    )
    assert with_proposal is not None
    assert with_proposal.has_propose_tools is True
    fragment = render_permissions_fragment(
        SystemPromptInputs(permissions=with_proposal)
    )
    assert fragment is not None
    assert "does not add a separate tool-permission step" in fragment
    assert "one user confirmation" in fragment
    assert "do not ask for another confirmation" in fragment

    automation_request = ToolPoolRequest(
        route="vestry_loop",
        mode="automation",
        enabled_tool_names=frozenset({proposal.name}),
        automation_id="automation-1",
        automation_user_id="dev-token",
        automation_grants=(
            {
                "tool_name": proposal.name,
                "actions": ["invoke"],
                "resource_scope": {},
            },
        ),
    )
    automation_summary = _derive_permission_summary(
        ResponseToolRegistry(
            tools=[proposal.render_tool()],
            custom_tool_handlers={},
            tool_defs=(proposal,),
            request_ctx=automation_request,
        ),
        _turn_context(automation_request),
    )
    assert automation_summary is not None
    assert automation_summary.ask_gated_tools == ()
    assert automation_summary.has_propose_tools is True

    assert "savings Goal is real ledger money" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "never an earmark, allocation" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "propose_goal_funds_transfer" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Automation capability grant" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "goal-builder" in UNIFIED_AGENT_SYSTEM_PROMPT

    from vestry.runtime.skills.registry import SkillRegistry

    goal_protocol = SkillRegistry.default().load_body("goal-builder")
    assert goal_protocol is not None
    assert "never auto-completes the Goal" in goal_protocol
    assert "never set `status=archived`" in goal_protocol
    assert "business-date frozen preview" in goal_protocol
    assert "market_fx_rates" in goal_protocol
    assert "Automation" in goal_protocol


@pytest.mark.asyncio
async def test_automation_grant_prepares_goal_proposal_with_single_card_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.presentation.routers.automations import _automation_tool_catalog_item

    executed: list[dict[str, object]] = []

    async def _execute(payload: dict[str, object]) -> dict[str, object]:
        executed.append(dict(payload))
        return {"posted": True}

    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"contribute_goal_funds": _execute},
    )

    class _Goals:
        async def get_by_id(self, goal_id: str):
            return {
                "id": goal_id,
                "title": "Emergency fund",
                "kind": "savings",
                "status": "active",
                "savings": {
                    "funding_account": {
                        "id": "goal-account",
                        "name": "Emergency fund savings",
                        "currency_code": "HKD",
                    }
                },
            }

    class _Accounts:
        async def get_all_accounts(self):
            return [
                {
                    "id": "hsbc-savings",
                    "name": "HSBC Savings",
                    "currency_code": "HKD",
                }
            ]

    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", _Goals)
    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _Accounts)
    schemas, handlers = ledger_tools.create_ledger_proposal_tools(service)
    schema = next(
        item for item in schemas if item["name"] == "propose_goal_funds_transfer"
    )
    goal_change = next(
        item for item in schemas if item["name"] == "propose_goal_change"
    )
    assert "never auto-completes the Goal" in goal_change["description"]
    assert "dedicated savings-Goal archive workflow" in goal_change["description"]
    assert "never set status=archived" in goal_change["description"]
    assert "never a conceptual allocation" in schema["description"]
    assert "business-date reference quote" in schema["description"]
    assert "without another tool-permission prompt" in schema["description"]
    assert "one ProposalCard" in schema["description"]
    assert (
        "debited account currency"
        in schema["parameters"]["properties"]["fx_fee_currency"]["description"]
    )
    ordinary_transaction = next(
        item for item in schemas if item["name"] == "propose_transaction"
    )
    assert (
        "existing real account bound to a savings Goal"
        in ordinary_transaction["description"]
    )
    assert "system-managed virtual Goal account" in ordinary_transaction["description"]
    handler = handlers["propose_goal_funds_transfer"]
    tool_def = _proposal_tool_def(schema, handler=handler)
    catalog_item = _automation_tool_catalog_item(
        tool_def,
        request=ToolPoolRequest(route="/automations", mode="automation"),
    )
    assert catalog_item.interaction_kind == "proposal"
    assert catalog_item.is_read_only is False
    assert catalog_item.is_executable is True
    assert "without another tool-permission prompt" in catalog_item.description
    assert "one ProposalCard" in catalog_item.description
    arguments = {
        "action": "contribute",
        "goal_id": "goal-emergency",
        "source_account_id": "hsbc-savings",
        "amount": 3000,
    }
    request_kwargs = {
        "route": "vestry_loop",
        "mode": "automation",
        "enabled_tool_names": frozenset({tool_def.name}),
        "automation_id": "automation-1",
        "automation_user_id": "dev-token",
    }
    policy = AutomationToolPolicyEngine()

    chat_decision = build_default_tool_policy_engine().evaluate(
        ToolPermissionContext(
            call_id="call-goal-1",
            tool_name=tool_def.name,
            arguments=arguments,
            tool_def=tool_def,
            request_ctx=ToolPoolRequest(route="vestry_loop", mode="chat"),
        )
    )
    assert chat_decision.decision == "allow"
    assert chat_decision.rule_id is None

    with_grant = policy.evaluate(
        ToolPermissionContext(
            call_id="call-goal-2",
            tool_name=tool_def.name,
            arguments=arguments,
            tool_def=tool_def,
            request_ctx=ToolPoolRequest(
                **request_kwargs,
                automation_grants=(
                    {
                        "tool_name": tool_def.name,
                        "actions": ["invoke"],
                        "resource_scope": {},
                    },
                ),
            ),
        )
    )
    assert with_grant.decision == "allow"
    assert with_grant.rule_id == "automation-grant"

    result = await handler(
        arguments,
        session_id="automation:automation-1",
        actor="dev-token",
    )
    group = result["proposal_group"]
    assert group["status"] == "pending"
    assert group["items"][0]["action_type"] == "contribute_goal_funds"
    assert executed == []

    approved = await service.approve_all(group["group_id"], actor="dev-token")
    assert approved.status == "approved"
    assert len(executed) == 1
    assert executed[0]["source_account_id"] == "hsbc-savings"
    assert executed[0]["amount"] == 3000.0
