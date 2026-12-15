from __future__ import annotations

from dataclasses import replace

import pytest

from tests.support.responses import assistant_message_events
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.tool_contract import (
    ToolCatalogSpec,
    ToolDef,
    ToolPermissionSpec,
    ToolSemanticsSpec,
    mark_runtime_tool_handler_wrapper,
)
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    reconcile_discovery_grants,
)
from vestry.orchestrator.tool_invocation import (
    resolve_effective_tool_call as _resolve_effective_tool_call,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_pool import (
    ToolRegistry as _ToolRegistry,
)
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.orchestrator.tool_search import build_tool_search_handler
from vestry.orchestrator.tools.spec import _tool_search_def


async def _handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def _open_object_schema_paths(value: object, path: str = "$") -> tuple[str, ...]:
    paths: list[str] = []
    if isinstance(value, dict):
        if (
            value.get("type") == "object"
            and value.get("additionalProperties") is not False
            and not isinstance(value.get("additionalProperties"), dict)
        ):
            paths.append(path)
        for key, item in value.items():
            paths.extend(_open_object_schema_paths(item, f"{path}.{key}"))
    if isinstance(value, list):
        for index, item in enumerate(value):
            paths.extend(_open_object_schema_paths(item, f"{path}[{index}]"))
    return tuple(paths)


def ToolRegistry(
    tool_defs: tuple[ToolDef, ...] | None = None,
    **kwargs: object,
) -> _ToolRegistry:
    """Build valid catalog fixtures for invocation-focused tests."""

    raw_defs = tool_defs
    if raw_defs is None:
        raw_defs = kwargs["tool_defs"]  # type: ignore[assignment]
    return _ToolRegistry(
        tuple(
            replace(
                tool_def,
                catalog=replace(
                    tool_def.catalog,
                    open_input_schema_paths=tuple(
                        dict.fromkeys(
                            (
                                *tool_def.catalog.open_input_schema_paths,
                                *_open_object_schema_paths(tool_def.input_schema),
                            )
                        )
                    ),
                ),
                display=(
                    replace(tool_def.display, capability_kind="read")
                    if tool_def.display.capability_kind is None
                    else tool_def.display
                ),
            )
            for tool_def in raw_defs
        )
    )


def resolve_effective_tool_call(
    *,
    registry: _ToolRegistry,
    runtime_state: ToolRuntimeState,
    provider: str | None = None,
    enabled_tool_names: frozenset[str] = frozenset(),
    request_ctx: ToolPoolRequest | None = None,
    **kwargs: object,
):
    request = request_ctx or ToolPoolRequest(
        provider=provider,
        enabled_tool_names=enabled_tool_names,
    )
    snapshot = compile_tool_execution_snapshot(registry, request)
    return _resolve_effective_tool_call(
        advertised_names=snapshot.prepared_provider_tools(
            runtime_state.discovered_capabilities
        ).function_names,
        snapshot=snapshot,
        runtime_state=runtime_state,
        **kwargs,
    )


def test_catalog_exposes_versioned_refs_and_stable_schema_digests() -> None:
    tool = ToolDef(
        name="market_fx_rates",
        input_schema={
            "type": "object",
            "properties": {"base_currency": {"type": "string"}},
            "required": ["base_currency"],
        },
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(
            namespace="market",
            contract_version="3",
            exposure="searchable",
        ),
        semantics=ToolSemanticsSpec(aliases=("fx_rates",)),
    )
    registry = ToolRegistry(tool_defs=(tool,))

    assert tool.tool_ref == "market_fx_rates@3"
    assert tool.schema_digest.startswith("sha256:")
    assert registry.resolve_ref(tool.tool_ref).tool_ref == tool.tool_ref
    assert registry.get("fx_rates").tool_ref == tool.tool_ref
    assert registry.catalog_revision.startswith("sha256:")


@pytest.mark.parametrize("unlimited", [False, True])
async def test_ledger_search_matches_active_declarations_and_prompt(
    unlimited, monkeypatch
):
    from tests.test_tools_registry_golden import _build_registry
    from vestry.runtime.loop.execution import _derive_permission_summary

    registry = _build_registry().registry
    request = ToolPoolRequest(
        provider="deepseek", model="deepseek-flash", unlimited=unlimited
    )
    snapshot = compile_tool_execution_snapshot(registry, request)
    search = snapshot.get_handler("tool_search").for_request(request)
    writer = "vql_write" if unlimited else "vql_propose"
    inactive = "vql_propose" if unlimited else "vql_write"
    expected = {"vql_query", "vql_describe", writer}
    declared = snapshot.prepared_provider_tools().function_names
    assert expected <= declared
    assert inactive not in declared
    assert set(_derive_permission_summary(snapshot).ledger_tools) == expected

    deferred = await search({"exact": "market_fx_rates"})
    assert len(deferred["discovery_grants"]) == 1
    assert "already_available" not in deferred["results"][0]
    monkeypatch.setattr(
        "vestry.orchestrator.tool_search.MAX_ACTIVE_SEARCHABLE_SCHEMA_BYTES", 1
    )
    page = await search({"namespace": "ledger", "limit": len(expected)})
    assert page["next_offset"] is None
    assert {row["name"] for row in page["results"]} == expected
    assert page["discovery_grants"] == []
    for name in declared:
        exact = await search({"exact": name})
        assert [row["name"] for row in exact["results"]] == [name]
        assert exact["results"][0]["already_available"] is True
        assert "execution" not in exact["results"][0]
        assert exact["discovery_grants"] == []
    assert not (await search({"query": inactive}))["results"]
    ranked = await search({"query": "ledger transaction insert record expense"})
    assert writer in {row["name"] for row in ranked["results"]}
    native = await search({"query": "web_search"})
    assert native["results"][0]["execution"] == "provider_native"
    assert native["discovery_grants"] == []

    for restricted in (
        replace(request, disabled_tool_names=frozenset({writer})),
        replace(request, enabled_tool_names=frozenset({"tool_search", "vql_query"})),
        replace(
            request, mode="automation", enabled_tool_names=frozenset({"tool_search"})
        ),
    ):
        scoped = search.for_request(restricted)
        assert not (await scoped({"exact": registry.get(writer).tool_ref}))["results"]
        assert writer not in {
            row["name"] for row in (await scoped({"namespace": "ledger"}))["results"]
        }


async def test_bm25_search_returns_full_schema_and_namespace_browse() -> None:
    market = ToolDef(
        name="market_fx_rates",
        input_schema={
            "type": "object",
            "properties": {"base_currency": {"type": "string"}},
            "required": ["base_currency"],
        },
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(
            namespace="market",
            contract_version="3",
            exposure="searchable",
        ),
        semantics=ToolSemanticsSpec(aliases=("fx_rates",)),
    )
    balance = ToolDef(
        name="quant_get_balance",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read the current account balance.",
        catalog=ToolCatalogSpec(namespace="financial", exposure="searchable"),
    )
    registry = ToolRegistry((market, balance))
    search = build_tool_search_handler(registry)

    result = await search({"query": "exchange rates", "namespace": "market"})
    assert result["status"] == "ready"
    assert result["results"][0] == {
        "tool_ref": market.tool_ref,
        "name": market.name,
        "namespace": "market",
        "description": "Read current foreign exchange rates.",
        "schema_digest": market.schema_digest,
        "readiness": "ready",
        "permission_class": "read",
        "aliases": ["fx_rates"],
        "score": result["results"][0]["score"],
    }
    assert result["discovery_grants"] == [
        {
            "tool_ref": market.tool_ref,
            "schema_digest": market.schema_digest,
            "catalog_revision": registry.catalog_revision,
            "source": "bm25",
        }
    ]

    browse = await search({"query": "", "namespace": "financial"})
    assert [item["tool_ref"] for item in browse["results"]] == [balance.tool_ref]
    assert browse["confidence"] == "browse"


def test_discovered_tool_resolves_to_granted_target_and_validates_target_schema() -> (
    None
):
    target = ToolDef(
        name="market_fx_rates",
        input_schema={
            "type": "object",
            "properties": {"base_currency": {"type": "string"}},
            "required": ["base_currency"],
            "additionalProperties": False,
        },
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(
            namespace="market",
            contract_version="3",
            exposure="searchable",
        ),
    )
    registry = ToolRegistry(tool_defs=(target,))
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest=target.schema_digest,
            catalog_revision=registry.catalog_revision,
            discovered_at_turn=2,
            source="bm25",
        )
    )

    resolved = resolve_effective_tool_call(
        call_id="call-1",
        wire_tool_name=target.name,
        wire_arguments={"base_currency": "HKD"},
        registry=registry,
        runtime_state=state,
        provider="glm",
    )

    assert resolved.wire_tool_name == target.name
    assert resolved.effective_tool_name == target.name
    assert resolved.tool_ref == target.tool_ref
    assert resolved.arguments == {"base_currency": "HKD"}
    assert resolved.tool_def.tool_ref == target.tool_ref


