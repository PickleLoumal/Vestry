from __future__ import annotations

import pytest

from vestry.application.services.goal_prompt import GoalPromptService


@pytest.mark.asyncio
async def test_goal_prompt_service_builds_active_goal_summaries() -> None:
    class _Repo:
        async def list(self, *, active_only: bool = False):
            assert active_only is True
            return [
                {
                    "title": "Keep runway above 5 months",
                    "priority": "critical",
                    "scope_type": "ledger",
                    "scope_ref_id": None,
                    "scope_value": None,
                    "primary_metric": {
                        "metric_id": "survival_runway.months",
                        "operator": "gte",
                        "target_value": 5,
                        "unit": "months",
                    },
                    "guardrails": [
                        {
                            "metric_id": "savings_rate",
                            "operator": "gte",
                            "target_value": 20,
                            "unit": "percent",
                            "enabled": True,
                        },
                        {
                            "metric_id": "expense_volatility",
                            "operator": "lte",
                            "target_value": 1,
                            "enabled": False,
                        },
                    ],
                }
            ]

    summaries = await GoalPromptService(repository=_Repo()).active_goal_summaries()

    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.title == "Keep runway above 5 months"
    assert summary.priority == "critical"
    assert summary.scope == "ledger"
    assert summary.primary_metric == "survival_runway.months >= 5 months"
    assert summary.current_status == "not_evaluated"
    assert summary.guardrails == ("savings_rate >= 20 percent",)
