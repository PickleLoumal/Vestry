from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs


def render_permissions_fragment(inputs: SystemPromptInputs) -> str | None:
    summary = inputs.permissions
    if summary is None or (
        not summary.ask_gated_tools and not summary.has_propose_tools
    ):
        return None
    lines = ["## Tool Permissions and Proposal Confirmation"]
    if summary.ask_gated_tools:
        tools = ", ".join(summary.ask_gated_tools)
        lines.append(
            f"These tools require user permission before their handlers run: {tools}."
        )
    if summary.has_propose_tools:
        lines.append(
            "A `propose_*` handler does not add a separate tool-permission step. It only "
            "prepares an editable proposal and leaves the ledger unchanged. The one user "
            "confirmation for that proposed financial action is its proposal card approval; "
            "do not ask for another confirmation in chat. Do not retry, bypass, or "
            "describe the change as completed while that card is pending."
        )
    return "\n".join(lines)
