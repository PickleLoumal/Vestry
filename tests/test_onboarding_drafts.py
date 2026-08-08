from __future__ import annotations

import pytest

from vestry.onboarding.drafts import InstallmentDraft, validate_stage_draft
from vestry.onboarding.errors import InvalidStageDraftError
from vestry.onboarding.models import OnboardingStep


def test_installment_draft_separates_principal_fees_and_due_anchor() -> None:
    draft = InstallmentDraft(
        draft_id="installment-1",
        credit_card_draft_id="card-1",
        name="Camera plan",
        amount_basis="principal_total",
        amount=3000,
        fee_basis="total",
        fee_amount=99,
        installments_total=3,
        installments_paid=1,
        start_date="2026-01-31",
        next_due_date="2026-02-28",
    )

    payload = draft.to_application_payload(currency="HKD")

    assert payload["principal_total"] == 3000
    assert payload["repayment_total"] == 3099
    assert payload["fee_total"] == 99
    assert payload["regular_payment_amount"] == 1033


def test_installment_draft_requires_one_fee_amount_for_fee_basis() -> None:
    with pytest.raises(ValueError, match="fee_amount is required"):
        InstallmentDraft(
            draft_id="installment-1",
            credit_card_draft_id="card-1",
            name="Camera plan",
            amount_basis="repayment_total",
            amount=3000,
            fee_basis="total",
            installments_total=3,
            installments_paid=0,
            start_date="2026-01-31",
            next_due_date="2026-01-31",
        )


def test_profile_confirm_tolerates_forward_compatible_draft_fields() -> None:
    validated = validate_stage_draft(
        OnboardingStep.PROFILE_GOALS,
        {
            "preferences": {
                "language": "zh-HK",
                "tone": "balanced",
                "explanation_depth": "brief",
                "risk_posture": "balanced",
                "future_preference": "preserved in canonical draft",
            },
            "goals": [
                {
                    "draft_id": "goal-1",
                    "title": "Emergency fund",
                    "importance": "standard",
                    "effective_from": "2026-08-07",
                    "factors": [
                        {
                            "metric_key": "liquidity_coverage_months",
                            "scope": {"type": "ledger"},
                            "window": {"kind": "trailing_months", "months": 3},
                            "presentation_role": "primary",
                            "health_effect": "required",
                            "direction": "at_least",
                            "healthy_boundary": "6",
                            "critical_boundary": "4",
                        }
                    ],
                    "future_goal_field": True,
                }
            ],
            "future_stage_field": True,
        },
    )

    assert validated["goals"][0]["definition"]["title"] == "Emergency fund"
    assert validated["goals"][0]["idempotency_key"] == ("onboarding-goal:goal-1")
    assert "lifecycle_state" not in validated["goals"][0]
    assert "metadata" not in validated["goals"][0]["definition"]
    assert validated["goals"][0]["definition"]["factors"][0]["healthy_boundary"] == "6"


def test_profile_recommendation_inputs_are_required_only_for_versioned_drafts() -> None:
    legacy_profile = {
        "age_band": "25_34",
        "employment_status": "employed",
        "risk_posture": "balanced",
        "primary_financial_goal": "Build an emergency fund",
    }

    legacy = validate_stage_draft(OnboardingStep.PROFILE, legacy_profile)

    assert legacy["household_responsibilities"] == []
    assert legacy["housing_status"] == "other_shared"
    assert legacy["off_ledger_assets"] == []
    with pytest.raises(InvalidStageDraftError):
        validate_stage_draft(
            OnboardingStep.PROFILE,
            {**legacy_profile, "recommendation_inputs_version": 1},
        )

    current = validate_stage_draft(
        OnboardingStep.PROFILE,
        {
            **legacy_profile,
            "recommendation_inputs_version": 1,
            "household_responsibilities": [],
            "housing_status": "rent",
            "off_ledger_assets": [],
        },
    )
    assert current["recommendation_inputs_version"] == 1


def test_budget_confirm_rejects_duplicate_category_allocations() -> None:
    draft = {
        "month": "2026-07",
        "scope": "from_month",
        "currency": "HKD",
        "net_monthly_income": 10000,
        "fixed_monthly_expenses": 3000,
        "total_amount": 5000,
        "allocations": [
            {"category_id": "category-1", "amount": 1000},
            {"category_id": "category-1", "amount": 500},
        ],
        "tag_allocations": [
            {"tag": "Fixed Expenses", "amount": 1000},
            {"tag": "Daily Expenses", "amount": 3000},
            {"tag": "Unexpected Expenses", "amount": 1000},
        ],
    }

    with pytest.raises(InvalidStageDraftError):
        validate_stage_draft(OnboardingStep.BUDGET, draft)


def test_budget_confirm_requires_each_canonical_tag_exactly_once() -> None:
    draft = {
        "month": "2026-07",
        "scope": "from_month",
        "currency": "HKD",
        "net_monthly_income": 10000,
        "fixed_monthly_expenses": 3000,
        "total_amount": 5000,
        "allocations": [],
        "tag_allocations": [
            {"tag": "Fixed Expenses", "amount": 1000},
            {"tag": "Daily Expenses", "amount": 4000},
        ],
    }

    with pytest.raises(InvalidStageDraftError):
        validate_stage_draft(OnboardingStep.BUDGET, draft)


def test_category_confirm_rejects_parent_cycles() -> None:
    with pytest.raises(InvalidStageDraftError):
        validate_stage_draft(
            OnboardingStep.CATEGORIES,
            {
                "categories": [
                    {
                        "draft_id": "one",
                        "name": "One",
                        "category_type": "expense",
                        "parent_draft_id": "two",
                    },
                    {
                        "draft_id": "two",
                        "name": "Two",
                        "category_type": "expense",
                        "parent_draft_id": "one",
                    },
                ]
            },
        )
