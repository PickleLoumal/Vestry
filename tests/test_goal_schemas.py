from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.goals import (
    GoalCreateRequest,
    GoalPriority,
    GoalScopeType,
    GoalStatus,
)


def test_goal_create_request_accepts_primary_metric_guardrails_and_scope() -> None:
    request = GoalCreateRequest.model_validate(
        {
            "title": "Keep runway above 5 months",
            "template_id": "runway_cash_reserve",
            "priority": "critical",
            "scope_type": "ledger",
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
    )

    assert request.status == GoalStatus.DRAFT
    assert request.priority == GoalPriority.CRITICAL
    assert request.scope_type == GoalScopeType.LEDGER
    assert request.primary_metric.metric_id == "survival_runway.months"
    assert request.guardrails[0].enabled is True


def test_goal_create_request_rejects_active_without_primary_metric() -> None:
    with pytest.raises(ValidationError, match="primary_metric is required"):
        GoalCreateRequest.model_validate(
            {
                "title": "Keep runway above 5 months",
                "template_id": "runway_cash_reserve",
                "status": "active",
                "priority": "critical",
                "scope_type": "ledger",
            }
        )


def test_goal_create_request_requires_scope_ref_for_bound_scopes() -> None:
    with pytest.raises(ValidationError, match="scope_ref_id is required"):
        GoalCreateRequest.model_validate(
            {
                "title": "Dining stays under budget",
                "template_id": "budget_spending_cap",
                "scope_type": "category",
                "primary_metric": {
                    "metric_id": "budget.utilization_pct",
                    "operator": "lte",
                    "target_value": 100,
                },
            }
        )