@pytest.mark.parametrize("can_search", [False, True])
def test_undiscovered_tool_recovery_uses_the_advertised_capabilities(can_search):
    target = ToolDef(
        name="market_fx_rates",
        input_schema={
            "type": "object",
            "properties": {"base_currency": {"type": "string"}},
            "required": ["base_currency"],
            "additionalProperties": False,
        },
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(
            namespace="market",
            contract_version="1",
            exposure="searchable",
        ),
    )

    tools = (target, _tool_search_def(handler=_handler)) if can_search else (target,)
    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-undiscovered",
            wire_tool_name="market_fx_rates",
            wire_arguments={"base_currency": "HKD"},
            registry=ToolRegistry(tool_defs=tools),
            runtime_state=ToolRuntimeState(),
            provider="glm",
        )

    assert raised.value.code == (
        "search_required" if can_search else "capability_not_admitted"
    )
    assert raised.value.details["tool_ref"] == "market_fx_rates@1"


def test_direct_tool_outside_durable_admission_is_rejected() -> None:
    admitted = ToolDef(
        name="quant_get_balance",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Get balance.",
    )
    hidden = ToolDef(
        name="quant_get_expenses",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Get expenses.",
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-hidden",
            wire_tool_name="quant_get_expenses",
            wire_arguments={},
            registry=ToolRegistry((admitted, hidden)),
            runtime_state=ToolRuntimeState(),
            provider="xai",
            enabled_tool_names=frozenset({"quant_get_balance"}),
        )

    assert raised.value.code == "capability_not_admitted"


