from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs


def render_active_goals_fragment(inputs: SystemPromptInputs) -> str | None:
    goals = inputs.active_goals
    if not goals:
        return None

    lines = [
        "## Monitoring Goals",
        (
            "Use Goal importance and factor health explicitly. Essential Goals "
            "constrain recommendations; standard Goals require a stated tradeoff; "
            "aspirational Goals are preferences. Unknown, partial, or unavailable "
            "observations are uncertainty, "
            "not evidence that a Goal is healthy. The lifecycle field is "
            "authoritative: this context includes both active and paused Goals."
        ),
    ]
    for goal in goals:
        base = (
            f"- {goal.title} | importance: {goal.importance} | lifecycle: "
            f"{goal.lifecycle_state} | scope: {goal.scope} | as_of: {goal.as_of}"
        )
        if goal.factor_monitoring:
            lines.append(
                f"{base} | health: {goal.health_status} | availability: "
                f"{goal.availability}"
            )
            lines.append(
                f"  - enabled factors: {', '.join(goal.enabled_factor_keys[:8])}"
            )
            if goal.weakest_factor_key:
                lines.append(f"  - weakest factor: {goal.weakest_factor_key}")
        else:
            lines.append(f"{base} | factor monitoring: none (funding-only)")
        if goal.funding_status:
            lines.append(f"  - funding status: {goal.funding_status}")
    return "\n".join(lines)
