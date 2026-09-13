from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolResultSpec,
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
        results=_terminal_result_spec(resolve_completion),
        catalog=_write_catalog(),
        display=_display("action"),
    )
    finalizer = ToolDef(
        name="automation_finalize",
        input_schema=_closed_input_schema(),
        handler=_expenses_handler,
        description_builder="Finalize a model-authored report.",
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
        name="risk_optimize_allocation",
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
            enabled_tool_names=frozenset({"risk_optimize_allocation"}),
        ),
    )

    assert [tool["name"] for tool in pool.rendered_tools] == [
        "tool_search",
        "use_tool",
    ]
    assert dict(pool.handlers) == {
        "risk_optimize_allocation": _expenses_handler,
        "tool_search": _expenses_handler,
    }
    assert pool.request.enabled_tool_names == frozenset(
        {"risk_optimize_allocation", "tool_search", "use_tool"}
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
                name="code_interpreter",
                input_schema={},
                handler=NativeToolAdapter(name="code_interpreter"),
                description_builder="Run code.",
                display=_display("command"),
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
    assert mixed.get_tool_def("code_interpreter") is not None


def test_tool_registry_get_resolves_aliases() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="market_snapshot",
                input_schema=_closed_input_schema(),
                handler=_expenses_handler,
                description_builder="Get live market data.",
                display=_display(),
            ).with_aliases("scout_market_snapshot"),
        )
    )

    resolved = registry.get("scout_market_snapshot")

    assert resolved is not None
    assert resolved.name == "market_snapshot"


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
                catalog=ToolCatalogSpec(permission_class="write"),
                display=_display("action"),
            ),
            "require a resource claim",
        ),
        (
            ToolDef(
                name="unvalidated_output",
                input_schema=_closed_input_schema(),
                handler=_balance_handler,
                results=ToolResultSpec(output_schema={"type": "object"}),
                display=_display(),
            ),
            "must be declared together",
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


def test_create_all_tools_exposes_core_and_defers_searchable_capabilities() -> None:
    from vestry.orchestrator.tools import create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
    )

    tools = registry.provider_tools()
    assert tools[0] == {"type": "code_interpreter"}

    function_tools = [tool for tool in tools if tool.get("type") == "function"]
    function_names = {tool["name"] for tool in function_tools}
    assert "web_search" in function_names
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


def test_create_all_tools_uses_stable_search_and_dispatch_protocol() -> None:
    from vestry.orchestrator.tools import _ASK_USER_QUESTION_TOOL, create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
    )

    function_tools = [
        tool for tool in registry.provider_tools() if tool.get("type") == "function"
    ]
    function_names = {tool["name"] for tool in function_tools}

    assert "tool_search" in function_names
    assert "use_tool" in function_names
    assert "ask_user_question" in function_names
    assert "risk_optimize_allocation" not in function_names
    assert "quant_eval_formula" not in function_names

    always_available = registry.get_tool_def("risk_optimize_allocation")
    assert always_available is not None
    assert always_available.catalog.exposure == "searchable"

    formula_tool = registry.get_tool_def("quant_eval_formula")
    assert formula_tool is not None
    assert formula_tool.catalog.exposure == "searchable"

    ask_tool = registry.get_tool_def("ask_user_question")
    assert ask_tool is not None
    assert ask_tool.catalog.exposure == "direct"
    assert ask_tool.display.result_kind == "table"
    assert (
        "shared finite-choice clarification gate"
        in (_ASK_USER_QUESTION_TOOL["description"])
    )


@pytest.mark.asyncio
async def test_quant_eval_formula_is_discoverable_by_exact_name() -> None:
    from vestry.orchestrator.tools import create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
    )
    search_tool = registry.get_tool_def("tool_search")
    assert search_tool is not None
    assert search_tool.custom_handler is not None

    result = await search_tool.custom_handler({"exact": "quant_eval_formula"})

    assert result["summary"] == "Found 1 callable capabilities."
    assert result["confidence"] == "exact"
    assert [item["tool_ref"] for item in result["results"]] == ["quant_eval_formula@4"]


def test_ask_user_question_error_display_uses_short_summary() -> None:
    from vestry.orchestrator.tools import create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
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

    assert display["label"] == "Double checking question"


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
