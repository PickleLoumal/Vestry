from __future__ import annotations

from types import SimpleNamespace

from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolDef,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_display import build_tool_result_display
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    assemble_tool_pool,
    build_langgraph_tool_pool_request,
    build_orchestrator_tool_pool_request,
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
                name="travel_destination_cost_search",
                input_schema={"type": "object", "properties": {}},
                handler=_expenses_handler,
                description_builder="Research destination costs.",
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


def test_automation_explicit_tool_bypasses_deferred_catalog_hiding() -> None:
    deferred_tool = ToolDef(
        name="risk_optimize_allocation",
        input_schema={"type": "object", "properties": {}},
        handler=_expenses_handler,
        description_builder="Optimize a portfolio.",
        semantics=ToolSemanticsSpec(should_defer=True),
    )

    pool = assemble_tool_pool(
        ToolRegistry(tool_defs=(deferred_tool,)),
        ToolPoolRequest(
            mode="automation",
            enabled_tool_names=frozenset({"risk_optimize_allocation"}),
        ),
    )

    assert [tool["name"] for tool in pool.rendered_tools] == [
        "risk_optimize_allocation"
    ]


def test_assemble_tool_pool_skips_deferred_tools_until_discovered() -> None:
    deferred_tool = ToolDef(
        name="tool_search",
        input_schema={"type": "object", "properties": {}},
        handler=_expenses_handler,
        description_builder="Search available tools.",
        semantics=ToolSemanticsSpec(should_defer=True),
    )
    registry = ToolRegistry(tool_defs=(deferred_tool,))

    hidden_pool = assemble_tool_pool(registry, ToolPoolRequest())
    discovered_pool = assemble_tool_pool(
        registry,
        ToolPoolRequest(discovered_tool_names=frozenset({"tool_search"})),
    )

    assert hidden_pool.rendered_tools == ()
    assert [tool["name"] for tool in discovered_pool.rendered_tools] == ["tool_search"]


def test_assemble_tool_pool_uses_request_context_predicates() -> None:
    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="x_search",
                input_schema={},
                handler=NativeToolAdapter(name="x_search"),
                description_builder="Search X.",
                semantics=ToolSemanticsSpec(is_enabled=lambda request: request.provider == "xai"),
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


def test_create_all_tools_preserves_legacy_registry_shape() -> None:
    from vestry.orchestrator.tools import create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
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

    balance_tool = next(tool for tool in function_tools if tool["name"] == "quant_get_balance")
    assert balance_tool["strict"] is False
    assert balance_tool["parameters"]["type"] == "object"
    assert isinstance(balance_tool["description"], str)
    installment_tool = next(tool for tool in function_tools if tool["name"] == "propose_installment")
    assert "ask_user_question for every missing installment" in installment_tool["description"]
    assert "including name" in installment_tool["description"]
    assert "Never ask installment intake fields in a plain-text reply" in installment_tool["description"]
    assert "Do not default currency/frequency/category/tags" in installment_tool["description"]
    assert "currency" in installment_tool["parameters"]["required"]
    assert "frequency" in installment_tool["parameters"]["required"]
    assert "category_id" in installment_tool["parameters"]["required"]
    assert "tags" in installment_tool["parameters"]["required"]
    assert "next_due_date" not in installment_tool["parameters"]["required"]
    assert "quant_get_balance" in registry.custom_tool_handlers


def test_request_scoped_tool_registry_disables_native_web_search_unless_enabled() -> None:
    from vestry.orchestrator.langgraph.nodes import _request_scoped_tool_registry
    from vestry.orchestrator.tools import ResponseToolRegistry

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
                name="travel_destination_cost_search",
                input_schema={"type": "object", "properties": {}},
                handler=_expenses_handler,
                description_builder="Research destination costs.",
            ),
            ToolDef(
                name="quant_get_balance",
                input_schema={"type": "object", "properties": {}},
                handler=_balance_handler,
                description_builder="Get balance.",
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        ),
    )

    disabled = _request_scoped_tool_registry(
        registry,
        request_metadata={"native_web_search_enabled": False},
    )
    enabled = _request_scoped_tool_registry(
        registry,
        request_metadata={"native_web_search_enabled": True},
    )

    assert disabled.tools == [
        {
            "type": "function",
            "name": "travel_destination_cost_search",
            "description": "Research destination costs.",
            "parameters": {"type": "object", "properties": {}},
            "strict": False,
        },
        {
            "type": "function",
            "name": "quant_get_balance",
            "description": "Get balance.",
            "parameters": {"type": "object", "properties": {}},
            "strict": False,
        }
    ]
    assert enabled.tools[0] == {"type": "web_search"}
    assert enabled.tools[1] == {"type": "x_search"}
    assert enabled.tools[2]["name"] == "travel_destination_cost_search"
    assert enabled.tools[3]["name"] == "quant_get_balance"


