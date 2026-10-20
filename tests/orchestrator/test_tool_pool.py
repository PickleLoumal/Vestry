from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
    construction_only_proposal_service,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    NativeToolAdapter,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
    mark_runtime_tool_handler_wrapper,
)
from vestry.orchestrator.tool_display import build_tool_result_display
from vestry.orchestrator.tool_pool import (
    ToolContractCompilationError,
    ToolPoolRequest,
    ToolRegistry,
    build_vestry_loop_tool_pool_request,
    compile_tool_execution_snapshot,
    tool_pool_request_from_payload,
    tool_pool_request_payload,
)
from vestry.runtime.json_types import thaw_json_value


@pytest.fixture
def schema_check_spy(monkeypatch):
    from vestry.orchestrator import tool_pool

    tool_pool._check_json_schema.cache_clear()
    spy = Mock(wraps=tool_pool.check_tool_schema)
    monkeypatch.setattr(tool_pool, "check_tool_schema", spy)
    yield spy
    tool_pool._check_json_schema.cache_clear()


def test_static_contracts_are_validated_once_at_the_immutable_registry(monkeypatch):
    from vestry.orchestrator import tool_pool

    validate = Mock(wraps=tool_pool._validate_execution_contract)
    monkeypatch.setattr(tool_pool, "_validate_execution_contract", validate)
    first = ToolDef(
        name="first",
        input_schema=_closed_input_schema(),
        handler=_balance_handler,
        display=_display(),
    )
    registry = ToolRegistry((first, replace(first, name="second")))
    assert validate.call_count == 2
    for selected in ["first", "second", "first"]:
        snapshot = compile_tool_execution_snapshot(
            registry, ToolPoolRequest(enabled_tool_names=frozenset({selected}))
        )
        assert [tool.name for tool in snapshot.exposed_tool_defs] == [selected]
    assert validate.call_count == 2


def test_registry_rejects_an_invalid_declaration_before_any_request():
    definition = ToolDef(
        name="invalid",
        input_schema=_closed_input_schema(),
        handler=_balance_handler,
        display=_display(),
        runtime=_external_runtime(),
    )
    with pytest.raises(ToolContractCompilationError):
        ToolRegistry((definition,))


def test_schema_reuse_preserves_request_selection_and_contract_identity(
    schema_check_spy,
) -> None:
    schema = _closed_input_schema()
    first = ToolDef(
        name="first",
        input_schema=schema,
        handler=_balance_handler,
        display=_display(),
    )
    second = replace(
        first, name="second", input_schema=dict(reversed(list(schema.items())))
    )
    registry = ToolRegistry((first, second))
    initial = compile_tool_execution_snapshot(registry)
    repeated = compile_tool_execution_snapshot(registry)
    narrowed = compile_tool_execution_snapshot(
        registry, ToolPoolRequest(enabled_tool_names=frozenset({"second"}))
    )
    assert schema_check_spy.call_count == 1
    assert initial.snapshot_id == repeated.snapshot_id
    assert narrowed.snapshot_id != initial.snapshot_id
    assert [tool.name for tool in narrowed.exposed_tool_defs] == ["second"]

    # A cached schema does not bypass the rest of the execution contract.
    invalid_permission = replace(first, runtime=_external_runtime())
    with pytest.raises(ToolContractCompilationError):
        compile_tool_execution_snapshot(ToolRegistry((invalid_permission,)))


@pytest.mark.parametrize("slot", ["input", "output", "materialized"])
def test_schema_reuse_revalidates_changed_content_and_never_caches_failure(
    slot, schema_check_spy,
) -> None:
    def definition(schema):
        results = ToolResultSpec()
        if slot == "output":
            results = ToolResultSpec(
                output_schema=schema, validate_output=_validated_result
            )
        elif slot == "materialized":
            results = ToolResultSpec(
                materialized_output_schema=schema,
                validate_materialized_output=_validated_result,
            )
        return ToolDef(
            name="schema_probe",
            input_schema=schema if slot == "input" else _closed_input_schema(),
            handler=_balance_handler,
            display=_display(),
            results=results,
        )

    schema = _closed_input_schema()
    original = compile_tool_execution_snapshot(ToolRegistry((definition(schema),)))
    schema["properties"] = {"count": {"type": "integer"}}
    changed = compile_tool_execution_snapshot(ToolRegistry((definition(schema),)))
    assert changed.snapshot_id != original.snapshot_id
    assert schema_check_spy.call_count == 2

    schema["properties"] = {"count": {"type": "invalid-type"}}
    for expected_calls in (3, 4):
        with pytest.raises(ToolContractCompilationError, match="not valid JSON Schema"):
            compile_tool_execution_snapshot(ToolRegistry((definition(schema),)))
        assert schema_check_spy.call_count == expected_calls


