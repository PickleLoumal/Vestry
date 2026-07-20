from __future__ import annotations

import pytest

from vestry.onboarding.drafts import validate_stage_draft
from vestry.onboarding.errors import DraftVersionConflictError
from vestry.onboarding.models import (
    ONBOARDING_STEP_ORDER,
    OnboardingStageStatus,
    OnboardingStep,
)
from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService


@pytest.mark.asyncio
async def test_review_is_idempotent_and_does_not_call_formal_applier() -> None:
    class _NeverApply:
        async def apply(self, **_kwargs):
            raise AssertionError("stage review must not apply formal objects")

    repo = InMemoryOnboardingRepository()
    service = OnboardingService(repository=repo, stage_applier=_NeverApply())
    await service.start("user-1")
    baseline = {
        "reporting_currency": "HKD",
        "preferred_name": "Jacky",
        "average_monthly_take_home_income": 30000,
        "average_monthly_all_in_expenses": 18000,
        "income_stability": "stable",
        "expense_tag_percentages": {
            "Fixed Expenses": 50,
            "Daily Expenses": 40,
            "Unexpected Expenses": 10,
        },
    }
    await service.replace_stage_draft("user-1", "baseline", baseline, 0)

    first = await service.review_stage("user-1", "baseline", 1)
    retry = await service.review_stage("user-1", "baseline", 1)

    assert first.state.current_step == OnboardingStep.PROFILE
    assert retry.idempotent_retry is True


@pytest.mark.asyncio
async def test_final_review_edit_rewinds_statuses_but_preserves_downstream_drafts(
) -> None:
    repo = InMemoryOnboardingRepository()
    service = OnboardingService(repository=repo)
    await service.start("user-1")
    stored = repo._states["user-1"]
    for index, stage in enumerate(stored.steps):
        stage.status = (
            OnboardingStageStatus.REVIEWED
            if stage.step != OnboardingStep.REVIEW
            else OnboardingStageStatus.DRAFT
        )
        stage.draft = {"marker": stage.step.value}
        stage.version = index + 1
    stored.current_step = OnboardingStep.REVIEW
    original_budget = dict(stored.stage(OnboardingStep.BUDGET).draft)

    updated = await service.replace_stage_draft(
        "user-1",
        OnboardingStep.PROFILE,
        {"marker": "edited"},
        stored.stage(OnboardingStep.PROFILE).version,
    )

    assert updated.current_step == OnboardingStep.PROFILE
    assert updated.stage(OnboardingStep.PROFILE).status == OnboardingStageStatus.DRAFT
    assert updated.stage(OnboardingStep.BUDGET).draft == original_budget
    assert all(
        updated.stage(step).status == OnboardingStageStatus.PENDING
        for step in ONBOARDING_STEP_ORDER[2:]
    )


@pytest.mark.asyncio
async def test_review_rejects_a_stale_version() -> None:
    repo = InMemoryOnboardingRepository()
    service = OnboardingService(repository=repo)
    await service.start("user-1")
    await service.replace_stage_draft("user-1", "baseline", {}, 0)

    with pytest.raises(DraftVersionConflictError):
        await service.review_stage("user-1", "baseline", 0)


@pytest.mark.asyncio
async def test_categories_review_seeds_a_complete_cent_exact_budget_draft() -> None:
    repo = InMemoryOnboardingRepository()
    service = OnboardingService(repository=repo)
    owner = "user-1"
    await service.start(owner)

    baseline = {
        "reporting_currency": "USD",
        "preferred_name": "Jacky",
        "average_monthly_take_home_income": 5000,
        "average_monthly_all_in_expenses": 3500,
        "income_stability": "stable",
        "expense_tag_percentages": {
            "Fixed Expenses": 30,
            "Daily Expenses": 50,
            "Unexpected Expenses": 20,
        },
    }
    state = await service.replace_stage_draft(owner, "baseline", baseline, 0)
    state = (await service.review_stage(owner, "baseline", 1)).state

    profile = {
        "age_band": "under_25",
        "employment_status": "employed",
        "risk_posture": "conservative",
        "primary_financial_goal": "Accumulate 10,000 USD in total wealth",
        "household_responsibilities": [],
        "housing_status": "rent",
        "off_ledger_assets": [],
    }
    state = await service.replace_stage_draft(
        owner, "profile", profile, state.stage(OnboardingStep.PROFILE).version
    )
    state = (
        await service.review_stage(
            owner, "profile", state.stage(OnboardingStep.PROFILE).version
        )
    ).state

    accounts = {
        "cash_accounts": [
            {
                "draft_id": "cash-chase",
                "name": "Chase checking",
                "subtype": "checking",
                "currency_code": "USD",
                "balance": 8000,
            }
        ],
        "has_credit_cards": False,
        "credit_cards": [],
        "installments": [],
        "has_subscriptions": False,
        "subscriptions": [],
    }
    state = await service.replace_stage_draft(
        owner, "accounts", accounts, state.stage(OnboardingStep.ACCOUNTS).version
    )
    state = (
        await service.review_stage(
            owner, "accounts", state.stage(OnboardingStep.ACCOUNTS).version
        )
    ).state

    categories_stage = state.stage(OnboardingStep.CATEGORIES)
    assert len(categories_stage.draft["categories"]) == 13
    state = (
        await service.review_stage(
            owner, "categories", categories_stage.version
        )
    ).state

    budget_stage = state.stage(OnboardingStep.BUDGET)
    budget = validate_stage_draft(OnboardingStep.BUDGET, budget_stage.draft)
    assert budget["currency"] == "USD"
    assert budget["planned_monthly_savings"] == 1500
    assert budget["ordinary_expense_budget"] == 3500
    assert len(budget["category_allocations"]) == 8
    assert sum(row["amount"] for row in budget["category_allocations"]) == 3500
    assert sum(row["amount"] for row in budget["tag_allocations"]) == 3500
    assert {row["tag"]: row["amount"] for row in budget["tag_allocations"]} == {
        "Fixed Expenses": 1050,
        "Daily Expenses": 1750,
        "Unexpected Expenses": 700,
    }

    reviewed = await service.review_stage(owner, "budget", budget_stage.version)
    assert reviewed.state.current_step == OnboardingStep.REVIEW
