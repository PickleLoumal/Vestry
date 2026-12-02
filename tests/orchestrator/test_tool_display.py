from __future__ import annotations

from vestry.orchestrator.tool_contract import ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_display import (
    build_tool_call_display,
    build_tool_permission_request_display,
    build_tool_result_display,
)
from vestry.runtime.skills.constants import SKILL_TOOL_NAME


def _tool_def(*, display: ToolDisplaySpec) -> ToolDef:
    return ToolDef(
        name="example_tool",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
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
                capability_kind="read",
                result_kind="artifact_ref",
            )
        ),
        tool_name="tool_result_fetch",
        summary="Fetched persisted result.",
        output={
            "kind": "tool_result_reference",
            "reference_id": "tr_fetch_1",
            "summary": "Cached health metrics",
            "reference_kind": "binary_ref",
            "fetch_tool": "tool_result_fetch",
        },
        status="success",
    )

    assert display["artifact_ref"] == {
        "reference_id": "tr_fetch_1",
        "summary": "Cached health metrics",
        "fetch_tool_name": "tool_result_fetch",
    }


def test_unknown_tool_resolution_error_stays_renderable() -> None:
    call_display = build_tool_call_display(
        None,
        tool_name="retired_tool",
        arguments={},
    )
    result_display = build_tool_result_display(
        None,
        tool_name="retired_tool",
        summary="Unknown tool 'retired_tool'.",
        output={
            "error": True,
            "kind": "tool_invocation_resolution_error",
            "code": "unknown_tool",
        },
        status="error",
    )

    assert call_display == {
        "schema_version": 2,
        "user_facing_name": "retired_tool",
        "group": "runtime",
        "capability_kind": "command",
        "interaction_kind": "none",
        "activity_surface": "work",
        "result_surface": "work",
        "collapse_kind": "default",
        "result_kind": "text",
        "transparent_wrapper": False,
        "render_grouped": False,
        "state": "running",
        "label": "Calling retired_tool",
    }
    assert result_display["state"] == "error"
    assert result_display["label"] == "Unknown tool 'retired_tool'."
    assert result_display["capability_kind"] == "command"


def test_build_tool_call_display_skill_uses_skill_id_in_row_title() -> None:
    display = build_tool_call_display(
        _tool_def(
            display=ToolDisplaySpec(
                user_facing_name="Skill",
                group="skills",
                capability_kind="skill",
                result_kind="document",
            )
        ),
        tool_name=SKILL_TOOL_NAME,
        arguments={"skill": "budget-reallocation"},
    )
    assert display["user_facing_name"] == "budget reallocation"
    assert display["label"] == "Calling budget reallocation"
    assert display["collapse_kind"] == "skill"
    assert display["capability_kind"] == "skill"
    assert display["interaction_kind"] == "none"
    assert "hidden" not in display


def test_tool_display_exposes_typed_activity_and_interaction_ownership() -> None:
    display = build_tool_call_display(
        _tool_def(
            display=ToolDisplaySpec(
                user_facing_name="Propose transaction",
                group="proposal",
                capability_kind="action",
                interaction_kind="proposal",
                result_surface="answer_body",
                result_kind="approval",
            )
        ),
        tool_name="propose_transaction",
        arguments={"amount": 88.2},
    )

    assert display["schema_version"] == 2
    assert display["capability_kind"] == "action"
    assert display["interaction_kind"] == "proposal"
    assert display["activity_surface"] == "work"
    assert display["result_surface"] == "answer_body"


def test_skill_success_display_uses_manifest_title_and_omits_label() -> None:
    display = build_tool_result_display(
        _tool_def(
            display=ToolDisplaySpec(
                user_facing_name="Skill",
                group="skills",
                capability_kind="skill",
                result_kind="document",
            )
        ),
        tool_name=SKILL_TOOL_NAME,
        summary="Learning budget reallocation skill",
        output={
            "skill_id": "budget-reallocation",
            "display_name": "Budget reallocation",
            "protocol_markdown": "# x",
        },
        status="success",
    )
    assert display["user_facing_name"] == "Budget reallocation"
    assert display["collapse_kind"] == "skill"
    assert "label" not in display
    assert "hidden" not in display


def test_build_tool_result_display_visible_skill_is_not_hidden() -> None:
    display = build_tool_result_display(
        _tool_def(
            display=ToolDisplaySpec(
                user_facing_name="Skill",
                group="skills",
                capability_kind="skill",
                result_kind="document",
            )
        ),
        tool_name=SKILL_TOOL_NAME,
        summary="Learning budget reallocation skill",
        output={
            "skill_id": "budget-reallocation",
            "display_name": "Budget reallocation",
            "protocol_markdown": "# x",
        },
        status="success",
    )
    assert display["user_facing_name"] == "Budget reallocation"
    assert "hidden" not in display


def test_build_tool_permission_request_display_does_not_use_rejection_copy() -> None:
    display = build_tool_permission_request_display(
        _tool_def(
            display=ToolDisplaySpec(
                user_facing_name="Propose Transaction",
                group="proposal",
                capability_kind="action",
                interaction_kind="proposal",
                result_surface="interaction",
                result_kind="approval",
                rejection_summary=lambda _context: "Denied copy should not leak",
            )
        ),
        tool_name="propose_transaction",
        arguments={"amount": 88.2},
        reason="Approval required.",
    )

    assert display["label"] == "Approval required for Propose Transaction"


def test_tool_search_is_hidden_at_start_result_and_scheduler_membership() -> None:
    from vestry.orchestrator.tool_display import is_user_hidden_tool_call

    assert is_user_hidden_tool_call(tool_name="tool_search", arguments={})
    assert build_tool_call_display(None, tool_name="tool_search", arguments={})[
        "hidden"
    ]
    assert build_tool_result_display(
        None,
        tool_name="tool_search",
        summary="Found tools",
        output={},
        status="success",
    )["hidden"]