async def _balance_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


async def _expenses_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def _display(kind: str = "read", **kwargs: object) -> ToolDisplaySpec:
    return ToolDisplaySpec(capability_kind=kind, **kwargs)  # type: ignore[arg-type]


def _closed_input_schema() -> dict[str, object]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def _validated_result(output: object) -> object:
    return output


def _terminal_result_spec(resolve_completion) -> ToolResultSpec:
    return ToolResultSpec(
        output_schema={"type": "object"},
        validate_output=_validated_result,
        automation_completion_resolver=resolve_completion,
    )


def _write_catalog() -> ToolCatalogSpec:
    return ToolCatalogSpec(
        permission_class="write",
        resource_claims=(ResourceClaim("automation_terminal", "*", "write"),),
    )


def _external_runtime() -> ToolRuntimeSpec:
    return ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE)


def test_compile_snapshot_filters_enabled_names_and_keeps_handlers() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="web_search",
                input_schema={},
                handler=NativeToolAdapter(name="web_search"),
                description_builder="Search the web.",
                display=_display("search"),
            ),
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
                display=_display("search"),
            ),
            ToolDef(
                name="quant_get_balance",
                input_schema=_closed_input_schema(),
                handler=_balance_handler,
                description_builder="Get balance.",
                display=_display(),
            ).with_aliases("balance_snapshot"),
            ToolDef(
                name="quant_get_expenses",
                input_schema=_closed_input_schema(),
                handler=_expenses_handler,
                description_builder="Get expenses.",
                display=_display(),
            ),
        )
    )

    pool = compile_tool_execution_snapshot(
        registry,
        ToolPoolRequest(enabled_tool_names=frozenset({"balance_snapshot"})),
    )

    assert [tool["name"] for tool in pool.rendered_tools] == ["quant_get_balance"]
    assert dict(pool.handlers) == {
        "quant_get_balance": _balance_handler,
        "quant_get_expenses": _expenses_handler,
    }


def test_automation_empty_enabled_tool_set_exposes_no_tools() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="quant_get_balance",
                input_schema=_closed_input_schema(),
                handler=_balance_handler,
                description_builder="Get balance.",
                display=_display(),
            ),
        )
    )

    pool = compile_tool_execution_snapshot(
        registry,
        ToolPoolRequest(mode="automation", enabled_tool_names=frozenset()),
    )

    assert pool.rendered_tools == ()
    assert dict(pool.handlers) == {"quant_get_balance": _balance_handler}


def test_automation_terminal_tool_replaces_model_authored_finalizer() -> None:
    async def resolve_completion(_output: dict[str, object]) -> object:
        return None

    terminal = ToolDef(
        name="dream_profile_commit",
        input_schema=_closed_input_schema(),
        handler=_balance_handler,
        description_builder="Commit the Dream profile.",
        runtime=_external_runtime(),
        results=_terminal_result_spec(resolve_completion),
        catalog=_write_catalog(),
        display=_display("action"),
    )
    finalizer = ToolDef(
        name="automation_finalize",
        input_schema=_closed_input_schema(),
        handler=_expenses_handler,
        description_builder="Finalize a model-authored report.",
        runtime=_external_runtime(),
        results=_terminal_result_spec(resolve_completion),
        catalog=_write_catalog(),
        display=_display("action"),
    )

    pool = compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=(terminal, finalizer)),
        ToolPoolRequest(
            mode="automation",
            enabled_tool_names=frozenset(
                {"dream_profile_commit", "automation_finalize"}
            ),
        ),
    )

    assert [tool["name"] for tool in pool.rendered_tools] == ["dream_profile_commit"]
    assert pool.request.enabled_tool_names == frozenset({"dream_profile_commit"})
    assert pool.automation_terminal_tool is not None
    assert pool.automation_terminal_tool.name == "dream_profile_commit"


