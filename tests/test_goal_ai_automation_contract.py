from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
)
from vestry.agents.ledger.tools import create_ledger_proposal_tools
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.orchestrator.prompts.fragments import SystemPromptInputs
from vestry.orchestrator.prompts.fragments.permissions import (
    render_permissions_fragment,
)
from vestry.orchestrator.prompts.system import UNIFIED_AGENT_SYSTEM_PROMPT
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
from vestry.orchestrator.tool_policy import (
    AutomationToolPolicyEngine,
    ToolPermissionContext,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tools.spec import _proposal_tool_def
from vestry.runtime.loop.execution import _derive_permission_summary


async def _noop_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def _turn_context(request: ToolPoolRequest):
    return SimpleNamespace(tool_pool_request=lambda: request)


def _assert_required_properties_are_declared(
    schema: object,
    *,
    path: str = "$",
) -> None:
    if isinstance(schema, list):
        for index, item in enumerate(schema):
            _assert_required_properties_are_declared(
                item,
                path=f"{path}[{index}]",
            )
        return
    if not isinstance(schema, dict):
        return

    required = schema.get("required")
    if isinstance(required, list):
        properties = schema.get("properties")
        declared = set(properties) if isinstance(properties, dict) else set()
        missing = set(required) - declared
        assert missing == set(), f"{path} requires undeclared properties: {missing}"

    for key, value in schema.items():
        _assert_required_properties_are_declared(value, path=f"{path}.{key}")


def test_goal_proposal_is_one_card_approval_after_tool_invocation() -> None:
    proposal = ToolDef(
        name="propose_goal_definition_change",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=_noop_handler,
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        permissions=ToolPermissionSpec(check_permissions=lambda _ctx: "allow"),
        results=ToolResultSpec(model_view="interaction_ref"),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("goal", "*", "write"),),
        ),
        display=ToolDisplaySpec(
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
        ),
    )
    request = ToolPoolRequest(route="vestry_loop", mode="chat")
    summary = _derive_permission_summary(
        compile_tool_execution_snapshot(ToolRegistry((proposal,)), request),
        _turn_context(request),
    )

    assert summary is not None
    assert summary.has_propose_tools is True
    fragment = render_permissions_fragment(SystemPromptInputs(permissions=summary))
    assert fragment is not None
    assert "Approve for me" in fragment
    assert "extra confirmation" in fragment
    assert "proposal_state" in fragment


def test_goal_ai_write_surface_is_split_by_state_machine() -> None:
    schemas, handlers = create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    schema_by_name = {schema["name"]: schema for schema in schemas}
    expected = {
        "propose_goal_definition_change",
        "propose_goal_lifecycle_transition",
        "propose_goal_funding_binding_change",
        "propose_goal_funds_transfer",
        "propose_goal_archive",
    }

    assert expected <= schema_by_name.keys()
    assert expected <= handlers.keys()
    assert "propose_goal_change" not in schema_by_name
    assert "propose_goal_change" not in handlers
    definition = schema_by_name["propose_goal_definition_change"]
    lifecycle = schema_by_name["propose_goal_lifecycle_transition"]
    definition_variants = definition["parameters"]["anyOf"]
    assert {
        variant["properties"]["action"]["enum"][0] for variant in definition_variants
    } == {"create", "revise"}
    assert all("definition" in variant["properties"] for variant in definition_variants)
    assert all("status" not in variant["properties"] for variant in definition_variants)
    assert "goal_id" not in next(
        variant["properties"]
        for variant in definition_variants
        if variant["properties"]["action"]["enum"] == ["create"]
    )
    assert "goal_id" in next(
        variant["properties"]
        for variant in definition_variants
        if variant["properties"]["action"]["enum"] == ["revise"]
    )
    assert set(lifecycle["parameters"]["properties"]) >= {
        "goal_id",
        "to_state",
        "reason",
    }
    assert lifecycle["parameters"]["properties"]["to_state"]["enum"] == [
        "active",
        "paused",
        "archived",
    ]
    binding_variants = schema_by_name["propose_goal_funding_binding_change"][
        "parameters"
    ]["anyOf"]
    assert all("currency" not in variant["properties"] for variant in binding_variants)
    assert (
        "factor-only, funding-only, or combined factor-and-funding Goal"
        in (definition["description"])
    )
    assert "generation-time ledger assessment" in definition["description"]
    assert "Funding-only proposals have no factor health" in definition["description"]
    definition_properties = definition_variants[0]["properties"]["definition"][
        "properties"
    ]
    assert "funding_plan" in definition_properties
    assert "funding" not in definition_properties
    assert "metadata" not in definition_properties
    factor_properties = definition_properties["factors"]["items"]["properties"]
    assert factor_properties["healthy_boundary"]["type"] == "string"
    assert factor_properties["critical_boundary"]["type"] == "string"
    funding_plan = next(
        variant
        for variant in definition_properties["funding_plan"]["anyOf"]
        if variant.get("type") == "object"
    )
    target_amount = funding_plan["properties"]["target_amount"]
    assert {variant["type"] for variant in target_amount["anyOf"]} == {
        "string",
        "null",
    }
    transfer_variants = schema_by_name["propose_goal_funds_transfer"]["parameters"][
        "anyOf"
    ]
    assert all(
        variant["properties"]["amount"]["type"] == "string"
        for variant in transfer_variants
    )
    for field in ("settled_amount", "executed_fx_rate"):
        assert all(
            {branch["type"] for branch in variant["properties"][field]["anyOf"]}
            == {"string", "null"}
            for variant in transfer_variants
        )
    fee_variants = [
        variant
        for variant in transfer_variants
        if "fx_fee_amount" in variant["properties"]
    ]
    assert len(fee_variants) == 2
    assert all(
        variant["properties"]["fx_fee_amount"]["type"] == "string"
        for variant in fee_variants
    )
    archive_properties = schema_by_name["propose_goal_archive"]["parameters"][
        "properties"
    ]
    assert set(archive_properties) == {
        "goal_id",
        "replacement_account_ids",
        "fx_overrides",
        "memo",
    }