def test_schema_directed_normalization_decodes_json_encoded_blocks() -> None:
    target = ToolDef(
        name="structured_report",
        input_schema={
            "type": "object",
            "properties": {
                "blocks": {
                    "type": "array",
                    "items": {"type": "object"},
                }
            },
            "required": ["blocks"],
            "additionalProperties": False,
        },
        handler=_handler,
        catalog=ToolCatalogSpec(contract_version="5"),
    )
    encoded_blocks = '[{"kind":"markdown","template":"private model-authored answer"}]'

    resolved = resolve_effective_tool_call(
        call_id="call-normalized-schema",
        wire_tool_name=target.name,
        wire_arguments={"blocks": encoded_blocks},
        registry=ToolRegistry((target,)),
        runtime_state=ToolRuntimeState(),
        provider="qwen",
    )

    assert resolved.arguments == {
        "blocks": [
            {
                "kind": "markdown",
                "template": "private model-authored answer",
            }
        ]
    }


@pytest.mark.parametrize(
    "invalid_model_value",
    [
        '[{"kind":"markdown","template":"private model-authored answer"}',
        '{"kind":"markdown","template":"private model-authored answer"}',
    ],
)
def test_schema_validation_failure_does_not_echo_unrecoverable_model_arguments(
    invalid_model_value: str,
) -> None:
    target = ToolDef(
        name="structured_report",
        input_schema={
            "type": "object",
            "properties": {
                "blocks": {
                    "type": "array",
                    "items": {"type": "object"},
                }
            },
            "required": ["blocks"],
            "additionalProperties": False,
        },
        handler=_handler,
        catalog=ToolCatalogSpec(contract_version="5"),
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-invalid-schema",
            wire_tool_name=target.name,
            wire_arguments={"blocks": invalid_model_value},
            registry=ToolRegistry((target,)),
            runtime_state=ToolRuntimeState(),
            provider="qwen",
        )

    error = raised.value
    output = error.outcome(target.name).public_payload()
    assert error.code == "schema_validation_failed"
    assert error.details == {
        "tool_ref": "structured_report@5",
        "validation_path": "$.blocks",
        "validation_keyword": "type",
    }
    assert output["summary"] == (
        "Arguments for structured_report@5 do not satisfy the declared "
        "schema at $.blocks: expected type array. Revise that field and retry."
    )
    assert invalid_model_value not in str(output)
    assert "private model-authored answer" not in str(output)
    assert "input_schema" not in str(output)
    assert "ValidationError" not in str(output)
    assert "pydantic.dev" not in str(output)


@pytest.mark.parametrize(
    ("arguments", "expected_reason"),
    [
        ({"action": "create"}, "missing required field 'name'"),
        ({"action": "pause"}, "missing required field 'automation_id'"),
        ({"action": "unsupported"}, 'expected one of ["create", "pause"]'),
    ],
)
def test_union_schema_failure_reports_the_actionable_field(
    arguments: dict[str, str],
    expected_reason: str,
) -> None:
    target = ToolDef(
        name="automation_manage",
        input_schema={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "pause"]},
                "name": {"type": "string"},
                "automation_id": {"type": "string"},
            },
            "required": ["action"],
            "anyOf": [
                {
                    "properties": {"action": {"type": "string", "enum": ["create"]}},
                    "required": ["action", "name"],
                },
                {
                    "properties": {"action": {"type": "string", "enum": ["pause"]}},
                    "required": ["action", "automation_id"],
                },
            ],
            "additionalProperties": False,
        },
        handler=_handler,
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-invalid-create",
            wire_tool_name=target.name,
            wire_arguments=arguments,
            registry=ToolRegistry((target,)),
            runtime_state=ToolRuntimeState(),
        )

    error = raised.value
    assert error.code == "schema_validation_failed"
    assert expected_reason in str(error)
    if arguments["action"] == "unsupported":
        assert "validation_issues" not in error.details
        assert error.details["validation_path"] == "$.action"


def test_schema_directed_normalization_recurses_without_scalar_coercion() -> None:
    target = ToolDef(
        name="structured_payload",
        input_schema={
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "properties": {
                        "rows": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "count": {"type": "number"},
                                },
                                "required": ["count"],
                                "additionalProperties": False,
                            },
                        }
                    },
                    "required": ["rows"],
                    "additionalProperties": False,
                }
            },
            "required": ["payload"],
            "additionalProperties": False,
        },
        handler=_handler,
    )

    resolved = resolve_effective_tool_call(
        call_id="call-nested-normalization",
        wire_tool_name=target.name,
        wire_arguments={
            "payload": '{"rows":[{"count":2}]}',
        },
        registry=ToolRegistry((target,)),
        runtime_state=ToolRuntimeState(),
    )

    assert resolved.arguments == {"payload": {"rows": [{"count": 2}]}}

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-no-scalar-coercion",
            wire_tool_name=target.name,
            wire_arguments={
                "payload": '{"rows":[{"count":"2"}]}',
            },
            registry=ToolRegistry((target,)),
            runtime_state=ToolRuntimeState(),
        )

    assert raised.value.code == "schema_validation_failed"
    assert raised.value.details["validation_path"] == "$.payload.rows[0].count"