def test_automation_rejects_multiple_terminal_tools() -> None:
    async def resolve_completion(_output: dict[str, object]) -> object:
        return None

    def terminal(name: str, handler) -> ToolDef:
        return ToolDef(
            name=name,
            input_schema=_closed_input_schema(),
            handler=handler,
            description_builder=f"Run {name}.",
            runtime=_external_runtime(),
            results=_terminal_result_spec(resolve_completion),
            catalog=_write_catalog(),
            display=_display("action"),
        )

    with pytest.raises(
        ToolContractCompilationError,
        match="cannot enable multiple terminal tools",
    ):
        compile_tool_execution_snapshot(
            ToolRegistry(
                tool_defs=(
                    terminal("terminal_a", _balance_handler),
                    terminal("terminal_b", _expenses_handler),
                )
            ),
            ToolPoolRequest(
                mode="automation",
                enabled_tool_names=frozenset({"terminal_a", "terminal_b"}),
            ),
        )


def test_automation_searchable_tool_stays_hidden_behind_search_protocol() -> None:
    deferred_tool = ToolDef(
        name="advanced_analysis",
        input_schema=_closed_input_schema(),
        handler=_expenses_handler,
        description_builder="Optimize a portfolio.",
        catalog=ToolCatalogSpec(exposure="searchable"),
        display=_display("analysis"),
    )
    tool_search = ToolDef(
        name="tool_search",
        input_schema=_closed_input_schema(),
        handler=_expenses_handler,
        description_builder="Search available capabilities.",
        display=_display("search"),
    )
    use_tool = ToolDef(
        name="use_tool",
        input_schema=_closed_input_schema(),
        handler=None,
        description_builder="Invoke a searched capability.",
        catalog=ToolCatalogSpec(permission_class="dynamic"),
        display=_display("command", transparent_wrapper=True),
    )

    pool = compile_tool_execution_snapshot(
        ToolRegistry(tool_defs=(deferred_tool, tool_search, use_tool)),
        ToolPoolRequest(
            mode="automation",
            enabled_tool_names=frozenset({"advanced_analysis"}),
        ),
    )

    assert [tool["name"] for tool in pool.rendered_tools] == [
        "tool_search",
        "use_tool",
    ]
    assert dict(pool.handlers) == {
        "advanced_analysis": _expenses_handler,
        "tool_search": _expenses_handler,
    }
    assert pool.request.enabled_tool_names == frozenset(
        {"advanced_analysis", "tool_search", "use_tool"}
    )


def test_compile_snapshot_never_projects_searchable_tools_as_top_level() -> None:
    searchable_tool = ToolDef(
        name="tool_search",
        input_schema=_closed_input_schema(),
        handler=_expenses_handler,
        description_builder="Search available tools.",
        catalog=ToolCatalogSpec(exposure="searchable"),
        display=_display("search"),
    )
    registry = ToolRegistry(tool_defs=(searchable_tool,))

    hidden_pool = compile_tool_execution_snapshot(registry, ToolPoolRequest())

    assert hidden_pool.rendered_tools == ()


def test_compile_tool_execution_snapshot_uses_request_context_predicates() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
                semantics=ToolSemanticsSpec(
                    is_enabled=lambda request: request.provider == "xai"
                ),
                display=_display("search"),
            ),
        )
    )

    xai_pool = compile_tool_execution_snapshot(
        registry, ToolPoolRequest(provider="xai")
    )
    gemini_pool = compile_tool_execution_snapshot(
        registry, ToolPoolRequest(provider="gemini")
    )

    assert xai_pool.rendered_tools == ({"type": "x_search"},)
    assert gemini_pool.rendered_tools == ()


