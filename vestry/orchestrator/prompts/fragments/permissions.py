from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.prompts.registry import get_prompt


def render_permissions_fragment(inputs: SystemPromptInputs) -> str | None:
    summary = inputs.permissions
    if summary is None:
        return None
    lines = []
    if summary.unlimited:
        workflow = "strategist/unlimited-commands-v1"
    else:
        if summary.ask_gated_tools:
            tools = ", ".join(summary.ask_gated_tools)
            lines.append(f"These tools require permission before execution: {tools}.")
        if not summary.has_propose_tools:
            return "\n\n".join(lines) or None
        workflow = "strategist/ledger-workflows-v1"
    lines.extend((get_prompt("strategist/bookkeeping-v1"), get_prompt(workflow)))
    return "\n\n".join(lines)