@pytest.mark.parametrize(
    "request_ctx",
    [
        ToolPoolRequest(mode="automation", enabled_tool_names=frozenset()),
        ToolPoolRequest(disabled_tool_names=frozenset({"quant_get_expenses"})),
    ],
)
def test_direct_tool_execution_rechecks_request_admission(
    request_ctx: ToolPoolRequest,
) -> None:
    target = ToolDef(
        name="quant_get_expenses",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Get expenses.",
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-not-admitted",
            wire_tool_name=target.name,
            wire_arguments={},
            registry=ToolRegistry((target,)),
            runtime_state=ToolRuntimeState(),
            provider=None,
            request_ctx=request_ctx,
        )

    assert raised.value.code == "capability_not_admitted"


def test_discovered_tool_rechecks_automation_admission_after_discovery() -> None:
    target = ToolDef(
        name="market_fx_rates",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    registry = ToolRegistry((target,))
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest=target.schema_digest,
            catalog_revision=registry.catalog_revision,
            discovered_at_turn=1,
            source="bm25",
        )
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-search-not-admitted",
            wire_tool_name=target.name,
            wire_arguments={},
            registry=registry,
            runtime_state=state,
            provider=None,
            request_ctx=ToolPoolRequest(
                mode="automation",
                enabled_tool_names=frozenset({"quant_get_balance"}),
            ),
        )

    assert raised.value.code == "capability_not_admitted"


def test_discovered_tool_discovery_grant_expands_only_chat_name_admission() -> None:
    target = ToolDef(
        name="market_fx_rates",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    registry = ToolRegistry((target,))
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest=target.schema_digest,
            catalog_revision=registry.catalog_revision,
            discovered_at_turn=1,
            source="exact",
        )
    )

    resolved = resolve_effective_tool_call(
        call_id="call-chat-discovered",
        wire_tool_name=target.name,
        wire_arguments={},
        registry=registry,
        runtime_state=state,
        provider="qwen",
        request_ctx=ToolPoolRequest(
            provider="qwen",
            mode="chat",
            enabled_tool_names=frozenset(
                {
                    "ledger_accounts_read",
                    "tool_search",
                }
            ),
        ),
    )

    assert resolved.effective_tool_name == target.name
    assert resolved.discovery_provenance is not None


def test_discovered_tool_chat_discovery_grant_does_not_override_disabled_tool() -> None:
    target = ToolDef(
        name="market_fx_rates",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    registry = ToolRegistry((target,))
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest=target.schema_digest,
            catalog_revision=registry.catalog_revision,
            discovered_at_turn=1,
            source="exact",
        )
    )

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-chat-disabled",
            wire_tool_name=target.name,
            wire_arguments={},
            registry=registry,
            runtime_state=state,
            provider="qwen",
            request_ctx=ToolPoolRequest(
                provider="qwen",
                mode="chat",
                enabled_tool_names=frozenset({"tool_search"}),
                disabled_tool_names=frozenset({target.name}),
            ),
        )

    assert raised.value.code == "capability_not_admitted"


def test_discovered_tool_chat_discovery_grant_preserves_tool_owned_enablement() -> None:
    target = ToolDef(
        name="market_fx_rates",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(exposure="searchable"),
        semantics=ToolSemanticsSpec(
            is_enabled=lambda request: not request.enabled_tool_names
        ),
    )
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

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-chat-tool-owned-disabled",
            wire_tool_name=target.name,
            wire_arguments={},
            registry=registry,
            runtime_state=state,
            request_ctx=ToolPoolRequest(
                mode="chat",
                enabled_tool_names=frozenset({"tool_search"}),
            ),
        )

    assert raised.value.code == "capability_not_admitted"


