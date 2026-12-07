from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vestry.orchestrator.tool_contract import (
    ToolActivityTitle,
    ToolDef,
    ToolDisplaySpec,
)
from vestry.runtime.skills.constants import SKILL_TOOL_NAME

_INTERNAL_TOOL_FAILURE_LABELS = {
    "tool_search": "Could not find an available tool",
    "tool_result_fetch": "Could not read an earlier result",
    "vql_describe": "Could not read the ledger fields",
    "citation_check": "Could not check the answer's sources",
}


def _internal_failure_label(tool_name: str, payload: Mapping[str, Any]) -> str | None:
    if tool_name == SKILL_TOOL_NAME:
        skill = payload.get("skill") or payload.get("skill_id")
        if skill in ("citation", "fact-citation"):
            return "Could not load the citation guidance"
    return _INTERNAL_TOOL_FAILURE_LABELS.get(tool_name)


def _normalized_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _resolve_formatter(formatter: Any, context: dict[str, Any]) -> str | None:
    if formatter is None or not callable(formatter):
        return None
    try:
        return _normalized_string(formatter(context))
    except Exception:
        return None


def _display_name(tool_def: ToolDef | None, tool_name: str) -> str:
    if tool_def is None:
        return tool_name
    return _normalized_string(tool_def.display.user_facing_name) or tool_name


def _display_tag(tool_def: ToolDef | None, context: dict[str, Any]) -> str | None:
    if tool_def is None:
        return None
    return _resolve_formatter(tool_def.display.tag_builder, context)


def is_user_hidden_tool_call(*, tool_name: str, arguments: Mapping[str, Any]) -> bool:
    """Routine lookups only become visible when the user needs their outcome."""
    return (
        tool_name == "update_running_summary"
        or _internal_failure_label(tool_name, arguments) is not None
    )


# Work-group headings describe the activity, independent of individual receipts.
# An explicit phase from update_running_summary takes precedence.
_GROUP_TITLES = {
    "web": ("Reviewing web sources", "Reviewed web sources"),
    "ledger": ("Reviewing the ledger", "Reviewed the ledger"),
    "market": ("Checking market data", "Checked market data"),
    "memory": ("Reading preferences", "Read preferences"),
    "automation": ("Reviewing automations", "Reviewed automations"),
}
_CAPABILITY_TITLES = {
    "read": ("Reviewing records", "Reviewed records"),
    "skill": ("Reading guidance", "Read guidance"),
    "search": ("Searching sources", "Searched sources"),
    "command": ("Running commands", "Ran commands"),
    "analysis": ("Analyzing data", "Analyzed data"),
    "action": ("Performing actions", "Performed actions"),
}


def work_group_title(group: str, capability: str) -> dict[str, str]:
    running, completed = _GROUP_TITLES.get(group) or _CAPABILITY_TITLES.get(
        capability, ("Working on your request", "Completed work")
    )
    return {"running": running, "completed": completed}


def build_tool_display(
    tool_def: ToolDef | None,
    *,
    tool_name: str,
    state: str,
    label: str | None = None,
    tag: str | None = None,
) -> dict[str, Any]:
    """Project a registered capability onto the common work and result surfaces."""
    display = (
        tool_def.display
        if tool_def is not None
        else ToolDisplaySpec(group="runtime", capability_kind="command")
    )
    if display.capability_kind is None:
        raise ValueError(f"tool {tool_name!r} is missing an explicit capability_kind")
    collapse_kind = display.collapse_kind
    if tool_name == SKILL_TOOL_NAME:
        collapse_kind = "skill"
    payload: dict[str, Any] = {
        "schema_version": 2,
        "user_facing_name": _display_name(tool_def, tool_name),
        "group": display.group,
        "group_title": work_group_title(display.group, display.capability_kind),
        "capability_kind": display.capability_kind,
        "interaction_kind": display.interaction_kind,
        "activity_surface": display.activity_surface,
        "result_surface": display.result_surface,
        "collapse_kind": collapse_kind,
        "result_kind": display.result_kind,
        "transparent_wrapper": display.transparent_wrapper,
        "render_grouped": display.render_grouped,
        "state": state,
    }
    if label is not None:
        payload["label"] = label
    if tag is not None:
        payload["tag"] = tag
    return payload


def _artifact_ref_payload(output: Any) -> dict[str, Any] | None:
    if not isinstance(output, Mapping) or output.get("kind") != "tool_result_reference":
        return None

    reference_id = _normalized_string(output.get("reference_id"))
    if reference_id is None:
        return None

    payload: dict[str, Any] = {"reference_id": reference_id}
    summary = _normalized_string(output.get("summary"))
    if summary is not None:
        payload["summary"] = summary
    reference_kind = _normalized_string(output.get("reference_kind"))
    if reference_kind in {"json_ref", "text_ref"}:
        payload["reference_kind"] = reference_kind
    fetch_tool_name = _normalized_string(output.get("fetch_tool"))
    if fetch_tool_name is not None:
        payload["fetch_tool_name"] = fetch_tool_name
    return payload


def _permission_prefix(tool_def: ToolDef | None, *, granted: bool | None = None) -> str:
    result_kind = tool_def.display.result_kind if tool_def is not None else "text"
    if result_kind != "approval":
        return "Permission"
    if granted is True:
        return "Approval"
    return "Approval"


