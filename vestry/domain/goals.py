"""Canonical Goal factor catalog and health semantics."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

GoalHealth = Literal["healthy", "at_risk", "critical", "unknown"]
GOAL_FACTOR_CATALOG_VERSION = "factor-catalog@4"
GOAL_ASSESSMENT_EVALUATOR_VERSION = "goal-assessment@4"
GOAL_HEALTH_SERIES_MAX_MONTHS = 60
GOAL_HEALTH_SERIES_MAX_GOALS = 50


class GoalIdempotencyConflictError(ValueError):
    """An idempotency key was reused for a different Goal command payload."""


class GoalCommandStateConflictError(ValueError):
    """A Goal command was approved against stale operational state."""


def allowed_goal_lifecycle_targets(
    current_state: str,
    *,
    has_funding: bool,
) -> tuple[str, ...]:
    """Return ordinary lifecycle commands valid from the current state.

    Archiving a funded Goal is deliberately absent because it belongs to the
    dedicated funded-archive command that settles the binding atomically.
    """

    targets = {
        "draft": ("active", "archived"),
        "active": ("paused", "archived"),
        "paused": ("active", "archived"),
        "archived": ("active",),
    }.get(current_state)
    if targets is None:
        raise ValueError(f"Unknown Goal lifecycle state: {current_state}")
    if has_funding:
        return tuple(target for target in targets if target != "archived")
    return targets


@dataclass(frozen=True, slots=True)
class GoalFactorDefinition:
    key: str
    label: str
    unit_kind: Literal["reporting_currency", "percent", "months"]
    measure: str
    aggregation: str
    direction: Literal["at_least", "at_most"]
    supported_scopes: tuple[str, ...]
    supported_windows: tuple[str, ...]
    historical_resolver: str
    partial_period_policy: str
    evaluator_version: str
    description: str


GOAL_FACTOR_CATALOG: dict[str, GoalFactorDefinition] = {
    "net_worth": GoalFactorDefinition(
        key="net_worth",
        label="Net worth",
        unit_kind="reporting_currency",
        measure="net_worth_amount",
        aggregation="closing_position",
        direction="at_least",
        supported_scopes=("ledger",),
        supported_windows=("current_position",),
        historical_resolver="ledger_position",
        partial_period_policy="as_of_position",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description="Actual ledger net worth at the end of the observation period.",
    ),
    "liquid_assets": GoalFactorDefinition(
        key="liquid_assets",
        label="Liquid assets",
        unit_kind="reporting_currency",
        measure="liquid_assets_amount",
        aggregation="closing_position",
        direction="at_least",
        supported_scopes=("ledger",),
        supported_windows=("current_position",),
        historical_resolver="ledger_position",
        partial_period_policy="as_of_position",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description="Liquid asset balance at the end of the observation period.",
    ),
    "monthly_income": GoalFactorDefinition(
        key="monthly_income",
        label="Monthly income",
        unit_kind="reporting_currency",
        measure="cash_flow_amount",
        aggregation="average_monthly_income",
        direction="at_least",
        supported_scopes=("ledger",),
        supported_windows=("calendar_month", "trailing_months"),
        historical_resolver="ledger_cashflow",
        partial_period_policy="current_month_actual",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description="Average monthly ledger income over the configured window.",
    ),
    "monthly_expense": GoalFactorDefinition(
        key="monthly_expense",
        label="Monthly expense",
        unit_kind="reporting_currency",
        measure="cash_flow_amount",
        aggregation="average_monthly_expense",
        direction="at_most",
        supported_scopes=("ledger",),
        supported_windows=("calendar_month", "trailing_months"),
        historical_resolver="ledger_cashflow",
        partial_period_policy="current_month_actual",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description="Average monthly ledger expense over the configured window.",
    ),
    "monthly_net_cash_flow": GoalFactorDefinition(
        key="monthly_net_cash_flow",
        label="Monthly net cash flow",
        unit_kind="reporting_currency",
        measure="cash_flow_amount",
        aggregation="average_monthly_net_cash_flow",
        direction="at_least",
        supported_scopes=("ledger",),
        supported_windows=("calendar_month", "trailing_months"),
        historical_resolver="ledger_cashflow",
        partial_period_policy="current_month_actual",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description="Average monthly income minus expense over the configured window.",
    ),
    "savings_rate_percent": GoalFactorDefinition(
        key="savings_rate_percent",
        label="Savings rate",
        unit_kind="percent",
        measure="savings_rate_percent",
        aggregation="ratio_of_average_monthly_flows",
        direction="at_least",
        supported_scopes=("ledger",),
        supported_windows=("calendar_month", "trailing_months"),
        historical_resolver="ledger_cashflow",
        partial_period_policy="current_month_actual",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description="Net cash flow divided by income, expressed as a percentage.",
    ),
    "liquidity_coverage_months": GoalFactorDefinition(
        key="liquidity_coverage_months",
        label="Liquidity coverage",
        unit_kind="months",
        measure="coverage_duration_months",
        aggregation="closing_liquid_assets_over_average_monthly_expense",
        direction="at_least",
        supported_scopes=("ledger",),
        supported_windows=("trailing_months",),
        historical_resolver="ledger_position_and_cashflow",
        partial_period_policy="current_month_actual",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description="Liquid assets divided by average monthly expense.",
    ),
    "survival_runway_months": GoalFactorDefinition(
        key="survival_runway_months",
        label="Survival runway",
        unit_kind="months",
        measure="runway_duration_months",
        aggregation="closing_liquid_assets_over_average_monthly_net_burn",
        direction="at_least",
        supported_scopes=("ledger",),
        supported_windows=("trailing_months",),
        historical_resolver="ledger_position_and_cashflow",
        partial_period_policy="current_month_actual",
        evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        description=(
            "Liquid assets divided by average monthly expense minus average "
            "monthly income, assuming both observed flow averages continue. "
            "This is not a zero-income scenario (liquidity coverage divides by "
            "expense alone). A finite runway implies continuing depletion; "
            "non-depleting cash flow is represented as a typed state."
        ),
    ),
}


def goal_factor_catalog_payload() -> dict[str, Any]:
    """Project the complete public catalog from its single domain owner."""

    return {
        "catalog_version": GOAL_FACTOR_CATALOG_VERSION,
        "factors": [
            {
                "key": definition.key,
                "label": definition.label,
                "unit_kind": definition.unit_kind,
                "measure": definition.measure,
                "aggregation": definition.aggregation,
                "direction": definition.direction,
                "supported_scopes": list(definition.supported_scopes),
                "supported_windows": list(definition.supported_windows),
                "historical_resolver": definition.historical_resolver,
                "partial_period_policy": definition.partial_period_policy,
                "evaluator_version": definition.evaluator_version,
                "description": definition.description,
            }
            for definition in GOAL_FACTOR_CATALOG.values()
        ],
    }


def factor_rule_identity(rule: dict[str, Any]) -> str:
    """Return the canonical within-revision identity for one factor rule."""

    scope = rule.get("scope") or {"type": "ledger"}
    window = canonical_goal_factor_window(rule.get("window"))
    months = window.get("months")
    return ":".join(
        (
            str(rule.get("metric_key") or ""),
            str(scope.get("type") or ""),
            str(window.get("kind") or ""),
            str(months) if months is not None else "-",
        )
    )


def canonical_goal_factor_window(value: Any) -> dict[str, Any]:
    """Normalize an API factor window to the closed persistence contract."""

    if not isinstance(value, dict):
        raise ValueError("Goal factor window must be an object")
    window = dict(value)
    kind = str(window.get("kind") or "")
    unexpected = set(window) - {"kind", "months"}
    if unexpected:
        raise ValueError(
            "Goal factor window contains unsupported fields: "
            + ", ".join(sorted(unexpected))
        )
    if kind == "trailing_months":
        months = window.get("months")
        if (
            not isinstance(months, int)
            or isinstance(months, bool)
            or not 1 <= months <= 24
        ):
            raise ValueError("trailing_months requires months between 1 and 24")
        return {"kind": kind, "months": months}
    if kind in {"current_position", "calendar_month"}:
        if window.get("months") is not None:
            raise ValueError("months is valid only for trailing_months")
        return {"kind": kind}
    raise ValueError(f"Unsupported Goal factor window {kind or '<empty>'}")


def validate_factor_rule(rule: dict[str, Any]) -> GoalFactorDefinition:
    metric_key = str(rule.get("metric_key") or "")
    definition = GOAL_FACTOR_CATALOG.get(metric_key)
    if definition is None:
        raise ValueError(f"Unknown Goal factor: {metric_key or '<empty>'}")
    scope = rule.get("scope") or {"type": "ledger"}
    scope_type = str(scope.get("type") or "")
    if scope_type not in definition.supported_scopes or set(scope) != {"type"}:
        raise ValueError(
            f"{metric_key} supports scopes: {', '.join(definition.supported_scopes)}"
        )
    window = canonical_goal_factor_window(rule.get("window"))
    window_kind = str(window.get("kind") or "")
    if window_kind not in definition.supported_windows:
        raise ValueError(
            f"{metric_key} does not support window {window_kind or '<empty>'}"
        )
    direction = str(rule.get("direction") or definition.direction)
    if direction != definition.direction:
        raise ValueError(f"{metric_key} direction must be {definition.direction}")
    healthy = Decimal(str(rule["healthy_boundary"]))
    critical = Decimal(str(rule["critical_boundary"]))
    if direction == "at_least" and critical >= healthy:
        raise ValueError(
            "at_least factors require critical_boundary < healthy_boundary"
        )
    if direction == "at_most" and critical <= healthy:
        raise ValueError("at_most factors require critical_boundary > healthy_boundary")
    return definition


def assess_factor(
    *,
    value: Decimal | None,
    direction: str,
    healthy_boundary: Decimal,
    critical_boundary: Decimal,
    special_state: str | None = None,
) -> tuple[GoalHealth, Decimal | None]:
    if special_state == "not_depleting":
        if direction != "at_least":
            raise ValueError("not_depleting is valid only for at_least factors")
        return "healthy", None
    if value is None:
        return "unknown", None
    if direction == "at_least":
        if value >= healthy_boundary:
            return "healthy", value - healthy_boundary
        if value <= critical_boundary:
            return "critical", value - healthy_boundary
        return "at_risk", value - healthy_boundary
    if value <= healthy_boundary:
        return "healthy", healthy_boundary - value
    if value >= critical_boundary:
        return "critical", healthy_boundary - value
    return "at_risk", healthy_boundary - value


def aggregate_goal_health(
    assessments: list[tuple[str, str]],
) -> tuple[GoalHealth, Literal["complete", "partial", "none"], int | None]:
    required = [item for item in assessments if item[1] == "required"]
    observed = [item for item in required if item[0] != "unknown"]
    completeness: Literal["complete", "partial", "none"]
    if not observed:
        completeness = "none"
    elif len(observed) < len(required):
        completeness = "partial"
    else:
        completeness = "complete"
    if completeness != "complete":
        return (
            "unknown",
            completeness,
            next(
                (
                    index
                    for index, item in enumerate(assessments)
                    if item[0] == "unknown" and item[1] == "required"
                ),
                None,
            ),
        )
    rank = {"healthy": 0, "at_risk": 1, "critical": 2, "unknown": 3}
    weakest = max(
        (index for index, item in enumerate(assessments) if item[1] == "required"),
        key=lambda index: rank[assessments[index][0]],
    )
    return assessments[weakest][0], completeness, weakest
