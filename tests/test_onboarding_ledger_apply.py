from __future__ import annotations

from types import SimpleNamespace
from typing import ClassVar

import pytest

from vestry.onboarding.ledger_apply import LedgerOnboardingStageApplier
from vestry.onboarding.models import OnboardingStep

PROFILE_PAYLOAD = {
    "preferences": {
        "language": "zh-HK",
        "tone": "balanced",
        "explanation_depth": "brief",
        "risk_posture": "balanced",
    },
    "goals": [
        {
            "title": "Emergency fund",
            "status": "active",
            "priority": "critical",
            "template_id": "runway_cash_reserve",
            "scope_type": "ledger",
            "primary_metric": {
                "metric_id": "survival_runway.months",
                "operator": "gte",
                "target_value": 6,
            },
            "guardrails": [],
            "metadata": {"onboarding_draft_id": "goal-1"},
        }
    ],
}


class _GoalRepository:
    def __init__(self, *, fail_create: bool = False) -> None:
        self.fail_on_create = 1 if fail_create else None
        self.create_calls = 0
        self.rows: list[dict] = []
        self.updates: list[tuple[str, dict]] = []

    async def list(self, *, active_only: bool = False):
        _ = active_only
        return list(self.rows)

    async def create(self, payload):
        self.create_calls += 1
        if self.create_calls == self.fail_on_create:
            raise RuntimeError("goal store failed")
        row = {**payload, "id": f"goal-entity-{self.create_calls}"}
        self.rows.append(row)
        return row

    async def update(self, goal_id, patch):
        self.updates.append((goal_id, patch))
        for row in self.rows:
            if row["id"] == goal_id:
                row.update(patch)
                return row
        return None


async def test_profile_confirmation_works_without_curated_memory() -> None:
    goals = _GoalRepository()
    applier = LedgerOnboardingStageApplier(
        curated_memory=None,
        goal_repository_factory=lambda **_kwargs: goals,
    )

    created = await applier.apply(
        owner_user_id="owner-1",
        step=OnboardingStep.PROFILE_GOALS,
        draft=PROFILE_PAYLOAD,
        idempotency_key="onboarding:owner-1:profile_goals:1",
    )

    assert created == ["goal-entity-1"]


async def test_profile_goal_failure_compensates_new_curated_memory() -> None:
    goals = _GoalRepository(fail_create=True)

    class _Curated:
        deleted: ClassVar[list[dict]] = []

        async def list_for_user(self, **_kwargs):
            return []

        async def write(self, **_kwargs):
            return SimpleNamespace(
                id="00000000-0000-0000-0000-000000000001",
                source_session_id=_kwargs["source_session_id"],
            )

        async def delete(self, **kwargs):
            self.deleted.append(kwargs)
            return True

    curated = _Curated()
    applier = LedgerOnboardingStageApplier(
        curated_memory=curated,
        goal_repository_factory=lambda **_kwargs: goals,
    )

    with pytest.raises(RuntimeError, match="goal store failed"):
        await applier.apply(
            owner_user_id="owner-1",
            step=OnboardingStep.PROFILE_GOALS,
            draft=PROFILE_PAYLOAD,
            idempotency_key="onboarding:owner-1:profile_goals:1",
        )

    assert curated.deleted == [
        {
            "user_id": "owner-1",
            "memory_id": "00000000-0000-0000-0000-000000000001",
        }
    ]


async def test_profile_confirmation_degrades_when_curated_projection_is_down() -> None:
    goals = _GoalRepository()

    class _Curated:
        async def list_for_user(self, **_kwargs):
            raise RuntimeError("curated store is down")

    applier = LedgerOnboardingStageApplier(
        curated_memory=_Curated(),
        goal_repository_factory=lambda **_kwargs: goals,
    )

    created = await applier.apply(
        owner_user_id="owner-1",
        step=OnboardingStep.PROFILE_GOALS,
        draft=PROFILE_PAYLOAD,
        idempotency_key="onboarding:owner-1:profile_goals:1",
    )

    assert created == ["goal-entity-1"]


async def test_profile_retry_restores_goal_archived_by_saga_compensation() -> None:
    goals = _GoalRepository()
    goals.fail_on_create = 2
    payload = {
        **PROFILE_PAYLOAD,
        "goals": [
            PROFILE_PAYLOAD["goals"][0],
            {
                **PROFILE_PAYLOAD["goals"][0],
                "title": "Home deposit",
                "metadata": {"onboarding_draft_id": "goal-2"},
            },
        ],
    }
    applier = LedgerOnboardingStageApplier(
        curated_memory=None,
        goal_repository_factory=lambda **_kwargs: goals,
    )

    with pytest.raises(RuntimeError, match="goal store failed"):
        await applier.apply(
            owner_user_id="owner-1",
            step=OnboardingStep.PROFILE_GOALS,
            draft=payload,
            idempotency_key="onboarding:owner-1:profile_goals:1",
        )

    assert goals.rows[0]["status"] == "archived"
    goals.fail_on_create = None
    created = await applier.apply(
        owner_user_id="owner-1",
        step=OnboardingStep.PROFILE_GOALS,
        draft=payload,
        idempotency_key="onboarding:owner-1:profile_goals:1",
    )

    assert goals.rows[0]["status"] == "active"
    assert created == ["goal-entity-1", "goal-entity-3"]


def test_existing_account_must_match_every_confirmed_field() -> None:
    existing = {
        "name": "Daily account",
        "type": "asset",
        "subtype": "checking",
        "currency_code": "HKD",
        "current_balance": 1000.0,
        "include_net_worth": True,
        "notes": "Salary account",
        "card_network": "generic",
        "card_last4": None,
        "credit_card": None,
    }
    expected = {
        "name": "Daily account",
        "account_type": "asset",
        "subtype": "checking",
        "currency_code": "HKD",
        "opening_balance": 1000.0,
        "include_net_worth": True,
        "notes": "Different notes",
        "card_network": "generic",
        "card_last4": None,
        "credit_card": None,
    }

    with pytest.raises(ValueError, match="conflicts on notes"):
        LedgerOnboardingStageApplier._assert_account_matches(existing, expected)
