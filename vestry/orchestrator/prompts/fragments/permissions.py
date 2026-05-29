from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs


def render_permissions_fragment(inputs: SystemPromptInputs) -> str | None:
    summary = inputs.permissions
    if summary is None or not summary.ask_gated_tools:
        return None
    tools = ", ".join(summary.ask_gated_tools)
    lines = [
        "## Tool Permissions",
        f"These tools require user approval before running: {tools}.",
    ]
    if summary.has_propose_tools:
        lines.append(
            "`propose_*` tools surface an ApprovalCard the user must accept; "
            "pausing to wait for approval is normal — do not retry or work around it."
        )
    return "\n".join(lines)
