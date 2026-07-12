from __future__ import annotations

import asyncio

import pytest

from vestry.onboarding.errors import StageApplicationInProgressError
from vestry.onboarding.models import OnboardingStep
from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService

PROFILE_DRAFT = {
    "preferences": {
        "language": "zh-HK",
        "tone": "balanced",
        "explanation_depth": "brief",
        "risk_posture": "balanced",
    },
    "goals": [
        {
            "draft_id": "goal-1",
            "title": "Build a six-month emergency fund",
            "priority": "critical",
            "primary_metric": {
                "metric_id": "survival_runway.months",
                "operator": "gte",
                "target_value": 6,
            },
        }
    ],
}

ACCOUNTS_DRAFT = {
    "reporting_currency": "HKD",
    "accounts": [
        {
            "draft_id": "account-1",
            "name": "Daily account",
            "account_type": "asset",
            "subtype": "checking",
            "currency_code": "HKD",
            "opening_balance": 1000,
            "include_net_worth": True,
        }
    ],
}


async def test_categories_are_seeded_and_budget_uses_confirmed_category_ids() -> None:
    class _StageApplier:
        async def apply(self, *, step, draft, **_kwargs):
            if step == OnboardingStep.PROFILE_GOALS:
                return ["memory-1", "goal-1"]
            if step == OnboardingStep.ACCOUNTS:
                return ["account-1"]
            if step == OnboardingStep.CATEGORIES:
                return [
                    f"category-{index}"
                    for index, _row in enumerate(draft["categories"])
                ]
            raise AssertionError(f"unexpected step {step}")

    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        stage_applier=_StageApplier(),
        session_id_factory=lambda: "session-1",
    )
    owner = "11111111-1111-1111-1111-111111111111"
    await service.start(owner)
    await service.replace_stage_draft(
        owner,
        OnboardingStep.PROFILE_GOALS,
        PROFILE_DRAFT,
        0,
    )
    await service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)
    await service.replace_stage_draft(
        owner,
        OnboardingStep.ACCOUNTS,
        ACCOUNTS_DRAFT,
        0,
    )
    accounts_confirmation = await service.confirm(
        owner,
        OnboardingStep.ACCOUNTS,
        1,
    )

    category_stage = accounts_confirmation.state.stage(OnboardingStep.CATEGORIES)
    category_names = {row["name"] for row in category_stage.draft["categories"]}
    assert {
        "Housing",
        "Food",
        "Transport",
        "Health",
        "Lifestyle",
        "Family",
        "Financial obligations",
        "Travel",
        "Other expense",
        "Employment",
        "Business",
        "Investment",
        "Other income",
    } <= category_names

    categories_confirmation = await service.confirm(
        owner,
        OnboardingStep.CATEGORIES,
        0,
    )

    confirmed_rows = categories_confirmation.state.stage(
        OnboardingStep.CATEGORIES
    ).draft["categories"]
    entity_by_draft_id = {
        row["draft_id"]: row["entity_id"] for row in confirmed_rows
    }
    budget_stage = categories_confirmation.state.stage(OnboardingStep.BUDGET)
    budget_category_ids = {
        row["category_id"] for row in budget_stage.draft["allocations"]
    }
    expected_root_expense_ids = {
        entity_by_draft_id[row["draft_id"]]
        for row in confirmed_rows
        if row["category_type"] == "expense"
        and row.get("parent_draft_id") is None
    }
    assert budget_category_ids == expected_root_expense_ids
    assert all(
        category_id.startswith("category-")
        for category_id in budget_category_ids
    )


async def test_confirm_retry_is_idempotent_and_does_not_apply_twice() -> None:
    class _StageApplier:
        calls = 0

        async def apply(self, **_kwargs):
            self.calls += 1
            return ["memory-1", "goal-1"]

    applier = _StageApplier()
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        stage_applier=applier,
        session_id_factory=lambda: "session-1",
    )
    owner = "11111111-1111-1111-1111-111111111111"
    await service.start(owner)
    await service.replace_stage_draft(
        owner,
        OnboardingStep.PROFILE_GOALS,
        PROFILE_DRAFT,
        0,
    )

    first = await service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)
    retry = await service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)

    assert first.idempotent_retry is False
    assert retry.idempotent_retry is True
    assert retry.created_entity_ids == first.created_entity_ids
    assert applier.calls == 1


