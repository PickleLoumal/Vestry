"""Evaluate quantified goals against Quant/deepscan output."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

_METRIC_ALIASES: dict[str, tuple[str, ...]] = {
    "liquid_assets": ("metrics", "net_worth", "financial_structure", "liquid_assets"),
    "liquidity_coverage_months": (
        "metrics",
        "net_worth",
        "financial_structure",
        "liquidity_coverage",
        "months",
    ),
    "monthly_expense": ("metrics", "avg_monthly_expense"),
    "monthly_income": ("metrics", "avg_monthly_income"),
    "monthly_net_flow": ("metrics", "avg_monthly_net_flow"),
    "net_worth": ("metrics", "net_worth", "net_worth"),
    "total_assets": ("metrics", "net_worth", "total_assets"),
    "total_liabilities": ("metrics", "net_worth", "total_liabilities"),
}


@dataclass(frozen=True)
class GoalEvaluationResult:
    """Serializable snapshot payload for one goal evaluation."""

    primary_metric_value: dict[str, Any]
    guardrail_values: list[dict[str, Any]]
    health_score: float | None
    status: str
    blockers: list[dict[str, Any]]
    quant_meta: dict[str, Any]


class GoalEvaluator:
    """Compare goal metric targets with canonical Quant/deepscan metrics."""

    def evaluate(
        self,
        goal: Mapping[str, Any],
        quant_report: Any,
    ) -> GoalEvaluationResult:
        report = _to_plain_data(quant_report)
        primary_metric = goal.get("primary_metric")
        if not isinstance(primary_metric, Mapping):
            return GoalEvaluationResult(
                primary_metric_value={},
                guardrail_values=[],
                health_score=None,
                status="unknown",
                blockers=[{"reason": "primary_metric_missing"}],
                quant_meta=_quant_meta(report),
            )

        primary_value = self._evaluate_metric(primary_metric, report)
        blockers: list[dict[str, Any]] = []
        if primary_value["current_value"] is None and primary_value["current_state"] is None:
            blockers.append(
                {
                    "metric_id": primary_value["metric_id"],
                    "reason": "metric_missing",
                }
            )
        elif primary_value["passed"] is None:
            blockers.append(
                {
                    "metric_id": primary_value["metric_id"],
                    "reason": "metric_indeterminate",
                    "current_state": primary_value["current_state"],
                }
            )
        elif primary_value["passed"] is False:
            blockers.append(_threshold_blocker(primary_value))

        guardrail_values: list[dict[str, Any]] = []
        for guardrail in goal.get("guardrails") or []:
            if (
                not isinstance(guardrail, Mapping)
                or guardrail.get("enabled", True) is False
            ):
                continue
            value = self._evaluate_metric(guardrail, report)
            guardrail_values.append(value)
            if value["current_value"] is None and value["current_state"] is None:
                blockers.append(
                    {
                        "metric_id": value["metric_id"],
                        "reason": "metric_missing",
                    }
                )
            elif value["passed"] is None:
                blockers.append(
                    {
                        "metric_id": value["metric_id"],
                        "reason": "metric_indeterminate",
                        "current_state": value["current_state"],
                    }
                )
            elif value["passed"] is False:
                blockers.append(_threshold_blocker(value))

        health_score = _health_score(primary_value)
        status = _status(primary_value, health_score, guardrail_values)
        return GoalEvaluationResult(
            primary_metric_value=primary_value,
            guardrail_values=guardrail_values,
            health_score=health_score,
            status=status,
            blockers=blockers,
            quant_meta=_quant_meta(report),
        )

    @staticmethod
    def _evaluate_metric(
        metric: Mapping[str, Any],
        report: Mapping[str, Any],
    ) -> dict[str, Any]:
        metric_id = str(metric.get("metric_id") or "").strip()
        operator = str(metric.get("operator") or "gte")
        target_value = _coerce_float(metric.get("target_value"))
        current_value = _resolve_metric_value(report, metric_id)
        current_state, horizon_months = _resolve_metric_state(report, metric_id)

        passed: bool | None = None
        progress_ratio: float | None = None
        if current_value is not None and target_value is not None:
            passed = _compare(current_value, operator, target_value)
            progress_ratio = _progress_ratio(current_value, operator, target_value)
        elif current_state is not None and target_value is not None:
            passed = _compare_runway_state(
                state=current_state,
                operator=operator,
                target=target_value,
                horizon_months=horizon_months,
            )
            if passed is True:
                progress_ratio = 1.0

        return {
            "metric_id": metric_id,
            "current_value": current_value,
            "current_state": current_state,
            "horizon_months": horizon_months,
            "target_value": target_value,
            "operator": operator,
            "unit": metric.get("unit"),
            "passed": passed,
            "progress_ratio": progress_ratio,
        }


def _to_plain_data(value: Any) -> Mapping[str, Any]:
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(mode="json")
        return dumped if isinstance(dumped, Mapping) else {}
    return value if isinstance(value, Mapping) else {}


def _quant_meta(report: Mapping[str, Any]) -> dict[str, Any]:
    meta = report.get("meta")
    return dict(meta) if isinstance(meta, Mapping) else {}


def _resolve_metric_value(report: Mapping[str, Any], metric_id: str) -> float | None:
    if not metric_id:
        return None

    path = tuple(part for part in metric_id.split(".") if part)
    candidates = [path]
    alias = _METRIC_ALIASES.get(metric_id)
    if alias:
        candidates.insert(0, alias)
    if path and path[0] != "metrics":
        candidates.insert(0, ("metrics", *path))

    for candidate in candidates:
        value = _resolve_path(report, candidate)
        numeric = _coerce_float(value)
        if numeric is not None:
            return numeric
    return None


def _resolve_metric_state(
    report: Mapping[str, Any], metric_id: str
) -> tuple[str | None, float | None]:
    path = tuple(part for part in metric_id.split(".") if part)
    if path and path[0] != "metrics":
        path = ("metrics", *path)
    if len(path) < 2 or path[-2:] != ("survival_runway", "months"):
        return None, None
    state = _resolve_path(report, (*path[:-1], "state"))
    horizon = _coerce_float(
        _resolve_path(report, (*path[:-1], "horizon_months"))
    )
    normalized_state = str(state).strip().lower() if state is not None else None
    return normalized_state or None, horizon


def _compare_runway_state(
    *,
    state: str,
    operator: str,
    target: float,
    horizon_months: float | None,
) -> bool | None:
    if state == "not_depleting":
        return operator == "gte"
    if state == "beyond_horizon" and horizon_months is not None:
        if target <= horizon_months:
            return operator == "gte"
        return None
    return None


def _resolve_path(value: Any, parts: Sequence[str]) -> Any:
    current = value
    for part in parts:
        if isinstance(current, Mapping):
            if part not in current:
                return None
            current = current[part]
            continue
        if isinstance(current, Sequence) and not isinstance(current, (str, bytes)):
            if not part.isdigit():
                return None
            idx = int(part)
            if idx >= len(current):
                return None
            current = current[idx]
            continue
        return None
    return current


def _coerce_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        out = float(value)
    elif isinstance(value, str):
        try:
            out = float(value.replace(",", "").strip())
        except ValueError:
            return None
    else:
        return None
    return out if math.isfinite(out) else None


def _compare(current: float, operator: str, target: float) -> bool:
    if operator == "lte":
        return current <= target
    if operator == "eq":
        return math.isclose(current, target, rel_tol=1e-9, abs_tol=1e-9)
    return current >= target


def _progress_ratio(current: float, operator: str, target: float) -> float:
    if operator == "lte":
        if current <= target:
            return 1.0
        if current == 0:
            return 0.0
        return max(0.0, target / current)
    if operator == "eq":
        if math.isclose(current, target, rel_tol=1e-9, abs_tol=1e-9):
            return 1.0
        if current == 0 or target == 0:
            return 0.0
        return max(0.0, min(current / target, target / current))
    if target == 0:
        return 1.0 if current >= target else 0.0
    return max(0.0, current / target)


def _health_score(metric_value: Mapping[str, Any]) -> float | None:
    ratio = metric_value.get("progress_ratio")
    if not isinstance(ratio, (int, float)):
        return None
    return round(min(100.0, max(0.0, float(ratio) * 100)), 2)


def _status(
    primary_value: Mapping[str, Any],
    health_score: float | None,
    guardrails: Sequence[Mapping[str, Any]],
) -> str:
    if primary_value.get("passed") is None:
        return "unknown"
    if primary_value.get("passed") is False:
        if health_score is not None and health_score >= 80:
            return "at_risk"
        return "blocked"
    if any(
        item.get("passed") is not True
        for item in guardrails
    ):
        return "at_risk"
    return "on_track"


def _threshold_blocker(metric_value: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "metric_id": metric_value["metric_id"],
        "reason": "threshold_not_met",
        "current_value": metric_value["current_value"],
        "target_value": metric_value["target_value"],
        "operator": metric_value["operator"],
    }