def test_deepseek_snapshot_uses_only_wire_supported_request_tools() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
                display=_display("search"),
            ),
            ToolDef(
                name="quant_get_balance",
                input_schema=_closed_input_schema(),
                handler=_balance_handler,
                description_builder="Get balance.",
                display=_display(),
            ),
        )
    )
    unsupported_only = compile_tool_execution_snapshot(
        registry,
        ToolPoolRequest(
            provider="deepseek",
            disabled_tool_names=frozenset({"quant_get_balance"}),
        ),
    )
    mixed = compile_tool_execution_snapshot(
        registry,
        ToolPoolRequest(provider="deepseek"),
    )

    assert unsupported_only.provider_tools() == []
    assert unsupported_only.wire_tools == ()
    assert unsupported_only.get_tool_def("x_search") is not None
    assert mixed.provider_tools() == [
        {
            "type": "function",
            "name": "quant_get_balance",
            "description": "Get balance.",
            "parameters": _closed_input_schema(),
            "strict": False,
        }
    ]
    assert [thaw_json_value(tool) for tool in mixed.wire_tools] == (
        mixed.provider_tools()
    )


def test_tool_registry_get_resolves_aliases() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="canonical_read",
                input_schema=_closed_input_schema(),
                handler=_expenses_handler,
                description_builder="Get live market data.",
                display=_display(),
            ).with_aliases("read_alias"),
        )
    )

    resolved = registry.get("read_alias")

    assert resolved is not None
    assert resolved.name == "canonical_read"


def test_execution_snapshot_freezes_contract_and_returns_provider_copies() -> None:
    source_schema = {
        "type": "object",
        "properties": {"scope": {"type": "string"}},
        "additionalProperties": False,
    }
    registry = ToolRegistry(
        (
            ToolDef(
                name="ledger_read",
                input_schema=source_schema,
                handler=_balance_handler,
                display=_display(),
            ),
        )
    )
    snapshot = compile_tool_execution_snapshot(registry)

    source_schema["properties"]["scope"]["type"] = "number"
    first_render = snapshot.provider_tools()
    first_render[0]["parameters"]["properties"]["scope"]["type"] = "boolean"

    assert (
        snapshot.get_tool_def("ledger_read").input_schema["properties"]["scope"]["type"]
        == "string"
    )
    assert (
        snapshot.provider_tools()[0]["parameters"]["properties"]["scope"]["type"]
        == "string"
    )


def test_execution_snapshot_id_covers_contract_and_request() -> None:
    def _registry(version: str) -> ToolRegistry:
        return ToolRegistry(
            (
                ToolDef(
                    name="ledger_read",
                    input_schema=_closed_input_schema(),
                    handler=_balance_handler,
                    catalog=ToolCatalogSpec(contract_version=version),
                    display=_display(),
                ),
            )
        )

    base = compile_tool_execution_snapshot(_registry("1"))
    changed_contract = compile_tool_execution_snapshot(_registry("2"))
    changed_request = compile_tool_execution_snapshot(
        _registry("1"), ToolPoolRequest(provider="glm")
    )

    assert (
        len(
            {
                base.snapshot_id,
                changed_contract.snapshot_id,
                changed_request.snapshot_id,
            }
        )
        == 3
    )


def test_execution_snapshot_enforces_permission_execution_truth_table() -> None:
    def tool(
        name: str,
        *,
        permission_class: str,
        execution_mode: ExecutionMode,
        write_claim: bool,
        logical_identity: bool = True,
    ) -> ToolDef:
        return ToolDef(
            name=name,
            input_schema=_closed_input_schema(),
            handler=_balance_handler,
            runtime=ToolRuntimeSpec(
                execution_mode=execution_mode,
                logical_identity_builder=(
                    (lambda _arguments: {"operation": name})
                    if execution_mode is ExecutionMode.WORKSPACE_WRITE
                    and logical_identity
                    else None
                ),
            ),
            catalog=ToolCatalogSpec(
                permission_class=permission_class,  # type: ignore[arg-type]
                resource_claims=(
                    (ResourceClaim("runtime", name, "write"),) if write_claim else ()
                ),
            ),
            display=_display("action"),
        )

    allowed = (
        tool(
            "workspace_call_identity",
            permission_class="read",
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            write_claim=True,
            logical_identity=False,
        ),
        tool(
            "read",
            permission_class="read",
            execution_mode=ExecutionMode.READ,
            write_claim=False,
        ),
        tool(
            "workspace",
            permission_class="read",
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            write_claim=True,
        ),
        tool(
            "external",
            permission_class="write",
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
            write_claim=True,
        ),
    )
    for tool_def in allowed:
        compile_tool_execution_snapshot(ToolRegistry((tool_def,)))

    rejected = (
        tool(
            "write_as_read",
            permission_class="write",
            execution_mode=ExecutionMode.READ,
            write_claim=False,
        ),
        tool(
            "write_as_workspace",
            permission_class="write",
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            write_claim=True,
        ),
        tool(
            "external_without_permission",
            permission_class="read",
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
            write_claim=True,
        ),
        tool(
            "read_with_write_claim",
            permission_class="read",
            execution_mode=ExecutionMode.READ,
            write_claim=True,
        ),
        tool(
            "workspace_without_claim",
            permission_class="read",
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            write_claim=False,
        ),
        tool(
            "external_without_claim",
            permission_class="write",
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
            write_claim=False,
        ),
    )
    for tool_def in rejected:
        with pytest.raises(ToolContractCompilationError):
            compile_tool_execution_snapshot(ToolRegistry((tool_def,)))


