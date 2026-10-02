from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs


def render_active_goals_fragment(inputs: SystemPromptInputs) -> str | None:
    portfolio = inputs.goal_portfolio
    goals = portfolio["goals"] if portfolio else ()
    if not goals:
        return None

    lines = [
        "## Monitoring Goals",
        (
            "Apply Goal priority to relevant trade-offs in the current request. "
            "For active Goals competing for the same resources, urgent Goals need "
            "immediate attention; high-priority Goals strongly constrain "
            "recommendations; medium-priority Goals require a stated tradeoff; "
            "low-priority Goals are preferences; Goals with no priority do not "
            "affect ordering. Explain a conflict instead of replacing the user's "
            "objective. Paused Goals provide context, not an active funding "
            "requirement; verified obligations remain relevant independently "
            "of Goal lifecycle. Priority never "
            "overrides observed health or data availability. Unknown, partial, or "
            "unavailable observations are uncertainty, "
            "not evidence that a Goal is healthy. The lifecycle field is "
            "authoritative: this context includes both active and paused Goals."
        ),
    ]
    for goal in goals:
        definition = goal["definition"]
        assessment = goal.get("assessment") or {}
        factors = [
            factor for factor in definition["factors"] if factor.get("enabled", True)
        ]
        weakest_factor = next(
            (
                factor["metric_key"]
                for factor in factors
                if factor["id"] == assessment.get("weakest_factor_rule_id")
            ),
            None,
        )
        base = (
            f"- {definition['title']} | priority: {definition['priority']} "
            f"| lifecycle: "
            f"{goal['lifecycle_state']} | scope: ledger | as_of: "
            f"{assessment.get('data_as_of') or portfolio['as_of']}"
        )
        if factors:
            lines.append(
                f"{base} | health: {assessment.get('health') or 'unknown'} "
                f"| availability: {assessment.get('availability') or 'unavailable'}"
            )
            keys = (factor["metric_key"] for factor in factors[:8])
            lines.append(f"  - enabled factors: {', '.join(keys)}")
            if weakest_factor:
                lines.append(f"  - weakest factor: {weakest_factor}")
        else:
            lines.append(f"{base} | factor monitoring: none (funding-only)")
        funding = goal.get("funding") or {}
        if funding.get("status"):
            lines.append(f"  - funding status: {funding['status']}")
    return "\n".join(lines)
