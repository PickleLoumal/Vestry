from __future__ import annotations

from vestry.orchestrator.tool_contract import NativeToolAdapter, ToolDef


async def _sample_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def test_tool_def_renders_function_tool_from_contract() -> None:
    tool = ToolDef(
        name="quant_get_balance",
        input_schema={
            "type": "object",
            "properties": {
                "include_breakdown": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        handler=_sample_handler,
        description_builder="Get the current balance snapshot.",
    )

    assert tool.render_tool() == {
        "type": "function",
        "name": "quant_get_balance",
        "description": "Get the current balance snapshot.",
        "parameters": {
            "type": "object",
            "properties": {
                "include_breakdown": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "strict": False,
    }
    assert tool.custom_handler is _sample_handler
    assert tool.is_native is False


def test_native_tool_adapter_renders_provider_payload() -> None:
    tool = ToolDef(
        name="web_search",
        input_schema={},
        handler=NativeToolAdapter(name="web_search"),
        description_builder="Search the web.",
    )

    assert tool.render_tool() == {"type": "web_search"}
    assert tool.custom_handler is None
    assert tool.is_native is True


def test_tool_def_matches_aliases() -> None:
    tool = ToolDef(
        name="market_snapshot",
        input_schema={"type": "object", "properties": {}},
        handler=_sample_handler,
        description_builder="Get live market data.",
    )
    tool = tool.with_aliases("scout_market_snapshot", "market_snapshot_v1")

    assert tool.matches_name("market_snapshot") is True
    assert tool.matches_name("scout_market_snapshot") is True
    assert tool.matches_name("market_snapshot_v1") is True
    assert tool.matches_name("other_tool") is False


def test_tool_def_preserves_explicit_empty_input_schema() -> None:
    tool = ToolDef(
        name="tool_search",
        input_schema={},
        handler=_sample_handler,
        description_builder="Search available tools.",
    )

    assert tool.render_tool()["parameters"] == {}