def test_goal_read_input_schema_and_runtime_use_one_closed_contract() -> None:
    from pydantic import ValidationError

    from vestry.application.services.goal_tool_contract import (
        goal_tool_input_schema,
        validate_goal_tool_arguments,
    )
    from vestry.orchestrator.tools.spec import _GOAL_TOOLS

    schemas = {tool["name"]: tool["parameters"] for tool in _GOAL_TOOLS}
    for tool_name in schemas:
        generated = goal_tool_input_schema(tool_name)
        assert schemas[tool_name] == generated
        serialized = json.dumps(generated, sort_keys=True)
        assert '"$defs"' not in serialized
        assert '"$ref"' not in serialized
        assert generated["additionalProperties"] is False

    portfolio = validate_goal_tool_arguments("goal_portfolio_read", {})
    assert portfolio.model_dump(mode="json") == {
        "lifecycle_states": ["active", "paused"]
    }
    assert schemas["goal_portfolio_read"]["properties"]["lifecycle_states"][
        "default"
    ] == ["active", "paused"]
    series = validate_goal_tool_arguments(
        "goal_health_series_read",
        {
            "goal_ids": ["goal-1"],
            "start_date": "2026-07-01",
            "end_date": "2026-08-07",
        },
    )
    assert series.model_dump(mode="json") == {
        "goal_ids": ["goal-1"],
        "factor_keys": None,
        "start_date": "2026-07-01",
        "end_date": "2026-08-07",
        "include_partial": True,
    }

    invalid_queries = (
        {
            "goal_ids": ["goal-1", "goal-1"],
            "start_date": "2026-07-01",
            "end_date": "2026-08-07",
        },
        {
            "goal_ids": ["goal-1"],
            "factor_keys": ["monthly_income", "monthly_income"],
            "start_date": "2026-07-01",
            "end_date": "2026-08-07",
        },
        {
            "goal_ids": ["goal-1"],
            "factor_keys": ["not_in_catalog"],
            "start_date": "2026-07-01",
            "end_date": "2026-08-07",
        },
        {
            "goal_ids": ["goal-1"],
            "start_date": "2026-08-07",
            "end_date": "2026-07-01",
        },
        {
            "goal_ids": ["goal-1"],
            "start_date": "2020-01-01",
            "end_date": "2026-08-07",
        },
        {
            "goal_ids": ["goal-1"],
            "start_date": "2099-01-01",
            "end_date": "2099-02-01",
        },
    )
    for query in invalid_queries:
        with pytest.raises(ValidationError):
            validate_goal_tool_arguments("goal_health_series_read", query)


@pytest.mark.asyncio
async def test_goal_read_handler_validates_arguments_before_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic import ValidationError

    from vestry.orchestrator.tools.handlers import goals as goal_handlers

    context_called = False

    async def fail_if_called():
        nonlocal context_called
        context_called = True
        raise AssertionError("invalid arguments reached Goal service")

    monkeypatch.setattr(goal_handlers, "_build_goal_read_context", fail_if_called)
    handler = goal_handlers.build_goal_handlers(CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER)[
        "goal_health_series_read"
    ]

    with pytest.raises(ValidationError):
        await handler(
            {
                "goal_ids": ["goal-1", "goal-1"],
                "start_date": "2026-07-01",
                "end_date": "2026-08-07",
            }
        )
    assert context_called is False