def test_request_scoped_tool_registry_keeps_deferred_tool_handlers() -> None:
    from vestry.orchestrator.langgraph.nodes import _request_scoped_tool_registry
    from vestry.orchestrator.tools import ResponseToolRegistry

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
                semantics=ToolSemanticsSpec(should_defer=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(
            provider="gemini",
            model="gemini-test",
        ),
    )

    scoped = _request_scoped_tool_registry(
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
    from vestry.orchestrator.langgraph.nodes import _request_scoped_tool_registry
    from vestry.orchestrator.tools import ResponseToolRegistry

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
            route="langgraph",
            mode="automation",
            enabled_tool_names=frozenset({"web_search"}),
            automation_id="automation-1",
            automation_user_id="tenant-1",
        ),
    )

    # Detached permission continuations do not rebuild the original boolean
    # web-search flag, but they do restore the frozen enabled-tool snapshot.
    scoped = _request_scoped_tool_registry(
        registry,
        request_metadata={},
    )

    assert scoped.tools == [{"type": "web_search"}]


def test_create_all_tools_includes_tool_search_without_deferred_catalog_candidates() -> None:
    from vestry.orchestrator.tool_search import DEFERRED_TOOL_CANDIDATE_NAMES
    from vestry.orchestrator.tools import _ASK_USER_QUESTION_TOOL, create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=None,
    )

    function_tools = [tool for tool in registry.tools if tool.get("type") == "function"]
    function_names = {tool["name"] for tool in function_tools}

    assert DEFERRED_TOOL_CANDIDATE_NAMES == frozenset()
    assert "tool_search" in function_names
    assert "ask_user_question" in function_names
    assert "risk_optimize_allocation" in function_names
    assert "quant_eval_formula" in function_names

    always_available = registry.get_tool_def("risk_optimize_allocation")
    assert always_available is not None
    assert always_available.semantics.should_defer is False

    ask_tool = registry.get_tool_def("ask_user_question")
    assert ask_tool is not None
    assert ask_tool.semantics.should_defer is True
    assert ask_tool.semantics.always_load is True
    assert "ask each transaction separately" in _ASK_USER_QUESTION_TOOL["description"]


def test_ask_user_question_error_display_uses_short_summary() -> None:
    from vestry.orchestrator.tools import create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=None,
    )
    ask_tool = registry.get_tool_def("ask_user_question")
    assert ask_tool is not None

    display = build_tool_result_display(
        ask_tool,
        tool_name="ask_user_question",
        summary=(
            "ask_user_question failed: ValueError: Each question must ask exactly one decision; "
            "split compound clarifications into separate questions"
        ),
        output={
            "kind": "tool_error",
            "error_code": "tool_execution_failed",
            "summary": (
                "ask_user_question failed: ValueError: Each question must ask exactly one decision; "
                "split compound clarifications into separate questions"
            ),
        },
        status="error",
    )

    assert display["label"] == "Double checking question"


def test_default_tool_pool_request_builders_encode_route_and_mode() -> None:
    orchestrator_request = build_orchestrator_tool_pool_request(
        provider="xai",
        model="grok-test",
    )
    langgraph_request = build_langgraph_tool_pool_request(
        provider="gemini",
        model="gemini-test",
    )

    assert orchestrator_request == ToolPoolRequest(
        provider="xai",
        model="grok-test",
        route="orchestrator",
        mode="analysis",
    )
    assert langgraph_request == ToolPoolRequest(
        provider="gemini",
        model="gemini-test",
        route="langgraph",
        mode="chat",
    )
