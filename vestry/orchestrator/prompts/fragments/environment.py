from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs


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
        label = m.get("label")
        if not label:
            continue
        currency = m.get("currency")
        lines.append(
            f"- Referenced account: {label}" + (f" ({currency})" if currency else "")
        )
    if not lines:
        return None
    return "## Session Environment\n" + "\n".join(lines)