def build_tool_call_display(
    tool_def: ToolDef | None,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    activity_title: ToolActivityTitle | None = None,
) -> dict[str, Any]:
    display_name = _display_name(tool_def, tool_name)
    if tool_name == SKILL_TOOL_NAME and isinstance(arguments.get("skill"), str):
        sid = arguments["skill"].strip()
        if sid:
            display_name = sid.replace("-", " ").strip()
    context = {
        "tool_name": tool_name,
        "user_facing_name": display_name,
        "arguments": arguments,
        "state": "running",
    }
    label = (
        (
            _resolve_formatter(tool_def.display.tool_use_summary, context)
            if tool_def is not None
            else None
        )
        or (
            _resolve_formatter(tool_def.display.activity_description, context)
            if tool_def is not None
            else None
        )
        or f"Calling {display_name}"
    )
    payload = build_tool_display(
        tool_def,
        tool_name=tool_name,
        state="running",
        label=label,
        tag=_display_tag(tool_def, context),
    )
    if is_user_hidden_tool_call(tool_name=tool_name, arguments=arguments):
        payload["hidden"] = True
    if activity_title is not None:
        payload.update(label=activity_title.running, label_source="model")
    if tool_name == SKILL_TOOL_NAME and isinstance(arguments.get("skill"), str):
        sid = arguments["skill"].strip()
        if sid:
            payload["user_facing_name"] = sid.replace("-", " ").strip()
    return payload


def _runtime_skill_friendly_title(output: Any) -> str | None:
    """User-facing title for a successful `Skill` tool row."""
    if not isinstance(output, Mapping) or output.get("error") is True:
        return None
    title = _normalized_string(output.get("display_name"))
    if title is not None:
        return title
    skill_id = output.get("skill_id")
    if isinstance(skill_id, str):
        sid = skill_id.strip()
        if sid:
            return sid.replace("-", " ").strip()
    return None


def build_tool_result_display(
    tool_def: ToolDef | None,
    *,
    tool_name: str,
    summary: str | None,
    output: Any,
    status: str,
    activity_title: ToolActivityTitle | None = None,
) -> dict[str, Any]:
    display_name = _display_name(tool_def, tool_name)
    context = {
        "tool_name": tool_name,
        "user_facing_name": display_name,
        "summary": summary,
        "output": output,
        "status": status,
    }
    formatter = None
    if tool_def is not None:
        formatter = (
            tool_def.display.error_summary
            if status == "error"
            else tool_def.display.result_summary
        )
    label = _resolve_formatter(formatter, context) or (_normalized_string(summary) if summary != "Tool completed" else None)

    skill_friendly: str | None = None
    if (
        tool_name == SKILL_TOOL_NAME
        and status == "success"
        and isinstance(output, Mapping)
    ):
        skill_friendly = _runtime_skill_friendly_title(output)

    if skill_friendly is not None:
        label = None
    elif label is None and status == "error":
        label = f"Failed {display_name}"

    payload = build_tool_display(
        tool_def,
        tool_name=tool_name,
        state=status,
        label=label,
        tag=_display_tag(tool_def, context),
    )
    result = output if isinstance(output, Mapping) else {}
    if tool_name == "update_running_summary":
        payload["hidden"] = True
    if (
        activity_title is not None
        and status == "success"
        and (tool_def is None or tool_def.display.group != "market" or result.get("availability") == "available")
        and (tool_name != "analysis_exec" or result.get("status") == "succeeded")
    ):
        payload.update(label=activity_title.completed, label_source="model")
    internal_failure = _internal_failure_label(tool_name, result)
    if internal_failure:
        if status == "error" and result.get("response_action") != "repair_call":
            payload["label"] = internal_failure
        else:
            payload["hidden"] = True
    if skill_friendly is not None:
        payload["user_facing_name"] = skill_friendly
    artifact_ref = _artifact_ref_payload(output)
    if artifact_ref is not None:
        payload["artifact_ref"] = artifact_ref
    return payload


def build_tool_permission_request_display(
    tool_def: ToolDef | None,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    reason: str | None,
) -> dict[str, Any]:
    display_name = _display_name(tool_def, tool_name)
    prefix = _permission_prefix(tool_def)
    context = {
        "tool_name": tool_name,
        "user_facing_name": display_name,
        "arguments": arguments,
        "reason": reason,
        "state": "pending",
    }
    label = (
        (
            _resolve_formatter(tool_def.display.tool_use_summary, context)
            if tool_def is not None
            else None
        )
        or (
            _resolve_formatter(tool_def.display.activity_description, context)
            if tool_def is not None
            else None
        )
        or f"{prefix} required for {display_name}"
    )
    payload = build_tool_display(
        tool_def,
        tool_name=tool_name,
        state="pending",
        label=label,
        tag=_display_tag(tool_def, context),
    )
    if payload["interaction_kind"] != "question":
        payload["interaction_kind"] = "permission"
    payload["result_surface"] = "interaction"
    return payload


def build_tool_permission_resolved_display(
    tool_def: ToolDef | None,
    *,
    tool_name: str,
    decision: str,
    reason: str | None,
) -> dict[str, Any]:
    display_name = _display_name(tool_def, tool_name)
    prefix = _permission_prefix(tool_def, granted=decision == "allow")
    context = {
        "tool_name": tool_name,
        "user_facing_name": display_name,
        "decision": decision,
        "reason": reason,
        "state": decision,
    }
    if decision == "deny":
        label = (
            _resolve_formatter(tool_def.display.rejection_summary, context)
            if tool_def is not None
            else None
        ) or f"{prefix} denied for {display_name}"
    elif decision == "allow":
        label = f"{prefix} granted for {display_name}"
    elif decision == "passthrough":
        label = f"Permission bypassed for {display_name}"
    else:
        label = f"{prefix} required for {display_name}"
    payload = build_tool_display(
        tool_def,
        tool_name=tool_name,
        state=decision,
        label=label,
        tag=_display_tag(tool_def, context),
    )
    if payload["interaction_kind"] != "question":
        payload["interaction_kind"] = "permission"
    payload["result_surface"] = "interaction"
    return payload
