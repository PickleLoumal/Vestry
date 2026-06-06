from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs


def render_active_goals_fragment(inputs: SystemPromptInputs) -> str | None:
    goals = inputs.active_goals
    if not goals:
        return None

    lines = [
        "## Active Goal Guardrails",
        (
            "Treat active goals as hard constraints for financial decisions. "
            "If a recommendation would violate a goal, flag the conflict, "
            "explain the tradeoff, and offer a safer alternative or one-time override."
        ),
    ]
    for goal in goals:
        lines.append(
            "- "
            f"{goal.title} | priority: {goal.priority} | scope: {goal.scope} | "
            f"primary: {goal.primary_metric} | status: {goal.current_status}"
        )
        for guardrail in goal.guardrails[:5]:
            lines.append(f"  - guardrail: {guardrail}")
    return "\n".join(lines)
