from __future__ import annotations

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.goal_prompt import GoalPromptService
from vestry.ledger.tenancy import ledger_owner_scope


def _funding_goal(title: str) -> dict:
    return {
        "id": f"goal-{title}",
        "lifecycle_state": "active",
        "definition": {
            "id": f"revision-{title}",
            "revision_number": 1,
            "title": title,
            "purpose": None,
            "priority": "high",
            "effective_from": "2026-08-07",
            "factors": [],
            "funding_plan": {"currency": "HKD", "target_amount": "100000"},
            "metadata": {},
            "recorded_at": "2026-08-07T00:00:00Z",
        },
        "assessment": None,
        "funding": {
            "binding_revision": 1,
            "funding_mode": "virtual",
            "funding_account": {
                "id": f"account-{title}",
                "name": f"{title} funds",
                "currency_code": "HKD",
                "is_virtual": True,
                "current_balance": "0",
            },
            "current_amount": "0",
            "status": "below_target",
            "source_breakdown": [],
            "availability": "available",
            "as_of": "2026-08-07",
            "captured_at": "2026-08-07T00:00:00Z",
            "source_record_key": f"goal-funding:goal-{title}:1:2026-08-07",
            "source_revision": "1" * 64,
            "scope_payload": {
                "scope_kind": "goal_funding_progress",
                "ledger_id": "ledger-1",
                "goal_id": f"goal-{title}",
                "definition_revision_id": f"revision-{title}",
                "binding_revision": 1,
                "funding_account_id": f"account-{title}",
                "currency": "HKD",
                "as_of": "2026-08-07",
                "evaluator_version": "goal-funding-progress@1",
            },
            "scope_fingerprint": "2" * 64,
            "evaluator_version": "goal-funding-progress@1",
        },
        "created_at": "2026-08-07T00:00:00Z",
        "updated_at": "2026-08-07T00:00:00Z",
    }


@pytest.mark.asyncio
async def test_goal_prompt_summary_contains_state_names_but_no_numeric_boundaries() -> (
    None
):
    class Repo:
        async def list(self, *, lifecycle_states: tuple[str, ...]):
            assert lifecycle_states == ("active", "paused")
            return [_funding_goal("Emergency resilience")]

    summary = (
        await GoalPromptService(
            repository=Repo(),
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        ).active_goal_summaries()
    )[0]

    assert summary.title == "Emergency resilience"
    assert summary.priority == "high"
    assert summary.lifecycle_state == "active"
    assert summary.factor_monitoring is False
    assert summary.health_status is None
    assert summary.availability is None
    assert summary.funding_status == "below_target"
    assert summary.scope == "ledger"
    assert summary.enabled_factor_keys == ()
    assert summary.as_of
    assert not hasattr(summary, "primary_metric")
    assert not hasattr(summary, "guardrails")


@pytest.mark.asyncio
async def test_goal_prompt_service_resolves_owner_per_call(monkeypatch) -> None:
    constructed_owners: list[str | None] = []

    class Repo:
        def __init__(self, *, owner_user_id: str | None = None, **_: object) -> None:
            self.owner_user_id = owner_user_id
            constructed_owners.append(owner_user_id)

        async def list(self, *, lifecycle_states: tuple[str, ...]):
            assert lifecycle_states == ("active", "paused")
            return [_funding_goal(f"goal-for-{self.owner_user_id}")]

    monkeypatch.setattr(
        "vestry.application.services.goal_prompt.LedgerGoalRepository",
        Repo,
    )
    service = GoalPromptService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    with ledger_owner_scope("user-a"):
        summaries_a = await service.active_goal_summaries()
    with ledger_owner_scope("user-b"):
        summaries_b = await service.active_goal_summaries()

    assert summaries_a[0].title == "goal-for-user-a"
    assert summaries_b[0].title == "goal-for-user-b"
    assert constructed_owners == ["user-a", "user-b"]
