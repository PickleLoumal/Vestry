from __future__ import annotations

from dataclasses import replace

import pytest

from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    NativeToolAdapter,
    PreparedToolArguments,
    ToolCatalogSpec,
    ToolDef,
    ToolRuntimeSpec,
)


async def _sample_handler(arguments: dict[str, object]) -> dict[str, object]:
    return {"arguments": arguments}


def test_input_owner_is_required_and_part_of_resume_contract():
    with pytest.raises(ValueError, match="argument preparer"):
        ToolRuntimeSpec(input_validation="preparation")

    def prepare(arguments, _context):
        return PreparedToolArguments.passthrough(arguments)

    tool = ToolDef(
        name="typed_tool",
        input_schema={"type": "object", "properties": {}},
        handler=_sample_handler,
        runtime=ToolRuntimeSpec(prepare_arguments=prepare),
    )
    prepared = replace(
        tool, runtime=replace(tool.runtime, input_validation="preparation")
    )
    assert tool.contract_digest != prepared.contract_digest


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
        name="canonical_read",
        input_schema={"type": "object", "properties": {}},
        handler=_sample_handler,
        description_builder="Get live market data.",
    )
    tool = tool.with_aliases("read_alias", "read_alias_v1")

    assert tool.matches_name("canonical_read") is True
    assert tool.matches_name("read_alias") is True
    assert tool.matches_name("read_alias_v1") is True
    assert tool.matches_name("other_tool") is False


def test_tool_def_preserves_explicit_empty_input_schema() -> None:
    tool = ToolDef(
        name="tool_search",
        input_schema={},
        handler=_sample_handler,
        description_builder="Search available tools.",
    )

    assert tool.render_tool()["parameters"] == {}


def test_business_permission_and_execution_mode_are_independent() -> None:
    workspace = ToolDef(
        name="analysis_exec",
        input_schema={"type": "object", "properties": {}},
        handler=_sample_handler,
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.WORKSPACE_WRITE),
    )
    external = ToolDef(
        name="ledger_write",
        input_schema={"type": "object", "properties": {}},
        handler=_sample_handler,
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        catalog=ToolCatalogSpec(permission_class="write"),
    )

    assert workspace.is_read_only is True
    assert workspace.execution_mode is ExecutionMode.WORKSPACE_WRITE
    assert external.is_read_only is False
    assert external.execution_mode is ExecutionMode.EXTERNAL_WRITE


def test_logical_identity_builder_changes_contract_digest() -> None:
    def by_cell(arguments: dict[str, object]) -> dict[str, object]:
        return {"cell_id": arguments["cell_id"]}

    def by_revision(arguments: dict[str, object]) -> dict[str, object]:
        return {"revision": arguments["revision"]}

    first = ToolDef(
        name="analysis_exec",
        input_schema={"type": "object", "properties": {}},
        handler=_sample_handler,
        runtime=ToolRuntimeSpec(logical_identity_builder=by_cell),
    )
    second = ToolDef(
        name="analysis_exec",
        input_schema={"type": "object", "properties": {}},
        handler=_sample_handler,
        runtime=ToolRuntimeSpec(logical_identity_builder=by_revision),
    )

    assert first.contract_digest != second.contract_digest