def test_goal_proposal_input_schema_and_runtime_use_one_closed_contract() -> None:
    from pydantic import ValidationError

    from vestry.application.services.goal_tool_contract import (
        goal_proposal_input_schema,
        validate_goal_proposal_arguments,
    )

    schemas, _handlers = create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    goal_schemas = {
        schema["name"]: schema["parameters"]
        for schema in schemas
        if schema["name"].startswith("propose_goal_")
    }
    for tool_name, schema in goal_schemas.items():
        assert schema == goal_proposal_input_schema(tool_name)
        assert schema["type"] == "object"
        serialized = json.dumps(schema, sort_keys=True)
        assert '"$defs"' not in serialized
        assert '"$ref"' not in serialized
        if "anyOf" in schema:
            assert "additionalProperties" not in schema
            assert all(
                variant["additionalProperties"] is False for variant in schema["anyOf"]
            )
        else:
            assert schema["additionalProperties"] is False

    funding_schema = goal_schemas["propose_goal_funding_binding_change"]
    funding_variants = funding_schema["anyOf"]
    variants_by_action = {
        action: [
            variant
            for variant in funding_variants
            if variant["properties"]["action"]["enum"] == [action]
        ]
        for action in ("bind", "rebind", "unbind")
    }
    assert [len(variants_by_action[action]) for action in variants_by_action] == [
        2,
        2,
        1,
    ]
    assert all(
        "reason" not in variant["properties"] for variant in variants_by_action["bind"]
    )
    assert all(
        "memo" in variant["properties"] for variant in variants_by_action["bind"]
    )
    assert all(
        "reason" in variant["properties"] for variant in variants_by_action["rebind"]
    )
    assert "reason" in variants_by_action["unbind"][0]["properties"]
    assert "funding_mode" not in variants_by_action["unbind"][0]["properties"]
    valid_funding_arguments = (
        {
            "action": "bind",
            "goal_id": "goal-1",
            "funding_mode": "virtual",
        },
        {
            "action": "rebind",
            "goal_id": "goal-1",
            "funding_mode": "existing",
            "existing_account_id": "account-1",
            "reason": "Move the funding relationship.",
            "funds_disposition": "transfer",
        },
        {
            "action": "unbind",
            "goal_id": "goal-1",
            "reason": "Close the funding relationship.",
        },
    )
    from jsonschema import Draft202012Validator

    for arguments in valid_funding_arguments:
        assert list(Draft202012Validator(funding_schema).iter_errors(arguments)) == []

    funding_only = validate_goal_proposal_arguments(
        "propose_goal_definition_change",
        {
            "action": "create",
            "definition": {
                "title": "Emergency fund",
                "effective_from": "2026-08-08",
                "funding_plan": {
                    "currency": "HKD",
                    "target_amount": "10000",
                },
            },
        },
    )
    assert funding_only.root.definition.factors == []
    assert funding_only.root.definition.funding_plan is not None

    invalid_arguments = (
        (
            "propose_goal_definition_change",
            {
                "action": "create",
                "goal_id": "goal-1",
                "definition": {
                    "title": "Invalid",
                    "effective_from": "2026-08-08",
                    "funding_plan": {"currency": "HKD"},
                },
            },
        ),
        (
            "propose_goal_definition_change",
            {
                "action": "revise",
                "definition": {
                    "title": "Invalid",
                    "effective_from": "2026-08-08",
                    "funding_plan": {"currency": "HKD"},
                },
            },
        ),
        (
            "propose_goal_funding_binding_change",
            {
                "action": "bind",
                "goal_id": "goal-1",
                "funding_mode": "existing",
            },
        ),
        (
            "propose_goal_funding_binding_change",
            {
                "action": "unbind",
                "goal_id": "goal-1",
                "funding_mode": "virtual",
            },
        ),
        (
            "propose_goal_funds_transfer",
            {
                "action": "contribute",
                "goal_id": "goal-1",
                "amount": 100.0,
                "source_account_id": "account-1",
            },
        ),
        (
            "propose_goal_funds_transfer",
            {
                "action": "release",
                "goal_id": "goal-1",
                "amount": "100",
                "source_account_id": "account-1",
                "destination_account_id": "account-2",
            },
        ),
        (
            "propose_goal_archive",
            {
                "goal_id": "goal-1",
                "fx_overrides": {"source-1": {}},
            },
        ),
    )
    for tool_name, arguments in invalid_arguments:
        with pytest.raises(ValidationError):
            validate_goal_proposal_arguments(tool_name, arguments)


