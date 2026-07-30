from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolCatalogSpec,
    ToolDef,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_display import build_tool_result_display
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    assemble_tool_pool,
    build_vestry_loop_tool_pool_request,
)


async def _balance_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


async def _expenses_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def test_assemble_tool_pool_filters_by_enabled_names_and_keeps_handlers() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="web_search",
                input_schema={},
                handler=NativeToolAdapter(name="web_search"),
                description_builder="Search the web.",
            ),
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
            ),
            ToolDef(
                name="quant_get_balance",
                input_schema={"type": "object", "properties": {}},
                handler=_balance_handler,
                description_builder="Get balance.",
            ).with_aliases("balance_snapshot"),
            ToolDef(
                name="quant_get_expenses",
                input_schema={"type": "object", "properties": {}},
                handler=_expenses_handler,
                description_builder="Get expenses.",
            ),
        )
    )

    pool = assemble_tool_pool(
        registry,
        ToolPoolRequest(enabled_tool_names=frozenset({"balance_snapshot"})),
    )

    assert [tool["name"] for tool in pool.rendered_tools] == ["quant_get_balance"]
    assert pool.custom_tool_handlers == {"quant_get_balance": _balance_handler}


def test_automation_empty_enabled_tool_set_exposes_no_tools() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="quant_get_balance",
                input_schema={"type": "object", "properties": {}},
                handler=_balance_handler,
                description_builder="Get balance.",
            ),
        )
    )

    pool = assemble_tool_pool(
        registry,
        ToolPoolRequest(mode="automation", enabled_tool_names=frozenset()),
    )

    assert pool.rendered_tools == ()
    assert pool.custom_tool_handlers == {}


def test_automation_searchable_tool_stays_hidden_behind_search_protocol() -> None:
    deferred_tool = ToolDef(
        name="risk_optimize_allocation",
        input_schema={"type": "object", "properties": {}},
        handler=_expenses_handler,
        description_builder="Optimize a portfolio.",
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    tool_search = ToolDef(
        name="tool_search",
        input_schema={"type": "object", "properties": {}},
        handler=_expenses_handler,
        description_builder="Search available capabilities.",
    )
    use_tool = ToolDef(
        name="use_tool",
        input_schema={"type": "object", "properties": {}},
        handler=None,
        description_builder="Invoke a searched capability.",
    )

    pool = assemble_tool_pool(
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
    assert pool.custom_tool_handlers == {"tool_search": _expenses_handler}
    assert pool.request.enabled_tool_names == frozenset(
        {"risk_optimize_allocation", "tool_search", "use_tool"}
    )


def test_assemble_tool_pool_never_projects_searchable_tools_as_top_level() -> None:
    searchable_tool = ToolDef(
        name="tool_search",
        input_schema={"type": "object", "properties": {}},
        handler=_expenses_handler,
        description_builder="Search available tools.",
        catalog=ToolCatalogSpec(exposure="searchable"),
    )
    registry = ToolRegistry(tool_defs=(searchable_tool,))

    hidden_pool = assemble_tool_pool(registry, ToolPoolRequest())

    assert hidden_pool.rendered_tools == ()


def test_assemble_tool_pool_uses_request_context_predicates() -> None:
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
            ),
        )
    )

    xai_pool = assemble_tool_pool(registry, ToolPoolRequest(provider="xai"))
    gemini_pool = assemble_tool_pool(registry, ToolPoolRequest(provider="gemini"))

    assert xai_pool.rendered_tools == ({"type": "x_search"},)
    assert gemini_pool.rendered_tools == ()


def test_tool_registry_get_resolves_aliases() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="market_snapshot",
                input_schema={"type": "object", "properties": {}},
                handler=_expenses_handler,
                description_builder="Get live market data.",
            ).with_aliases("scout_market_snapshot"),
        )
    )

    resolved = registry.get("scout_market_snapshot")

    assert resolved is not None
    assert resolved.name == "market_snapshot"


def test_create_all_tools_exposes_core_and_defers_searchable_capabilities() -> None:
    from vestry.orchestrator.tools import create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
    )

    assert registry.tools[:3] == [
        {"type": "web_search"},
        {"type": "x_search"},
        {"type": "code_interpreter"},
    ]

    function_tools = [tool for tool in registry.tools if tool.get("type") == "function"]
    function_names = {tool["name"] for tool in function_tools}
    assert "quant_get_balance" in function_names
    assert "propose_transaction" in function_names

    balance_tool = next(
        tool for tool in function_tools if tool["name"] == "quant_get_balance"
    )
    assert balance_tool["strict"] is False
    assert balance_tool["parameters"]["type"] == "object"
    assert isinstance(balance_tool["description"], str)
    # Searchable proposal capabilities are intentionally absent from the
    # provider's initial schema payload. The model resolves them through
    # tool_search/use_tool only when needed.
    assert "propose_installment" not in function_names
    installment_def = registry.get_tool_def("propose_installment")
    assert installment_def is not None
    assert installment_def.catalog.exposure == "searchable"
    assert "propose_installment" in registry.custom_tool_handlers
    assert "quant_get_balance" in registry.custom_tool_handlers


