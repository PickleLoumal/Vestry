from __future__ import annotations

import pytest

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
        "group_title": {"running": "Running commands", "completed": "Ran commands"},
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


@pytest.mark.parametrize(
    ("name", "arguments", "output"),
    [
        ("tool_search", {}, {}),
        ("tool_result_fetch", {}, {}),
        ("vql_describe", {}, {}),
        ("citation_check", {}, {}),
        ("Skill", {"skill": "citation"}, {"skill_id": "citation"}),
    ],
)
def test_routine_lookups_are_hidden_at_start_and_success(
    name: str, arguments: dict, output: dict
) -> None:
    from vestry.orchestrator.tool_display import is_user_hidden_tool_call

    assert is_user_hidden_tool_call(tool_name=name, arguments=arguments)
    assert build_tool_call_display(None, tool_name=name, arguments=arguments)["hidden"]
    assert build_tool_result_display(
        None,
        tool_name=name,
        summary=f"Completed {name}",
        output=output,
        status="success",
    )["hidden"]


def test_lookup_failures_and_permissions_remain_visible() -> None:
    def failure(response_action: str):
        return build_tool_result_display(
            None,
            tool_name="tool_result_fetch",
            summary="The saved result expired.",
            output={"error": True, "response_action": response_action},
            status="error",
        )

    assert failure("repair_call")["hidden"]
    error = failure("continue_without_result")
    assert "hidden" not in error
    assert error["label"] == "Could not read an earlier result"
    permission = build_tool_permission_request_display(
        None, tool_name="tool_result_fetch", arguments={}, reason="Review access."
    )
    assert permission["interaction_kind"] == "permission"
    assert "hidden" not in permission