@pytest.mark.parametrize(
    ("tool_def", "message"),
    [
        (
            ToolDef(
                name="open_input",
                input_schema={"type": "object", "additionalProperties": True},
                handler=_balance_handler,
                display=_display(),
            ),
            "unbounded input object",
        ),
        (
            ToolDef(
                name="unclaimed_write",
                input_schema=_closed_input_schema(),
                handler=_balance_handler,
                runtime=_external_runtime(),
                catalog=ToolCatalogSpec(permission_class="write"),
                display=_display("action"),
            ),
            "require a resource claim",
        ),
        (
            ToolDef(
                name="invalid_schema",
                input_schema={
                    "type": "not-a-json-schema-type",
                    "additionalProperties": False,
                },
                handler=_balance_handler,
                display=_display(),
            ),
            "not valid JSON Schema",
        ),
    ],
)
def test_execution_snapshot_rejects_incoherent_contracts(
    tool_def: ToolDef,
    message: str,
) -> None:
    with pytest.raises(ToolContractCompilationError, match=message):
        compile_tool_execution_snapshot(ToolRegistry((tool_def,)))


def test_execution_snapshot_requires_exact_runtime_bindings() -> None:
    tool_def = ToolDef(
        name="claimed_write",
        input_schema=_closed_input_schema(),
        handler=_balance_handler,
        runtime=_external_runtime(),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("ledger", "*", "write"),),
        ),
        display=_display("action"),
    )

    with pytest.raises(ToolContractCompilationError, match="missing"):
        compile_tool_execution_snapshot(
            ToolRegistry((tool_def,))
        ).with_runtime_handlers({})


def test_execution_snapshot_binds_behavior_and_allows_only_marked_wrappers() -> None:
    async def first_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {"first": arguments}

    async def second_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {"second": arguments}

    def _snapshot(handler: object):
        return compile_tool_execution_snapshot(
            ToolRegistry(
                (
                    ToolDef(
                        name="behavior_read",
                        input_schema=_closed_input_schema(),
                        handler=handler,  # type: ignore[arg-type]
                        display=_display(),
                    ),
                )
            )
        )

    first = _snapshot(first_handler)
    second = _snapshot(second_handler)
    assert first.snapshot_id != second.snapshot_id

    with pytest.raises(ToolContractCompilationError, match="marked one-for-one"):
        first.with_runtime_handlers({"behavior_read": second_handler})

    async def wrapper(arguments: dict[str, object]) -> dict[str, object]:
        return await first_handler(arguments)

    marked = mark_runtime_tool_handler_wrapper(wrapper, origin=first_handler)
    rebound = first.with_runtime_handlers({"behavior_read": marked})
    assert rebound.snapshot_id == first.snapshot_id
    assert rebound.get_handler("behavior_read") is marked

    async def outer_wrapper(arguments: dict[str, object]) -> dict[str, object]:
        return await marked(arguments)

    nested = mark_runtime_tool_handler_wrapper(outer_wrapper, origin=marked)
    nested_snapshot = rebound.with_runtime_handlers({"behavior_read": nested})
    assert nested_snapshot.recompile(nested_snapshot.request).snapshot_id == (
        first.snapshot_id
    )