async def test_confirm_claim_blocks_concurrent_confirm_and_draft_write() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()

    class _StageApplier:
        calls = 0

        async def apply(self, **_kwargs):
            self.calls += 1
            entered.set()
            await release.wait()
            return ["goal-1"]

    applier = _StageApplier()
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        stage_applier=applier,
        session_id_factory=lambda: "session-1",
    )
    owner = "11111111-1111-1111-1111-111111111111"
    await service.start(owner)
    await service.replace_stage_draft(
        owner,
        OnboardingStep.PROFILE_GOALS,
        PROFILE_DRAFT,
        0,
    )

    first_confirm = asyncio.create_task(
        service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)
    )
    await entered.wait()

    with pytest.raises(StageApplicationInProgressError):
        await service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)
    with pytest.raises(StageApplicationInProgressError):
        await service.replace_stage_draft(
            owner,
            OnboardingStep.PROFILE_GOALS,
            PROFILE_DRAFT,
            1,
        )

    release.set()
    result = await first_confirm
    assert result.state.current_step == OnboardingStep.ACCOUNTS
    assert applier.calls == 1


async def test_failed_apply_releases_claim_for_idempotent_retry() -> None:
    class _StageApplier:
        calls = 0

        async def apply(self, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("private provider diagnostic")
            return ["goal-1"]

    applier = _StageApplier()
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        stage_applier=applier,
        session_id_factory=lambda: "session-1",
    )
    owner = "11111111-1111-1111-1111-111111111111"
    await service.start(owner)
    await service.replace_stage_draft(
        owner,
        OnboardingStep.PROFILE_GOALS,
        PROFILE_DRAFT,
        0,
    )

    with pytest.raises(Exception) as failure:
        await service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)
    assert getattr(failure.value, "context", {}) == {
        "reason": "formal_write_failed"
    }

    retry = await service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)
    assert retry.state.current_step == OnboardingStep.ACCOUNTS
    assert applier.calls == 2


async def test_budget_rejects_unconfirmed_category_ids() -> None:
    class _StageApplier:
        async def apply(self, *, step, draft, **_kwargs):
            if step == OnboardingStep.PROFILE_GOALS:
                return ["memory-1", "goal-1"]
            if step == OnboardingStep.ACCOUNTS:
                return ["account-1"]
            if step == OnboardingStep.CATEGORIES:
                return [
                    f"category-{index}"
                    for index, _row in enumerate(draft["categories"])
                ]
            raise AssertionError("unconfirmed category must not reach budget applier")

    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        stage_applier=_StageApplier(),
        session_id_factory=lambda: "session-1",
    )
    owner = "11111111-1111-1111-1111-111111111111"
    await service.start(owner)
    await service.replace_stage_draft(
        owner, OnboardingStep.PROFILE_GOALS, PROFILE_DRAFT, 0
    )
    await service.confirm(owner, OnboardingStep.PROFILE_GOALS, 1)
    await service.replace_stage_draft(
        owner, OnboardingStep.ACCOUNTS, ACCOUNTS_DRAFT, 0
    )
    await service.confirm(owner, OnboardingStep.ACCOUNTS, 1)
    await service.confirm(owner, OnboardingStep.CATEGORIES, 0)
    state = await service.replace_stage_draft(
        owner,
        OnboardingStep.BUDGET,
        {
            "month": "2026-07",
            "scope": "from_month",
            "currency": "HKD",
            "net_monthly_income": 10000,
            "fixed_monthly_expenses": 3000,
            "savings_target_amount": 2000,
            "total_amount": 5000,
            "allocations": [{"category_id": "not-confirmed", "amount": 100}],
            "tag_allocations": [
                {"tag": "Fixed Expenses", "amount": 0},
                {"tag": "Daily Expenses", "amount": 0},
                {"tag": "Unexpected Expenses", "amount": 0},
            ],
        },
        0,
    )

    try:
        await service.confirm(owner, OnboardingStep.BUDGET, 1)
    except Exception as exc:
        error = exc
    else:
        raise AssertionError("budget confirmation should fail")

    assert getattr(error, "code", None) == "invalid_stage_draft"
    current = await service.get_state(owner)
    assert current.current_step == OnboardingStep.BUDGET
    assert state.stage(OnboardingStep.BUDGET).version == 1