def test_only_genuine_search_results_can_mint_search_grants() -> None:
    from vestry.orchestrator.tool_outcome import ToolOutcome
    from vestry.orchestrator.tool_scheduler import BufferedToolCall
    from vestry.runtime.loop.model_loop import ModelToolLoop

    target = ToolDef(
        name="market_fx_rates",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    direct = ToolDef(
        name="ledger_accounts_read",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read ledger accounts.",
    )
    search = _tool_search_def(handler=_handler)
    capability_registry = ToolRegistry((target, direct, search))
    state = ToolRuntimeState()
    loop = ModelToolLoop(
        client=object(),
        tool_registry=compile_tool_execution_snapshot(capability_registry),
        tool_runtime_state=state,
    )
    raw_grant = {
        "tool_ref": target.tool_ref,
        "schema_digest": target.schema_digest,
        "catalog_revision": capability_registry.discovery_catalog_revision,
        "source": "exact",
    }

    loop._tool_scheduler._record_discovery_grants(
        BufferedToolCall(
            index=0,
            call_id="forged-direct",
            wire_tool_name=direct.name,
            effective_tool_name=direct.name,
            tool_ref=direct.tool_ref,
            arguments={},
            tool_def=direct,
            handler=_handler,
            permission=None,
            provider_turn=3,
        ),
        ToolOutcome.succeeded_result(
            tool_name=direct.name,
            output={"discovery_grants": [raw_grant]},
        ),
    )
    assert state.capability_grant(target.tool_ref) is None

    search_call = BufferedToolCall(
        index=1,
        call_id="real-search",
        wire_tool_name=search.name,
        effective_tool_name=search.name,
        tool_ref=search.tool_ref,
        arguments={"exact": target.name},
        tool_def=search,
        handler=_handler,
        permission=None,
        provider_turn=4,
    )
    for invalid_grant in (
        {**raw_grant, "schema_digest": "sha256:forged"},
        {**raw_grant, "tool_ref": direct.tool_ref},
        {**raw_grant, "source": "tool_output"},
        {**raw_grant, "source": "skill"},
    ):
        loop._tool_scheduler._record_discovery_grants(
            search_call,
            ToolOutcome.succeeded_result(
                tool_name=search.name,
                output={
                    "discovery_grants": [invalid_grant],
                    "catalog_revision": capability_registry.discovery_catalog_revision,
                },
            ),
        )
        assert state.capability_grant(target.tool_ref) is None

    loop._tool_scheduler._record_discovery_grants(
        search_call,
        ToolOutcome.succeeded_result(
            tool_name=search.name,
            output={
                "discovery_grants": [raw_grant],
                "catalog_revision": capability_registry.discovery_catalog_revision,
            },
        ),
    )

    restored = ToolRuntimeState.from_dict(state.to_dict())
    grant = restored.capability_grant(target.tool_ref)
    assert grant is not None
    assert grant.discovered_at_turn == 4
    resolved = resolve_effective_tool_call(
        call_id="use-after-restore",
        wire_tool_name=target.name,
        wire_arguments={},
        registry=capability_registry,
        runtime_state=restored,
        request_ctx=ToolPoolRequest(
            mode="chat",
            enabled_tool_names=frozenset({"tool_search"}),
        ),
    )
    assert resolved.effective_tool_name == target.name


@pytest.mark.parametrize("restore_session", [False, True])
def test_unchanged_tool_survives_unrelated_catalog_changes(
    restore_session: bool,
) -> None:
    target = ToolDef(
        name="market_fx_rates",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    original_registry = ToolRegistry((target,))
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest=target.schema_digest,
            catalog_revision=original_registry.discovery_catalog_revision,
            discovered_at_turn=1,
            source="exact",
        )
    )
    changed_registry = ToolRegistry(
        (
            target,
            ToolDef(
                name="ledger_accounts_read",
                input_schema={"type": "object", "properties": {}},
                handler=_handler,
                description_builder="Read ledger accounts.",
            ),
        )
    )

    assert (
        original_registry.discovery_catalog_revision
        != changed_registry.discovery_catalog_revision
    )
    if restore_session:
        state = ToolRuntimeState.from_dict(state.to_dict())
        reconcile_discovery_grants(runtime_state=state, registry=changed_registry)
    resolved = resolve_effective_tool_call(
        call_id="use-unchanged-tool",
        wire_tool_name=target.name,
        wire_arguments={},
        registry=changed_registry,
        runtime_state=state,
        request_ctx=ToolPoolRequest(mode="chat"),
    )
    assert resolved.effective_tool_name == target.name
    grant = state.capability_grant(target.tool_ref)
    assert grant is not None
    assert grant.catalog_revision == original_registry.discovery_catalog_revision