def test_compiler_rejects_dynamic_local_handlers_and_nested_open_schemas() -> None:
    dynamic_local = ToolDef(
        name="dynamic_local",
        input_schema=_closed_input_schema(),
        handler=_balance_handler,
        catalog=ToolCatalogSpec(permission_class="dynamic"),
        display=_display(),
    )
    with pytest.raises(
        ToolContractCompilationError,
        match="reserved for transparent protocol wrappers",
    ):
        compile_tool_execution_snapshot(ToolRegistry((dynamic_local,)))

    nested_open = ToolDef(
        name="nested_open",
        input_schema={
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "additionalProperties": True,
                }
            },
            "additionalProperties": False,
        },
        handler=_balance_handler,
        display=_display(),
    )
    with pytest.raises(ToolContractCompilationError, match=r"nested_open.*properties"):
        compile_tool_execution_snapshot(ToolRegistry((nested_open,)))

    explicit = ToolRegistry(
        (
            replace(
                nested_open,
                catalog=ToolCatalogSpec(
                    open_input_schema_paths=("$.properties.payload",)
                ),
            ),
        )
    )
    assert compile_tool_execution_snapshot(explicit).get_tool_def("nested_open")

    closed_union = ToolDef(
        name="closed_union",
        input_schema={
            "type": "object",
            "anyOf": [
                {
                    "type": "object",
                    "properties": {"action": {"const": "create"}},
                    "required": ["action"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {"action": {"const": "revise"}},
                    "required": ["action"],
                    "additionalProperties": False,
                },
            ],
        },
        handler=_balance_handler,
        display=_display(),
    )
    assert compile_tool_execution_snapshot(ToolRegistry((closed_union,))).get_tool_def(
        "closed_union"
    )

    open_union = replace(
        closed_union,
        name="open_union",
        input_schema={
            "type": "object",
            "anyOf": [
                closed_union.input_schema["anyOf"][0],
                {"type": "object", "additionalProperties": True},
            ],
        },
    )
    with pytest.raises(ToolContractCompilationError, match="unbounded input object"):
        compile_tool_execution_snapshot(ToolRegistry((open_union,)))


def test_snapshot_freezes_exact_gemini_wire_projection_and_request() -> None:
    from vestry.infrastructure.clients.gemini_responses import GeminiResponsesClient

    request = ToolPoolRequest(
        provider="gemini",
        model="gemini-test",
        provider_tool_variant="generative_language",
        route="vestry_loop",
        mode="chat",
        automation_grants=({"tool_name": "balance_read"},),
    )
    snapshot = compile_tool_execution_snapshot(
        ToolRegistry(
            (
                ToolDef(
                    name="balance_read",
                    input_schema=_closed_input_schema(),
                    handler=_balance_handler,
                    description_builder="Read balance.",
                    display=_display(),
                ),
            )
        ),
        request,
    )
    client = GeminiResponsesClient()
    expected_wire = [thaw_json_value(tool) for tool in snapshot.wire_tools]

    assert snapshot.wire_format == "gemini"
    assert client._tools_to_gemini(snapshot.provider_tools()) == expected_wire
    assert (
        tool_pool_request_from_payload(tool_pool_request_payload(snapshot.request))
        == snapshot.request
    )
    assert isinstance(hash(snapshot.request), int)
    with pytest.raises(ValueError, match="invalid field set"):
        tool_pool_request_from_payload({"provider": "gemini"})


def test_canonical_tool_registry_exposes_core_and_defers_searchable_capabilities() -> (
    None
):
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    tools = registry.provider_tools()
    assert not any(tool.get("type") == "code_interpreter" for tool in tools)

    function_tools = [tool for tool in tools if tool.get("type") == "function"]
    function_names = {tool["name"] for tool in function_tools}
    assert "web_search" in function_names
    assert "analysis_exec" in function_names
    assert "analysis_write" in function_names
    assert "quant_get_balance" in function_names
    assert "propose_transaction" in function_names

    balance_tool = next(
        tool for tool in function_tools if tool["name"] == "quant_get_balance"
    )
    assert balance_tool["strict"] is False
    assert balance_tool["parameters"]["type"] == "object"
    assert isinstance(balance_tool["description"], str)
    web_search_tool = next(
        tool for tool in function_tools if tool["name"] == "web_search"
    )
    assert web_search_tool["parameters"]["required"] == ["query"]
    # Searchable proposal capabilities are intentionally absent from the
    # provider's initial schema payload. The model resolves them through
    # tool_search/use_tool only when needed.
    assert "propose_installment" not in function_names
    installment_def = registry.get_tool_def("propose_installment")
    assert installment_def is not None
    assert installment_def.catalog.exposure == "searchable"
    assert "propose_installment" in registry.handlers
    assert "quant_get_balance" in registry.handlers


@pytest.mark.parametrize("provider", ["deepseek", "glm", "qwen"])
def test_normal_agent_tool_surface_keeps_specialized_flows_searchable(
    provider: str,
) -> None:
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    registry = create_tool_registry(
        quant_agent=SimpleNamespace(),
        proposal_service=construction_only_proposal_service(),
        analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
        web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    snapshot = compile_tool_execution_snapshot(
        registry,
        build_vestry_loop_tool_pool_request(provider=provider),
    )
    tools = snapshot.provider_tools()
    direct_names = {tool["name"] for tool in tools if tool.get("type") == "function"}
    specialized_names = {
        "bookkeeping_suggest_defaults",
        "ledger_card_statement_read",
        "ledger_credit_card_payment_options_read",
        "ledger_merchant_spending_summary",
        "ledger_subscriptions_read",
        "ledger_upcoming_payments_read",
        "propose_account_reconciliation",
        "propose_credit_card_payment",
        "subscription_search",
    }

    assert {
        "analysis_exec",
        "analysis_write",
        "tool_search",
        "use_tool",
    } <= direct_names
    assert len(direct_names) < len(snapshot.handlers)
    assert not direct_names & specialized_names
    assert all(
        registry.get(name).catalog.exposure == "searchable"
        for name in specialized_names
    )
    assert specialized_names <= snapshot.handlers.keys()


def test_compile_tool_snapshot_for_turn_disables_native_web_search_unless_enabled() -> (
    None
):
    from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn

    registry = compile_tool_execution_snapshot(
        ToolRegistry(
            tool_defs=(
                ToolDef(
                    name="web_search",
                    input_schema={},
                    handler=NativeToolAdapter(name="web_search"),
                    description_builder="Search the web.",
                    display=_display("search"),
                ),
                ToolDef(
                    name="x_search",
                    input_schema={},
                    handler=NativeToolAdapter(name="x_search"),
                    description_builder="Search X.",
                    display=_display("search"),
                ),
                ToolDef(
                    name="quant_get_expenses",
                    input_schema=_closed_input_schema(),
                    handler=_expenses_handler,
                    description_builder="Get expenses.",
                    display=_display(),
                ),
                ToolDef(
                    name="quant_get_balance",
                    input_schema=_closed_input_schema(),
                    handler=_balance_handler,
                    description_builder="Get balance.",
                    display=_display(),
                ),
            )
        ),
        build_vestry_loop_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        ),
    )

    disabled = compile_tool_snapshot_for_turn(
        registry,
        request_metadata={"web_search_enabled": False},
    )
    enabled = compile_tool_snapshot_for_turn(
        registry,
        request_metadata={"web_search_enabled": True},
    )

    assert disabled.provider_tools() == [
        {
            "type": "function",
            "name": "quant_get_expenses",
            "description": "Get expenses.",
            "parameters": _closed_input_schema(),
            "strict": False,
        },
        {
            "type": "function",
            "name": "quant_get_balance",
            "description": "Get balance.",
            "parameters": _closed_input_schema(),
            "strict": False,
        },
    ]
    enabled_tools = enabled.provider_tools()
    assert enabled_tools[0] == {"type": "web_search"}
    assert enabled_tools[1]["name"] == "quant_get_expenses"
    assert enabled_tools[2]["name"] == "quant_get_balance"
    assert enabled.get_tool_def("x_search") is not None


def test_compile_tool_snapshot_for_turn_keeps_deferred_tool_handlers() -> None:
    from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn

    registry = compile_tool_execution_snapshot(
        ToolRegistry(
            tool_defs=(
                ToolDef(
                    name="quant_get_balance",
                    input_schema=_closed_input_schema(),
                    handler=_balance_handler,
                    description_builder="Get balance.",
                    display=_display(),
                ),
                ToolDef(
                    name="quant_account_snapshot",
                    input_schema=_closed_input_schema(),
                    handler=_expenses_handler,
                    description_builder="List accounts.",
                    catalog=ToolCatalogSpec(exposure="searchable"),
                    display=_display(),
                ),
            )
        ),
        build_vestry_loop_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        ),
    )

    scoped = compile_tool_snapshot_for_turn(
        registry,
        request_metadata={"web_search_enabled": True},
    )

    rendered_names = {tool["name"] for tool in scoped.provider_tools()}
    # Deferred tools stay hidden from the model until tool_search surfaces them.
    assert "quant_account_snapshot" not in rendered_names
    assert "quant_get_balance" in rendered_names
    # ...but their handlers must remain registered so they execute once discovered.
    assert "quant_account_snapshot" in scoped.handlers
    assert "quant_get_balance" in scoped.handlers