def test_scope_tool_registry_for_turn_disables_native_web_search_unless_enabled() -> (
    None
):
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.loop.execution import scope_tool_registry_for_turn

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={"quant_get_balance": _balance_handler},
        tool_defs=(
            ToolDef(
                name="web_search",
                input_schema={},
                handler=NativeToolAdapter(name="web_search"),
                description_builder="Search the web.",
            ),
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
            ),
            ToolDef(
                name="quant_get_expenses",
                input_schema={"type": "object", "properties": {}},
                handler=_expenses_handler,
                description_builder="Get expenses.",
            ),
            ToolDef(
                name="quant_get_balance",
                input_schema={"type": "object", "properties": {}},
                handler=_balance_handler,
                description_builder="Get balance.",
            ),
        ),
        request_ctx=build_vestry_loop_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        ),
    )

    disabled = scope_tool_registry_for_turn(
        registry,
        request_metadata={"native_web_search_enabled": False},
    )
    enabled = scope_tool_registry_for_turn(
        registry,
        request_metadata={"native_web_search_enabled": True},
    )

    assert disabled.tools == [
        {
            "type": "function",
            "name": "quant_get_expenses",
            "description": "Get expenses.",
            "parameters": {"type": "object", "properties": {}},
            "strict": False,
        },
        {
            "type": "function",
            "name": "quant_get_balance",
            "description": "Get balance.",
            "parameters": {"type": "object", "properties": {}},
            "strict": False,
        },
    ]
    assert enabled.tools[0] == {"type": "web_search"}
    assert enabled.tools[1] == {"type": "x_search"}
    assert enabled.tools[2]["name"] == "quant_get_expenses"
    assert enabled.tools[3]["name"] == "quant_get_balance"


def test_scope_tool_registry_for_turn_keeps_deferred_tool_handlers() -> None:
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.loop.execution import scope_tool_registry_for_turn

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={
            "quant_get_balance": _balance_handler,
            "quant_get_accounts": _expenses_handler,
        },
        tool_defs=(
            ToolDef(
                name="quant_get_balance",
                input_schema={"type": "object", "properties": {}},
                handler=_balance_handler,
                description_builder="Get balance.",
            ),
            ToolDef(
                name="quant_get_accounts",
                input_schema={"type": "object", "properties": {}},
                handler=_expenses_handler,
                description_builder="List accounts.",
                catalog=ToolCatalogSpec(exposure="searchable"),
            ),
        ),
        request_ctx=build_vestry_loop_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        ),
    )

    scoped = scope_tool_registry_for_turn(
        registry,
        request_metadata={"native_web_search_enabled": True},
    )

    rendered_names = {tool["name"] for tool in scoped.tools}
    # Deferred tools stay hidden from the model until tool_search surfaces them.
    assert "quant_get_accounts" not in rendered_names
    assert "quant_get_balance" in rendered_names
    # ...but their handlers must remain registered so they execute once discovered.
    assert "quant_get_accounts" in scoped.custom_tool_handlers
    assert "quant_get_balance" in scoped.custom_tool_handlers


def test_automation_resume_keeps_explicit_native_web_tool_enabled() -> None:
    from vestry.orchestrator.tools import ResponseToolRegistry
    from vestry.runtime.loop.execution import scope_tool_registry_for_turn

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={},
        tool_defs=(
            ToolDef(
                name="web_search",
                input_schema={},
                handler=NativeToolAdapter(name="web_search"),
                description_builder="Search the web.",
            ),
        ),
        request_ctx=ToolPoolRequest(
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
    scoped = scope_tool_registry_for_turn(
        registry,
        request_metadata={},
    )

    assert scoped.tools == [{"type": "web_search"}]


def test_create_all_tools_uses_stable_search_and_dispatch_protocol() -> None:
    from vestry.orchestrator.tools import _ASK_USER_QUESTION_TOOL, create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=None,
    )

    function_tools = [tool for tool in registry.tools if tool.get("type") == "function"]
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
    assert "ask each transaction separately" in _ASK_USER_QUESTION_TOOL["description"]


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
    assert [item["tool_ref"] for item in result["results"]] == [
        "quant_eval_formula@1"
    ]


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