def test_use_tool_accepts_valid_factor_goal_from_discovered_schema() -> None:
    from vestry.orchestrator.tool_invocation import resolve_effective_tool_call
    from vestry.orchestrator.tool_pool import ToolRegistry
    from vestry.orchestrator.tool_runtime_state import (
        DiscoveredCapability,
        ToolRuntimeState,
    )

    schemas, handlers = create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    definition_tool = next(
        schema
        for schema in schemas
        if schema["name"] == "propose_goal_definition_change"
    )
    target = _proposal_tool_def(
        definition_tool,
        handler=handlers["propose_goal_definition_change"],
    )
    target = replace(
        target,
        catalog=replace(target.catalog, exposure="searchable"),
    )
    registry = ToolRegistry((target,))
    runtime_state = ToolRuntimeState()
    runtime_state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest=target.schema_digest,
            catalog_revision=registry.discovery_catalog_revision,
            discovered_at_turn=1,
            source="exact",
        )
    )
    payload = {
        "action": "create",
        "memo": "Track the three-month savings rate.",
        "definition": {
            "title": "Savings rate goal",
            "priority": "medium",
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
    }

    resolved = resolve_effective_tool_call(
        call_id="goal-definition-create",
        wire_tool_name="use_tool",
        wire_arguments={"tool_ref": target.tool_ref, "arguments": payload},
        snapshot=compile_tool_execution_snapshot(
            registry,
            ToolPoolRequest(provider="xai"),
        ),
        runtime_state=runtime_state,
    )

    assert resolved.effective_tool_name == "propose_goal_definition_change"
    assert resolved.arguments == payload


def test_goal_tool_schemas_never_require_undeclared_properties() -> None:
    from vestry.application.services.goal_tool_contract import (
        goal_tool_input_schema,
    )
    from vestry.orchestrator.tools.spec import _GOAL_TOOLS

    read_schemas = [goal_tool_input_schema(tool["name"]) for tool in _GOAL_TOOLS]
    proposal_schemas, _handlers = create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    for schema in [
        *read_schemas,
        *(
            tool["parameters"]
            for tool in proposal_schemas
            if tool["name"].startswith("propose_goal_")
        ),
    ]:
        _assert_required_properties_are_declared(schema)


def test_goal_read_and_write_tools_use_the_searchable_capability_path() -> None:
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.orchestrator.tool_search import (
        SEARCHABLE_TOOL_NAMES,
        CapabilitySearchIndex,
    )
    from vestry.orchestrator.tools.registry import create_tool_registry

    goal_tools = {
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_factor_catalog_read",
        "goal_health_series_read",
        "propose_goal_definition_change",
        "propose_goal_lifecycle_transition",
        "propose_goal_funding_binding_change",
        "propose_goal_funds_transfer",
        "propose_goal_archive",
    }
    assert goal_tools <= SEARCHABLE_TOOL_NAMES

    response_registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            proposal_service=ProposalService(
                store=InMemoryProposalStore(),
                executors={},
            ),
        )
    )
    catalog = ToolRegistry(response_registry.tool_defs)
    search = CapabilitySearchIndex(catalog)
    direct_names = {
        tool["name"]
        for tool in response_registry.provider_tools()
        if tool.get("type") == "function"
    }
    for name in goal_tools:
        matches, confidence = search.search(
            query="",
            namespace=None,
            exact=name,
            offset=0,
            limit=1,
        )
        assert confidence == "exact"
        assert [tool.name for _score, tool in matches] == [name]
        assert name not in direct_names


def test_automation_grant_can_prepare_each_goal_proposal_but_cannot_execute_it() -> (
    None
):
    schemas, handlers = create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    goal_schemas = {
        schema["name"]: schema
        for schema in schemas
        if schema["name"].startswith("propose_goal_")
    }
    policy = AutomationToolPolicyEngine()

    for name, schema in goal_schemas.items():
        tool_def = _proposal_tool_def(schema, handler=handlers[name])
        request = ToolPoolRequest(
            route="vestry_loop",
            mode="automation",
            enabled_tool_names=frozenset({name}),
            automation_id="automation-1",
            automation_user_id="dev-token",
            automation_grants=(
                {
                    "tool_name": name,
                    "actions": ["invoke"],
                    "resource_scope": {},
                },
            ),
        )
        decision = policy.evaluate(
            ToolPermissionContext(
                call_id=f"call-{name}",
                tool_name=name,
                arguments={},
                tool_def=tool_def,
                request_ctx=request,
            )
        )
        assert decision.decision == "allow"
        assert tool_def.display.interaction_kind == "proposal"

    assert "Goal reads" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "matching dedicated Goal proposal tool" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "generic transaction tools" in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "funding binding holds real ledger money" in UNIFIED_AGENT_SYSTEM_PROMPT