def test_automation_resume_keeps_explicit_native_web_tool_enabled() -> None:
    from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn

    registry = compile_tool_execution_snapshot(
        ToolRegistry(
            tool_defs=(
                ToolDef(
                    name="web_search",
                    input_schema={},
                    handler=NativeToolAdapter(name="web_search"),
                    description_builder="Search the web.",
                    display=_display("search"),
                ),
            )
        ),
        ToolPoolRequest(
            provider="xai",
            model="grok-test",
            route="vestry_loop",
            mode="automation",
            enabled_tool_names=frozenset({"web_search"}),
            automation_id="automation-1",
            automation_user_id="tenant-1",
        ),
    )

    # Detached permission continuations do not rebuild the original boolean
    # web-search flag, but they do restore the frozen enabled-tool snapshot.
    scoped = compile_tool_snapshot_for_turn(
        registry,
        request_metadata={},
    )

    assert scoped.provider_tools() == [{"type": "web_search"}]


def test_canonical_tool_registry_uses_stable_search_and_dispatch_protocol() -> None:
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry
    from vestry.orchestrator.tools.spec import _ASK_USER_QUESTION_TOOL

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    function_tools = [
        tool for tool in registry.provider_tools() if tool.get("type") == "function"
    ]
    function_names = {tool["name"] for tool in function_tools}

    assert "tool_search" in function_names
    assert "use_tool" in function_names
    assert "ask_user_question" in function_names
    ask_tool = registry.get_tool_def("ask_user_question")
    assert ask_tool is not None
    assert ask_tool.catalog.exposure == "direct"
    assert ask_tool.display.result_kind == "table"
    assert (
        "shared finite-choice clarification gate"
        in (_ASK_USER_QUESTION_TOOL["description"])
    )


