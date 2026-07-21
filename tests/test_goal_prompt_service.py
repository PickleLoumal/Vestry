from __future__ import annotations

import pytest

from vestry.application.services.goal_prompt import GoalPromptService
from vestry.ledger.tenancy import ledger_owner_scope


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
                            "metric_id": "savings_rate_percent",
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
    assert summary.guardrails == ("savings_rate_percent >= 20 percent",)


@pytest.mark.asyncio
async def test_goal_prompt_service_singleton_resolves_owner_per_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A process-singleton service must scope goals to the active request owner.

    Regression: the service used to freeze ``LedgerGoalRepository()`` at
    construction time (owner=None during DI startup), so every user's chat
    resolved goals to the first-created ledger — a cross-user goal leak.
    """
    constructed_owners: list[str | None] = []

    class _Repo:
        def __init__(self, *, owner_user_id: str | None = None, **_: object) -> None:
            self.owner_user_id = owner_user_id
            constructed_owners.append(owner_user_id)

        async def list(self, *, active_only: bool = False):
            assert active_only is True
            return [
                {
                    "title": f"goal-for-{self.owner_user_id}",
                    "priority": "standard",
                    "scope_type": "ledger",
                    "primary_metric": {
                        "metric_id": "liquid_assets",
                        "operator": "gte",
                        "target_value": 100000,
                    },
                    "guardrails": [],
                }
            ]

    monkeypatch.setattr(
        "vestry.application.services.goal_prompt.LedgerGoalRepository",
        _Repo,
    )

    # No injected repository -> behaves like the DI singleton.
    service = GoalPromptService()

    with ledger_owner_scope("user-a"):
        summaries_a = await service.active_goal_summaries()
    with ledger_owner_scope("user-b"):
        summaries_b = await service.active_goal_summaries()

    assert summaries_a[0].title == "goal-for-user-a"
    assert summaries_b[0].title == "goal-for-user-b"
    # A fresh, owner-scoped repository is built per call rather than reused.
    assert "user-a" in constructed_owners
    assert "user-b" in constructed_owners
