from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.prompts.registry import get_prompt


def render_permissions_fragment(inputs: SystemPromptInputs) -> str | None:
    summary = inputs.permissions
    if summary is None:
        return None
    lines = []
    if summary.ask_gated_tools:
        tools = ", ".join(summary.ask_gated_tools)
        lines.append(f"These tools require permission before execution: {tools}.")
    if summary.ledger_tools:
        tools = ", ".join(f"`{name}`" for name in summary.ledger_tools)
        lines.append(f"Ledger tools available now: {tools}.")
        if "vql_write" in summary.ledger_tools:
            lines.append(get_prompt("strategist/unlimited-commands-v1"))
        elif "vql_propose" in summary.ledger_tools:
            lines.append(get_prompt("strategist/ledger-workflows-v1"))
    return "\n\n".join(lines) or None
