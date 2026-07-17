from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from vestry.onboarding.models import OnboardingStep
from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService
from vestry.orchestrator.onboarding_runtime import (
    complete_onboarding_for_runtime,
    replace_onboarding_draft_for_runtime,
    review_onboarding_stage_for_runtime,
)
from vestry.orchestrator.runtime_context import set_runtime_identity


class _RecordingCompletionApplier:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def apply_all(
        self,
        *,
        owner_user_id: str,
        drafts: Mapping[str, dict[str, Any]],
        idempotency_key: str,
    ) -> dict[str, list[str]]:
        self.calls.append(
            {
                "owner_user_id": owner_user_id,
                "drafts": dict(drafts),
                "idempotency_key": idempotency_key,
            }
        )
        return {
            "cash_accounts": ["cash-1"],
            "credit_cards": ["card-1"],
            "categories": ["category-1"],
            "budgets": ["budget-1"],
        }


@pytest.mark.asyncio
async def test_realistic_runtime_journey_reviews_each_stage_once_without_errors() -> (
    None
):
    owner = "user-journey"
    session_id = "onboarding-session-journey"
    completion_applier = _RecordingCompletionApplier()
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        session_id_factory=lambda: session_id,
        completion_applier=completion_applier,
    )
    await service.start(owner)

    review_results: list[dict[str, Any]] = []
    with set_runtime_identity(
        user_id=owner,
        session_id=session_id,
        current_route="/onboarding",
    ):
        state = await service.get_state(owner)
        result = await replace_onboarding_draft_for_runtime(
            step="baseline",
            arguments={
                "draft": {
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
                },
                "expected_version": state.stage(OnboardingStep.BASELINE).version,
            },
            facade_factory=lambda: service,
        )
        assert result["review_readiness"]["ready"] is True
        state = await service.get_state(owner)
        review_results.append(
            await review_onboarding_stage_for_runtime(
                arguments={
                    "step": "baseline",
                    "expected_version": state.stage(OnboardingStep.BASELINE).version,
                },
                facade_factory=lambda: service,
            )
        )

        state = await service.get_state(owner)
        result = await replace_onboarding_draft_for_runtime(
            step="profile",
            arguments={
                "draft": {
                    "age_band": "Under 25",
                    "employment_status": "Employed",
                    "risk_posture": "conservative",
                    "primary_financial_goal": (
                        "Accumulate 10,000 USD in total wealth"
                    ),
                    "household_responsibilities": [],
                    "housing_status": "rent",
                    "off_ledger_assets": [],
                },
                "expected_version": state.stage(OnboardingStep.PROFILE).version,
            },
            facade_factory=lambda: service,
        )
        assert result["review_readiness"]["ready"] is True
        state = await service.get_state(owner)
        review_results.append(
            await review_onboarding_stage_for_runtime(
                arguments={
                    "step": "profile",
                    "expected_version": state.stage(OnboardingStep.PROFILE).version,
                },
                facade_factory=lambda: service,
            )
        )

        state = await service.get_state(owner)
        result = await replace_onboarding_draft_for_runtime(
            step="accounts",
            arguments={
                "draft": {
                    "cash_accounts": [
                        {
                            "draft_id": "cash-chase",
                            "name": "Chase checking",
                            "subtype": "checking",
                            "currency_code": "USD",
                            "balance": 8000,
                        }
                    ],
                    "has_credit_cards": True,
                    "credit_cards": [
                        {
                            "draft_id": "card-hsbc",
                            "name": "HSBC credit card",
                            "card_network": "visa",
                            "card_last4": "1234",
                            "currency_code": "USD",
                            "bank_total_exposure": -1000,
                            "credit_limit": 5000,
                            "statement_day": 13,
                            "payment_due_day": 8,
                        }
                    ],
                    "installments": [],
                    "has_subscriptions": False,
                    "subscriptions": [],
                },
                "expected_version": state.stage(OnboardingStep.ACCOUNTS).version,
            },
            facade_factory=lambda: service,
        )
        assert result["review_readiness"]["ready"] is True
        state = await service.get_state(owner)
        assert (
            state.stage(OnboardingStep.ACCOUNTS).draft["credit_cards"][0][
                "bank_total_exposure"
            ]
            == 1000
        )
        review_results.append(
            await review_onboarding_stage_for_runtime(
                arguments={
                    "step": "accounts",
                    "expected_version": state.stage(OnboardingStep.ACCOUNTS).version,
                    "user_confirmed_next": True,
                },
                facade_factory=lambda: service,
            )
        )

        state = await service.get_state(owner)
        assert len(state.stage(OnboardingStep.CATEGORIES).draft["categories"]) == 13
        review_results.append(
            await review_onboarding_stage_for_runtime(
                arguments={
                    "step": "categories",
                    "expected_version": state.stage(
                        OnboardingStep.CATEGORIES
                    ).version,
                    "user_confirmed_next": True,
                },
                facade_factory=lambda: service,
            )
        )

        state = await service.get_state(owner)
        budget = state.stage(OnboardingStep.BUDGET).draft
        assert len(budget["category_allocations"]) == 8
        assert sum(row["amount"] for row in budget["category_allocations"]) == 3500
        review_results.append(
            await review_onboarding_stage_for_runtime(
                arguments={
                    "step": "budget",
                    "expected_version": state.stage(OnboardingStep.BUDGET).version,
                },
                facade_factory=lambda: service,
            )
        )

        completion = await complete_onboarding_for_runtime(
            arguments={"summary": "Confirm Jacky's complete financial setup."},
            facade_factory=lambda: service,
        )

    assert [result["reviewed_step"] for result in review_results] == [
        "baseline",
        "profile",
        "accounts",
        "categories",
        "budget",
    ]
    assert all(result["kind"] == "onboarding_stage_review" for result in review_results)
    assert completion["kind"] == "onboarding_completion"
    assert completion["state"]["status"] == "completed"
    net_cash_position = completion["health_snapshot"]["metrics"][
        "net_cash_position"
    ]["value"]
    assert net_cash_position == 7000
    assert len(completion_applier.calls) == 1
