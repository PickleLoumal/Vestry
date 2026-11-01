from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.prompts.registry import get_prompt


def render_permissions_fragment(inputs: SystemPromptInputs) -> str | None:
    summary = inputs.permissions
    if summary is not None and summary.unlimited:
        return get_prompt("strategist/unlimited-commands-v1")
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
            "The `vql_propose` transport uses the user's saved approval mode. "
            "In manual mode "
            "it prepares an editable card; Approve for me approves and executes new "
            "proposals through the same service. Read proposal_state in the result: "
            "approved means executed, pending means not executed. Do not request an "
            "extra confirmation, re-propose completed actions, or describe a pending "
            "action as completed. Only the user can change approval mode "
            "with the chat input control."
        )
        lines.append(
            "For related changes reviewed together, use the tool's "
            "existing batch input "
            "(such as items) and return one proposal group. A single item is valid; "
            "use separate calls when separate explanations or "
            "approval boundaries help. "
            "For existing category or account-reconciliation groups, consecutive "
            "proposal blocks render together. "
            "Put explanatory paragraphs between blocks to keep those cards separate "
            "at their "
            "authored positions. Never regroup across that prose or repeat cards. "
            "Presentation grouping does not merge existing approval identities."
        )
    return "\n".join(lines) + "\n\n" + get_prompt("strategist/ledger-workflows-v1")
