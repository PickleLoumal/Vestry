from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.runtime.plugin_mentions import render_plugin_mention_context


def render_session_environment_fragment(inputs: SystemPromptInputs) -> str | None:
    env = inputs.environment
    if env is None:
        return None
    lines: list[str] = []
    if env.current_route:
        lines.append(f"- Current view: {env.current_route}")
    if env.active_ledger_id:
        lines.append(f"- Active ledger: {env.active_ledger_id}")
    if env.actor_role:
        lines.append(f"- Actor role: {env.actor_role}")
    for m in env.mentions:
        if m.get("mention_type") == "plugin":
            continue
        label = m.get("label")
        if not label:
            continue
        currency = m.get("currency")
        qualifiers = [
            value
            for value in (
                currency,
                m.get("account_type"),
                (
                    "Goal-owned funding account"
                    if m.get("system_purpose") == "goal_funding"
                    else None
                ),
            )
            if value
        ]
        lines.append(
            f"- Referenced account: {label}"
            + (f"; account ID: {m['id']}" if m.get("id") else "")
            + (f" ({', '.join(qualifiers)})" if qualifiers else "")
            + (
                f"; managing Goal ID: {m.get('managed_by_goal_id')}"
                if m.get("managed_by_goal_id")
                else ""
            )
        )
    plugin_context = render_plugin_mention_context(
        m["id"]
        for m in env.mentions
        if m.get("mention_type") == "plugin" and m.get("id")
    )
    if plugin_context:
        lines.append(plugin_context)
    if not lines:
        return None
    return "## Session Environment\n" + "\n".join(lines)
