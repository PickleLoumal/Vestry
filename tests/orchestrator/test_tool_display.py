from __future__ import annotations

from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_display import (
    build_tool_permission_request_display,
    build_tool_result_display,
)


def _tool_def(*, display: ToolDisplaySpec) -> ToolDef:
    return ToolDef(
        name="example_tool",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=None,
        description_builder="Example tool.",
        display=display,
    )


def test_build_tool_result_display_omits_invalid_artifact_reference_kind() -> None:
    display = build_tool_result_display(
        _tool_def(
            display=ToolDisplaySpec(
                user_facing_name="Tool Result Fetch",
                group="runtime",
                result_kind="artifact_ref",
            )
        ),
        tool_name="tool_result_fetch",
        summary="Fetched persisted result.",
        output={
            "kind": "tool_result_reference",
            "reference_id": "tr_fetch_1",
            "summary": "Cached deep scan",
            "reference_kind": "binary_ref",
            "fetch_tool": "tool_result_fetch",
        },
        status="success",
    )

    assert display["artifact_ref"] == {
        "reference_id": "tr_fetch_1",
        "summary": "Cached deep scan",
        "fetch_tool_name": "tool_result_fetch",
    }


def test_build_tool_permission_request_display_does_not_use_rejection_copy() -> None:
    display = build_tool_permission_request_display(
        _tool_def(
            display=ToolDisplaySpec(
                user_facing_name="Propose Transaction",
                group="proposal",
                result_kind="approval",
                rejection_summary=lambda _context: "Denied copy should not leak",
            )
        ),
        tool_name="propose_transaction",
        arguments={"amount": 88.2},
        reason="Approval required.",
    )

    assert display["label"] == "Approval required for Propose Transaction"
