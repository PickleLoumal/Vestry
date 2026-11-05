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
            "approved means executed; pending awaits approval. Continue from that "
            "returned state. The user changes approval mode "
            "with the chat input control."
        )
        lines.append(
            "For related changes reviewed together, use the tool's "
            "batch input "
            "(such as items) and return one proposal group. A single item is valid; "
            "use separate calls when separate explanations or "
            "approval boundaries help. "
            "For category or account-reconciliation groups, consecutive "
            "proposal blocks render together. "
            "Put explanatory paragraphs between blocks to keep those cards separate "
            "at their "
            "authored positions. Include each proposal once and retain its "
            "approval identity."
        )
        lines.append(get_prompt("strategist/ledger-workflows-v1"))
    return "\n\n".join(lines)