@pytest.mark.parametrize("execution_count", [1, 2])
async def test_search_loads_native_schema_once_and_retains_it_after_execution(
    execution_count: int,
) -> None:
    from vestry.orchestrator.tool_search import build_tool_search_handler
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd

    executions: list[dict[str, object]] = []

    async def target_handler(
        arguments: dict[str, object],
        *,
        call_id: str,
    ) -> dict[str, object]:
        assert call_id == f"use-{len(executions) + 1}"
        executions.append(dict(arguments))
        return {"summary": "rates loaded", "value": 42}

    target = ToolDef(
        name="market_fx_rates",
        input_schema={
            "type": "object",
            "properties": {"base_currency": {"type": "string"}},
            "required": ["base_currency"],
            "additionalProperties": False,
        },
        handler=target_handler,
        description_builder="Read current foreign exchange rates.",
        catalog=ToolCatalogSpec(namespace="market", exposure="searchable"),
    )
    base_catalog = ToolRegistry(tool_defs=(target,))
    search = _tool_search_def(handler=build_tool_search_handler(base_catalog))
    all_defs = (target, search)

    async def search_handler(
        arguments: dict[str, object],
        *,
        call_id: str,
    ) -> dict[str, object]:
        assert call_id == "search-1"
        assert search.custom_handler is not None
        return await search.custom_handler(arguments)

    class Client:
        def __init__(self) -> None:
            self.turn = 0
            self.create_calls: list[dict[str, object]] = []

        async def create(self, **kwargs: object):
            self.create_calls.append(kwargs)
            self.turn += 1

            async def stream():
                if self.turn == 1:
                    yield ResponseToolCall(
                        call_id="search-1",
                        tool_name="tool_search",
                        arguments='{"exact":"market_fx_rates"}',
                    )
                elif self.turn <= execution_count + 1:
                    yield ResponseToolCall(
                        call_id=f"use-{self.turn - 1}",
                        tool_name="market_fx_rates",
                        arguments=('{"base_currency": "HKD"}'),
                    )
                else:
                    for event in assistant_message_events("done"):
                        yield event
                yield ResponseCompleted(response_id=f"response-{self.turn}", usage={})

            return stream()

    client = Client()
    compiled = compile_tool_execution_snapshot(
        ToolRegistry(all_defs),
        ToolPoolRequest(
            provider="glm",
            mode="chat",
            enabled_tool_names=frozenset({"tool_search"}),
        ),
    )
    registry = compiled.with_runtime_handlers(
        {
            target.name: target_handler,
            "tool_search": mark_runtime_tool_handler_wrapper(
                search_handler,
                origin=search.custom_handler,
            ),
        }
    )
    events = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=registry).run(
            model="glm-test",
            input=[{"role": "user", "content": "read current exchange rates"}],
        )
    ]

    assert executions == [{"base_currency": "HKD"}] * execution_count
    target_end = next(
        event
        for event in events
        if isinstance(event, RuntimeToolEnd) and event.tool_name == "market_fx_rates"
    )
    assert target_end.call_id == "use-1"
    tool_names_by_turn = [
        [tool["name"] for tool in call["tools"] if tool.get("type") == "function"]
        for call in client.create_calls
    ]
    assert tool_names_by_turn == [["tool_search"]] + [
        ["tool_search", target.name]
    ] * (execution_count + 1)


async def test_repeated_tool_searches_follow_codex_and_execute_normally() -> None:
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd

    targets = tuple(
        ToolDef(
            name=name,
            input_schema={"type": "object", "properties": {}},
            handler=_handler,
            description_builder=f"Run {name}.",
            catalog=ToolCatalogSpec(exposure="searchable"),
        )
        for name in ("market_fx_rates", "quant_get_balance")
    )
    base_catalog = ToolRegistry(tool_defs=targets)
    search = _tool_search_def(handler=build_tool_search_handler(base_catalog))
    search_executions: list[str] = []

    async def search_handler(
        arguments: dict[str, object],
        *,
        call_id: str,
    ) -> dict[str, object]:
        search_executions.append(call_id)
        assert search.custom_handler is not None
        return await search.custom_handler(arguments)

    class Client:
        def __init__(self) -> None:
            self.turn = 0

        async def create(self, **_kwargs: object):
            self.turn += 1

            async def stream():
                if self.turn <= 3:
                    exact = (
                        "market_fx_rates"
                        if self.turn in {1, 3}
                        else "quant_get_balance"
                    )
                    yield ResponseToolCall(
                        call_id=f"search-{self.turn}",
                        tool_name="tool_search",
                        arguments=f'{{"exact":"{exact}"}}',
                    )
                else:
                    for event in assistant_message_events("done"):
                        yield event
                yield ResponseCompleted(response_id=f"response-{self.turn}", usage={})

            return stream()

    client = Client()
    compiled = compile_tool_execution_snapshot(
        ToolRegistry((*targets, search)),
        ToolPoolRequest(
            provider="glm",
            mode="chat",
            enabled_tool_names=frozenset({"tool_search"}),
        ),
    )
    registry = compiled.with_runtime_handlers(
        {
            **{target.name: target.custom_handler for target in targets},
            "tool_search": mark_runtime_tool_handler_wrapper(
                search_handler,
                origin=search.custom_handler,
            ),
        }
    )

    events = [
        event
        async for event in ModelToolLoop(
            client=client,
            tool_registry=registry,
        ).run(
            model="glm-test",
            input=[{"role": "user", "content": "compare tools"}],
        )
    ]

    assert search_executions == ["search-1", "search-2", "search-3"]
    assert all(
        not (
            isinstance(event, RuntimeToolEnd)
            and isinstance(event.output, dict)
            and event.output.get("error_code") == "duplicate_tool_search"
        )
        for event in events
    )
    assert client.turn == 4