def test_ask_user_question_error_display_uses_short_summary() -> None:
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    ask_tool = registry.get_tool_def("ask_user_question")
    assert ask_tool is not None
    error_summary = (
        "ask_user_question failed: ValueError: Each question must ask exactly "
        "one decision; split compound clarifications into separate questions"
    )

    display = build_tool_result_display(
        ask_tool,
        tool_name="ask_user_question",
        summary=error_summary,
        output={
            "kind": "tool_error",
            "error_code": "tool_execution_failed",
            "summary": error_summary,
        },
        status="error",
    )

    assert display["label"] == "Question could not be shown"


def test_default_vestry_loop_tool_pool_request_encodes_route_and_mode() -> None:
    vestry_loop_request = build_vestry_loop_tool_pool_request(
        provider="gemini",
        model="gemini-test",
    )

    assert vestry_loop_request == ToolPoolRequest(
        provider="gemini",
        model="gemini-test",
        route="vestry_loop",
        mode="chat",
    )


def test_catalog_and_discovery_share_one_frozen_contract_fingerprint(monkeypatch):
    from vestry.orchestrator import tool_pool

    digest = ToolDef.contract_digest.fget
    captured = []

    def counted(tool):
        captured.append(tool.name)
        return digest(tool)

    monkeypatch.setattr(ToolDef, 'contract_digest', property(counted))
    definition = ToolDef(
        name='first', input_schema=_closed_input_schema(),
        handler=_balance_handler, display=_display(),
    )
    registry = ToolRegistry((definition, replace(definition, name='tool_search')))
    assert sorted(captured) == ['first', 'tool_search']
    assert registry.catalog_revision == tool_pool._catalog_revision(registry.tool_defs)
    assert registry.discovery_catalog_revision == tool_pool._catalog_revision(
        tuple(tool for tool in registry.tool_defs if tool.name != 'tool_search')
    )
