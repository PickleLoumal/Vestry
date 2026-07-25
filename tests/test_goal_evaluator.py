from __future__ import annotations

import pytest

from vestry.application.services.goal_evaluator import GoalEvaluator


def test_goal_evaluator_resolves_quant_metric_paths_and_scores_on_track() -> None:
    goal = {
        "id": "goal-runway",
        "primary_metric": {
            "metric_id": "survival_runway.months",
            "operator": "gte",
            "target_value": 5,
            "unit": "months",
        },
        "guardrails": [
            {
                "metric_id": "savings_rate_percent",
                "operator": "gte",
                "target_value": 20,
                "unit": "percent",
                "enabled": True,
            }
        ],
    }
    quant_report = {
        "metrics": {
            "survival_runway": {"months": 5.4},
            "savings_rate_percent": 22.5,
        },
        "meta": {"transactions_analyzed": 48},
    }

    result = GoalEvaluator().evaluate(goal, quant_report)

    assert result.status == "on_track"
    assert result.health_score == 100.0
    assert result.primary_metric_value["metric_id"] == "survival_runway.months"
    assert result.primary_metric_value["current_value"] == 5.4
    assert result.primary_metric_value["passed"] is True
    assert result.primary_metric_value["progress_ratio"] == pytest.approx(1.08)
    assert result.guardrail_values[0]["metric_id"] == "savings_rate_percent"
    assert result.guardrail_values[0]["passed"] is True
    assert result.blockers == []
    assert result.quant_meta == {"transactions_analyzed": 48}


def test_goal_evaluator_marks_goal_at_risk_when_guardrail_fails() -> None:
    goal = {
        "id": "goal-runway",
        "primary_metric": {
            "metric_id": "metrics.survival_runway.months",
            "operator": "gte",
            "target_value": 5,
            "unit": "months",
        },
        "guardrails": [
            {
                "metric_id": "metrics.savings_rate_percent",
                "operator": "gte",
                "target_value": 20,
                "unit": "percent",
                "enabled": True,
            }
        ],
    }
    quant_report = {
        "metrics": {
            "survival_runway": {"months": 5.1},
            "savings_rate_percent": 14.0,
        },
        "meta": {},
    }

    result = GoalEvaluator().evaluate(goal, quant_report)

    assert result.status == "at_risk"
    assert result.health_score == 100.0
    assert result.primary_metric_value["passed"] is True
    assert result.guardrail_values[0]["passed"] is False
    assert result.blockers == [
        {
            "metric_id": "metrics.savings_rate_percent",
            "reason": "threshold_not_met",
            "current_value": 14.0,
            "target_value": 20.0,
            "operator": "gte",
        }
    ]


def test_goal_evaluator_treats_non_depleting_runway_as_meeting_gte_target() -> None:
    goal = {
        "id": "goal-runway",
        "primary_metric": {
            "metric_id": "survival_runway.months",
            "operator": "gte",
            "target_value": 12,
            "unit": "months",
        },
        "guardrails": [],
    }
    report = {
        "metrics": {
            "survival_runway": {
                "months": None,
                "state": "not_depleting",
                "horizon_months": None,
            }
        }
    }

    result = GoalEvaluator().evaluate(goal, report)

    assert result.status == "on_track"
    assert result.primary_metric_value["current_state"] == "not_depleting"
    assert result.primary_metric_value["passed"] is True


def test_goal_evaluator_resolves_short_metric_aliases_to_deepscan_paths() -> None:
    goal = {
        "id": "goal-liquidity",
        "primary_metric": {
            "metric_id": "liquidity_coverage_months",
            "operator": "gte",
            "target_value": 3,
            "unit": "months",
        },
        "guardrails": [
            {
                "metric_id": "monthly_expense",
                "operator": "lte",
                "target_value": 20000,
                "unit": "HKD",
                "enabled": True,
            }
        ],
    }
    quant_report = {
        "metrics": {
            "avg_monthly_expense": 30270.0,
            "net_worth": {
                "financial_structure": {
                    "liquidity_coverage": {
                        "state": "available",
                        "months": 2.53,
                    },
                }
            },
        },
        "meta": {},
    }

    result = GoalEvaluator().evaluate(goal, quant_report)

    assert result.primary_metric_value["metric_id"] == "liquidity_coverage_months"
    assert result.primary_metric_value["current_value"] == 2.53
    assert result.guardrail_values[0]["metric_id"] == "monthly_expense"
    assert result.guardrail_values[0]["current_value"] == 30270.0


def test_goal_evaluator_returns_unknown_when_primary_metric_is_missing() -> None:
    goal = {
        "id": "goal-runway",
        "primary_metric": {
            "metric_id": "survival_runway.months",
            "operator": "gte",
            "target_value": 5,
        },
        "guardrails": [],
    }

    result = GoalEvaluator().evaluate(goal, {"metrics": {}, "meta": {}})

    assert result.status == "unknown"
    assert result.health_score is None
    assert result.primary_metric_value["current_value"] is None
    assert result.primary_metric_value["passed"] is None
    assert result.blockers == [
        {
            "metric_id": "survival_runway.months",
            "reason": "metric_missing",
        }
    ]