@pytest.mark.asyncio
async def test_direct_and_discovered_tools_apply_the_same_permission_policy() -> None:
    from dataclasses import replace

    from vestry.infrastructure.clients.responses_types import ResponseToolCall
    from vestry.runtime.loop.model_loop import ModelToolLoop

    target = ToolDef(
        name="sensitive_analysis",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        permissions=ToolPermissionSpec(
            check_permissions=lambda _context: PermissionDecision.ask(
                reason="Approval required.", rule_id="sensitive"
            )
        ),
    )

    async def buffered(
        tool_def: ToolDef, state: ToolRuntimeState, item: ResponseToolCall
    ):
        registry = compile_tool_execution_snapshot(
            ToolRegistry((tool_def,)),
        )
        return await ModelToolLoop(
            client=object(),
            tool_registry=registry,
            tool_runtime_state=state,
        )._buffer_tool_call(
            item,
            metadata=None,
            index=0,
            provider_turn=0,
            advertised_names=registry.prepared_provider_tools(
                state.discovered_capabilities
            ).function_names,
        )

    direct = await buffered(
        target,
        ToolRuntimeState(),
        ResponseToolCall(
            call_id="direct",
            tool_name=target.name,
            arguments="{}",
        ),
    )
    searchable = replace(
        target,
        catalog=replace(target.catalog, exposure="searchable"),
    )
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=searchable.tool_ref,
            schema_digest=searchable.schema_digest,
            catalog_revision=ToolRegistry((searchable,)).catalog_revision,
            discovered_at_turn=1,
            source="bm25",
        )
    )
    dispatched = await buffered(
        searchable,
        state,
        ResponseToolCall(
            call_id="dispatched",
            tool_name=searchable.name,
            arguments="{}",
        ),
    )

    assert direct.permission == dispatched.permission
    assert dispatched.effective_tool_name == target.name
    assert dispatched.wire_tool_name == target.name


def test_incompatible_grant_requires_a_fresh_search() -> None:
    target = ToolDef(
        name="versioned_analysis",
        input_schema={"type": "object", "properties": {}},
        handler=_handler,
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    state = ToolRuntimeState()
    state.grant_capability(
        DiscoveredCapability(
            tool_ref=target.tool_ref,
            schema_digest="sha256:stale",
            catalog_revision="sha256:old",
            discovered_at_turn=1,
            source="bm25",
        )
    )

    registry = ToolRegistry((target, _tool_search_def(handler=_handler)))
    reconcile_discovery_grants(runtime_state=state, registry=registry)

    with pytest.raises(ToolInvocationResolutionError) as raised:
        resolve_effective_tool_call(
            call_id="call-stale",
            wire_tool_name=target.name,
            wire_arguments={},
            registry=registry,
            runtime_state=state,
            provider="glm",
        )

    assert raised.value.code == "search_required"


@pytest.mark.asyncio
@pytest.mark.parametrize("schema_size", [9000, 20000])
async def test_search_pages_complete_schemas_and_resolves_known_query_names(
    schema_size,
):
    tools = tuple(
        ToolDef(
            name=f"account_action_{i}",
            input_schema={
                "type": "object",
                "properties": {
                    "details": {"type": "string", "description": "x" * schema_size}
                },
            },
            handler=_handler,
            description_builder="Manage an account.",
            catalog=ToolCatalogSpec(namespace="account", exposure="searchable"),
        )
        for i in range(4)
    )
    registry = ToolRegistry(tools)
    search = build_tool_search_handler(registry)
    result = await search({"query": "account", "limit": 4})
    assert len(result["results"]) == 4
    assert all("input_schema" not in item for item in result["results"])
    snapshot = compile_tool_execution_snapshot(registry)
    discovered = snapshot.provider_tools(item["tool_ref"] for item in result["results"])
    assert {item["name"] for item in discovered} == {tool.name for tool in tools}
    for item in discovered:
        assert item["parameters"] == registry.get(item["name"]).input_schema
    known = await search({"query": tools[0].name, "limit": 1})
    assert known["confidence"] == "exact"
    assert known["next_offset"] is None
    assert len(known["results"]) == 1


def test_false_schema_alternative_still_returns_a_repairable_input_error():
    from vestry.orchestrator.tool_invocation import validate_tool_arguments

    target = ToolDef(
        name="lookup",
        handler=_handler,
        input_schema={
            "type": "object",
            "properties": {"n": {"anyOf": [False, {"type": "integer"}]}},
        },
    )
    with pytest.raises(ToolInvocationResolutionError) as failure:
        validate_tool_arguments(target, {"n": "private"})
    assert failure.value.details["validation_path"] == "$.n"
    assert failure.value.outcome("lookup").response_action.value == "repair_call"
    assert "private" not in str(failure.value)


def test_one_repair_describes_all_missing_and_unknown_fields():
    from vestry.orchestrator.tool_invocation import validate_tool_arguments

    target = ToolDef(
        name="lookup",
        handler=_handler,
        input_schema={
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "required": ["a", "b"],
            "additionalProperties": False,
        },
    )
    with pytest.raises(ToolInvocationResolutionError) as exc:
        validate_tool_arguments(target, {"c": "secret", "d": "private"})
    issues = exc.value.details["validation_issues"]
    assert {i["path"] for i in issues} == {"$.a", "$.b", "$.c", "$.d"}
    assert len(issues) == 4
    assert "secret" not in str(exc.value)


@pytest.mark.parametrize(
    ("code", "action"),
    [
        ("capability_not_ready", "continue_without_result"),
        ("provider_incompatible", "continue_without_result"),
        ("capability_not_admitted", "continue_without_result"),
        ("search_required", "discover"),
        ("unknown_tool", "continue_without_result"),
        ("schema_validation_failed", "repair_call"),
    ],
)
def test_resolution_recovery_preserves_execution_boundary(code, action):
    outcome = ToolInvocationResolutionError(code, "Unavailable").outcome("lookup")
    assert outcome.public_payload()["response_action"] == action
    assert outcome.execution_state.value == "not_started"
    assert outcome.side_effect_state.value == "none"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("origin", "arguments", "source"),
    [
        ("Skill", {"skill": "pf-financial-planning"}, "skill"),
        ("tool_search", {"exact": "market_fx_rates"}, "exact"),
    ],
)
async def test_skill_and_search_discover_the_same_session_capability(
    origin, arguments, source
):
    import json

    from tests.test_tools_registry_golden import _build_registry
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tool_runtime_state import merge_tool_runtime_state_payloads
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.skills.context import skill_invocation_scope

    registry = _build_registry().registry
    request = ToolPoolRequest(provider="deepseek", mode="chat", unlimited=True)
    snapshot = compile_tool_execution_snapshot(registry, request)

    async def save_snapshot(_snapshot):
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers=registry.handlers,
        registry=registry,
        tool_defs=registry.tool_defs,
        request_ctx=request,
        attribution_run=AttributionRun.open(
            run_id="ablation", session_id="test-session"
        ),
        snapshot_user_id="test-actor",
        source_snapshot_sink=save_snapshot,
    )
    state = ToolRuntimeState()
    loop = ModelToolLoop(
        client=None,
        tool_registry=snapshot.with_runtime_handlers(handlers),
        tool_runtime_state=state,
    )
    before = loop._resolved_tools().function_names
    assert "market_fx_rates" not in before
    with skill_invocation_scope(actor="test-actor"):
        call = await loop._buffer_tool_call(
            ResponseToolCall(
                call_id="lookup", tool_name=origin, arguments=json.dumps(arguments)
            ),
            index=0,
            metadata=None,
            provider_turn=4,
            advertised_names=before,
        )
        await loop._tool_scheduler.execute_turn([call], session_id="test-session")

    fx = registry.get("market_fx_rates")
    grant = state.capability_grant(fx.tool_ref)
    assert (grant.source, grant.discovered_at_turn, grant.schema_digest) == (
        source,
        4,
        fx.schema_digest,
    )
    assert "market_fx_rates" in loop._resolved_tools().function_names
    session = merge_tool_runtime_state_payloads([state.to_session_dict()])
    for blocked in (False, True):
        request = replace(
            request,
            unlimited=False,
            disabled_tool_names=frozenset({fx.name}) if blocked else frozenset(),
        )
        restored = ToolRuntimeState.from_dict(session)
        resumed = ModelToolLoop(
            client=None,
            tool_runtime_state=restored,
            tool_registry=snapshot.recompile(request),
        )
        names = resumed._resolved_tools().function_names
        assert restored.active_skills == []
        assert (fx.name in names) is (not blocked)
        assert names & {"vql_propose", "vql_write"} == {"vql_propose"}


def test_direct_write_must_have_been_declared_on_the_request():
    from tests.test_tools_registry_golden import _build_registry

    snapshot = _build_registry().recompile(
        ToolPoolRequest(provider="deepseek", mode="chat", unlimited=True)
    )
    declared = snapshot.prepared_provider_tools().function_names
    assert {"vql_write", "tool_search"} <= declared
    with pytest.raises(ToolInvocationResolutionError) as raised:
        _resolve_effective_tool_call(
            call_id="omitted",
            wire_tool_name="vql_write",
            wire_arguments={},
            snapshot=snapshot,
            runtime_state=ToolRuntimeState(),
            advertised_names=declared - {"vql_write"},
        )
    assert raised.value.code == "capability_not_admitted"


@pytest.mark.parametrize(
    "skill_id,current_version,needs_quote",
    [
        ("pf-financial-planning", True, True),
        ("pf-financial-planning", False, False),
        ("bookkeeping", True, False),
    ],
)
def test_resume_skill_only_checkpoint_checks_loaded_version(
    skill_id, current_version, needs_quote
):
    from tests.test_tools_registry_golden import _build_registry
    from vestry.runtime.loop.model_loop import ModelToolLoop
    from vestry.runtime.skills.registry import get_skill_registry

    snapshot = _build_registry()
    skill = get_skill_registry().get(skill_id)
    state = ToolRuntimeState(
        active_skills=[skill.id],
        invoked_skills=[
            {
                "skill_id": skill.id,
                "version": skill.version if current_version else "old",
            }
        ],
    )
    loop = ModelToolLoop(client=None, tool_registry=snapshot, tool_runtime_state=state)
    names = loop._resolved_tools().function_names
    assert ("market_fx_rates" in names) is needs_quote
