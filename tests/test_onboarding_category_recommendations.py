from __future__ import annotations

import pytest

from vestry.onboarding.budgeting import suggested_category_allocations
from vestry.onboarding.category_recommendations import (
    recommended_categories_draft,
)
from vestry.onboarding.drafts import validate_stage_draft
from vestry.onboarding.errors import InvalidStageDraftError
from vestry.onboarding.models import (
    OnboardingStageStatus,
    OnboardingState,
    OnboardingStep,
)
from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService


def test_neutral_renting_employee_gets_the_shared_category_skeleton() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "25_34",
            "employment_status": "employed",
            "household_responsibilities": [],
            "housing_status": "rent",
            "off_ledger_assets": [],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={
            "cash_accounts": [
                {
                    "draft_id": "cash-main",
                    "name": "Main account",
                    "subtype": "checking",
                    "currency_code": "USD",
                    "balance": 1000,
                }
            ],
            "has_credit_cards": False,
            "credit_cards": [],
            "installments": [],
        },
        locale="en",
    )

    validated = validate_stage_draft(OnboardingStep.CATEGORIES, draft)
    rows = validated["categories"]
    semantic_ids = {row["semantic_id"] for row in rows}

    assert len(rows) == 13
    assert "expense.housing.rent" in semantic_ids
    assert "expense.other" in semantic_ids
    assert "income.sources" in semantic_ids
    assert "income.salary_wages" in semantic_ids


def test_supported_student_gets_education_and_matching_income() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "under_25",
            "employment_status": "student",
            "household_responsibilities": [],
            "housing_status": "no_direct_cost",
            "off_ledger_assets": [],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={
            "cash_accounts": [],
            "credit_cards": [],
        },
        locale="en",
    )

    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == 14
    assert "expense.housing.contribution" in semantic_ids
    assert "expense.education_development" in semantic_ids
    assert "income.support_part_time" in semantic_ids
    assert "income.salary_wages" not in semantic_ids


def test_self_employed_homeowner_gets_property_work_and_business_categories() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "35_44",
            "employment_status": "self_employed",
            "household_responsibilities": [],
            "housing_status": "own_with_mortgage",
            "off_ledger_assets": ["business_ownership"],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={
            "cash_accounts": [],
            "credit_cards": [],
        },
        locale="en",
    )

    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == 17
    assert {
        "expense.housing.mortgage_property_charges",
        "expense.housing.home_maintenance",
        "expense.work_taxes",
        "expense.work_taxes.business_costs",
        "expense.work_taxes.taxes_professional_fees",
        "income.business_revenue",
    } <= semantic_ids
    assert "income.salary_wages" not in semantic_ids


def test_child_and_adult_care_replace_generic_lifestyle() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "45_54",
            "employment_status": "employed",
            "household_responsibilities": [
                "dependent_children",
                "adult_dependents",
            ],
            "housing_status": "rent",
            "off_ledger_assets": [],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={"cash_accounts": [], "credit_cards": []},
        locale="en",
    )

    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == 15
    assert "expense.lifestyle" not in semantic_ids
    assert {
        "expense.household_care",
        "expense.household_care.childcare",
        "expense.household_care.adult_care",
    } <= semantic_ids


def test_retired_homeowner_gets_health_protection_and_pension_income() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "65_plus",
            "employment_status": "retired",
            "household_responsibilities": [],
            "housing_status": "own_outright",
            "off_ledger_assets": ["retirement_pension"],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={"cash_accounts": [], "credit_cards": []},
        locale="en",
    )

    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == 16
    assert {
        "expense.housing.property_charges",
        "expense.housing.home_maintenance",
        "expense.health_protection",
        "expense.health_protection.medical_care",
        "expense.health_protection.insurance",
        "income.pension",
    } <= semantic_ids
    assert "expense.health_wellbeing" not in semantic_ids


def test_investments_and_income_property_add_income_and_property_costs() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "35_44",
            "employment_status": "employed",
            "household_responsibilities": [],
            "housing_status": "rent",
            "off_ledger_assets": ["investment_portfolio", "income_property"],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={"cash_accounts": [], "credit_cards": []},
        locale="en",
    )

    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == 16
    assert {
        "expense.property_costs",
        "income.investment",
        "income.rental",
    } <= semantic_ids


def test_multicurrency_accounts_use_the_last_normal_slot_for_financial_fees() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "25_34",
            "employment_status": "employed",
            "household_responsibilities": [],
            "housing_status": "rent",
            "off_ledger_assets": [],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={
            "cash_accounts": [
                {"currency_code": "USD"},
                {"currency_code": "HKD"},
            ],
            "credit_cards": [],
        },
        locale="en",
    )

    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == 14
    assert "expense.bank_financial_fees" in semantic_ids


def test_many_direct_signals_compact_deterministically_to_eighteen_nodes() -> None:
    profile = {
        "age_band": "under_25",
        "employment_status": "student",
        "household_responsibilities": [
            "dependent_children",
            "adult_dependents",
            "recurring_family_support",
            "pets",
        ],
        "housing_status": "own_with_mortgage",
        "off_ledger_assets": [
            "investment_portfolio",
            "income_property",
            "business_ownership",
            "retirement_pension",
        ],
        "recommendation_inputs_version": 1,
    }
    accounts = {
        "cash_accounts": [{"currency_code": "USD"}, {"currency_code": "HKD"}],
        "credit_cards": [{"currency_code": "USD"}, {"currency_code": "EUR"}],
    }

    first = recommended_categories_draft(
        profile_draft=profile,
        accounts_draft=accounts,
        locale="en",
    )
    second = recommended_categories_draft(
        profile_draft=profile,
        accounts_draft=accounts,
        locale="en",
    )
    rows = first["categories"]
    by_id = {row["draft_id"]: row for row in rows}
    semantic_ids = {row["semantic_id"] for row in rows}

    assert first == second
    assert len(rows) == 18
    assert len(by_id) == len(rows)
    assert {
        "expense.other",
        "income.sources",
        "expense.housing.mortgage_property_charges",
        "expense.household_care",
        "expense.work_taxes",
        "expense.property_costs",
        "income.support_part_time",
        "income.asset_income",
        "expense.bank_financial_fees",
    } <= semantic_ids
    assert "expense.food.dining_out" not in semantic_ids
    for row in rows:
        parent_id = row.get("parent_draft_id")
        if parent_id is not None:
            assert parent_id in by_id
            assert by_id[parent_id]["category_type"] == row["category_type"]


def test_business_and_rental_income_compact_before_single_care_detail() -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "employment_status": "student",
            "household_responsibilities": ["dependent_children"],
            "housing_status": "own_with_mortgage",
            "off_ledger_assets": ["income_property", "business_ownership"],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={},
        locale="en",
    )
    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == 18
    assert "expense.household_care.childcare" in semantic_ids
    assert "income.asset_income" in semantic_ids
    assert "income.business_revenue" not in semantic_ids
    assert "income.rental" not in semantic_ids


@pytest.mark.parametrize(
    ("locale", "housing_name"),
    [
        ("en", "Housing & utilities"),
        ("zh-Hans", "住房与公用事业"),
        ("zh-Hant", "住房與公用事業"),
        ("es", "Vivienda y servicios"),
        ("fr", "Logement et services publics"),
        ("de", "Wohnen & Nebenkosten"),
        ("pt", "Moradia e serviços essenciais"),
        ("ja", "住居・公共料金"),
        ("ko", "주거 및 공과금"),
    ],
)
def test_locales_only_change_display_names(locale: str, housing_name: str) -> None:
    profile = {
        "employment_status": "employed",
        "household_responsibilities": [],
        "housing_status": "rent",
        "off_ledger_assets": [],
        "recommendation_inputs_version": 1,
    }
    english = recommended_categories_draft(
        profile_draft=profile,
        accounts_draft={},
        locale="en",
    )
    localized = recommended_categories_draft(
        profile_draft=profile,
        accounts_draft={},
        locale=locale,
    )

    assert localized["categories"][0]["name"] == housing_name
    assert [
        (row["semantic_id"], row["draft_id"], row.get("parent_draft_id"))
        for row in localized["categories"]
    ] == [
        (row["semantic_id"], row["draft_id"], row.get("parent_draft_id"))
        for row in english["categories"]
    ]


@pytest.mark.parametrize(
    ("employment_status", "income_semantic_id", "expected_count"),
    [
        ("freelance_contract", "income.contract_gig", 14),
        ("not_working", "income.support_benefits", 13),
    ],
)
def test_employment_status_selects_the_matching_primary_income(
    employment_status: str,
    income_semantic_id: str,
    expected_count: int,
) -> None:
    draft = recommended_categories_draft(
        profile_draft={
            "age_band": "65_plus",
            "employment_status": employment_status,
            "household_responsibilities": [],
            "housing_status": "rent",
            "off_ledger_assets": [],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={},
        locale="en",
    )
    semantic_ids = {row["semantic_id"] for row in draft["categories"]}

    assert len(draft["categories"]) == expected_count
    assert income_semantic_id in semantic_ids
    assert "income.salary_wages" not in semantic_ids
    assert "expense.education_development" not in semantic_ids
    assert "expense.health_protection" not in semantic_ids
    if employment_status == "freelance_contract":
        assert "expense.work_taxes" in semantic_ids


@pytest.mark.asyncio
async def test_new_sessions_seed_the_versioned_profile_question_contract() -> None:
    service = OnboardingService(repository=InMemoryOnboardingRepository())
    started = await service.start("user-1")
    assert started.stage(OnboardingStep.PROFILE).draft == {
        "recommendation_inputs_version": 1
    }
    baseline = {
        "reporting_currency": "USD",
        "preferred_name": "Alex",
        "average_monthly_take_home_income": 5000,
        "average_monthly_all_in_expenses": 3500,
        "income_stability": "stable",
        "expense_tag_percentages": {
            "Fixed Expenses": 50,
            "Daily Expenses": 40,
            "Unexpected Expenses": 10,
        },
    }
    state = await service.replace_stage_draft(
        "user-1",
        OnboardingStep.BASELINE,
        baseline,
        0,
    )

    reviewed = await service.review_stage(
        "user-1",
        OnboardingStep.BASELINE,
        state.stage(OnboardingStep.BASELINE).version,
    )

    assert reviewed.state.stage(OnboardingStep.PROFILE).draft == {
        "recommendation_inputs_version": 1
    }
    state = await service.replace_stage_draft(
        "user-1",
        OnboardingStep.PROFILE,
        {
            "age_band": "25_34",
            "employment_status": "employed",
            "risk_posture": "balanced",
            "primary_financial_goal": "Build an emergency fund",
        },
        reviewed.state.stage(OnboardingStep.PROFILE).version,
    )
    assert (
        state.stage(OnboardingStep.PROFILE).draft["recommendation_inputs_version"] == 1
    )
    progress_keys = {row["key"] for row in state.to_dict()["form_progress"]["fields"]}
    assert progress_keys.isdisjoint(
        {
            "profile.household_responsibilities",
            "profile.housing_status",
            "profile.off_ledger_assets",
        }
    )
    with pytest.raises(InvalidStageDraftError):
        await service.review_stage(
            "user-1",
            OnboardingStep.PROFILE,
            state.stage(OnboardingStep.PROFILE).version,
        )


@pytest.mark.asyncio
async def test_legacy_session_without_input_version_continues_with_neutral_values() -> (
    None
):
    repository = InMemoryOnboardingRepository()
    service = OnboardingService(repository=repository)
    owner = "legacy-user"
    await service.start(owner)
    stored = repository._states[owner]
    stored.stage(OnboardingStep.BASELINE).status = OnboardingStageStatus.REVIEWED
    stored.stage(OnboardingStep.PROFILE).status = OnboardingStageStatus.DRAFT
    stored.stage(OnboardingStep.PROFILE).draft = {}
    stored.current_step = OnboardingStep.PROFILE
    state = await service.replace_stage_draft(
        owner,
        OnboardingStep.PROFILE,
        {
            "age_band": "25_34",
            "employment_status": "employed",
            "risk_posture": "balanced",
            "primary_financial_goal": "Build an emergency fund",
        },
        0,
    )
    state = (
        await service.review_stage(
            owner,
            OnboardingStep.PROFILE,
            state.stage(OnboardingStep.PROFILE).version,
        )
    ).state
    state = await service.replace_stage_draft(
        owner,
        OnboardingStep.ACCOUNTS,
        {
            "cash_accounts": [
                {
                    "draft_id": "cash-main",
                    "name": "Main account",
                    "subtype": "checking",
                    "currency_code": "USD",
                    "balance": 1000,
                }
            ],
            "has_credit_cards": False,
            "credit_cards": [],
            "installments": [],
        },
        state.stage(OnboardingStep.ACCOUNTS).version,
    )
    state = (
        await service.review_stage(
            owner,
            OnboardingStep.ACCOUNTS,
            state.stage(OnboardingStep.ACCOUNTS).version,
        )
    ).state
    semantic_ids = {
        row["semantic_id"]
        for row in state.stage(OnboardingStep.CATEGORIES).draft["categories"]
    }

    assert (
        "recommendation_inputs_version" not in state.stage(OnboardingStep.PROFILE).draft
    )
    assert "expense.housing.contribution" in semantic_ids
    assert len(semantic_ids) == 13


async def _service_after_accounts_review() -> tuple[OnboardingService, OnboardingState]:
    service = OnboardingService(repository=InMemoryOnboardingRepository())
    owner = "user-1"
    await service.start(owner)
    baseline = {
        "reporting_currency": "USD",
        "preferred_name": "Alex",
        "average_monthly_take_home_income": 5000,
        "average_monthly_all_in_expenses": 3500,
        "income_stability": "stable",
        "expense_tag_percentages": {
            "Fixed Expenses": 50,
            "Daily Expenses": 40,
            "Unexpected Expenses": 10,
        },
    }
    state = await service.replace_stage_draft(
        owner, OnboardingStep.BASELINE, baseline, 0
    )
    state = (
        await service.review_stage(
            owner,
            OnboardingStep.BASELINE,
            state.stage(OnboardingStep.BASELINE).version,
        )
    ).state
    profile = {
        "age_band": "25_34",
        "employment_status": "employed",
        "risk_posture": "balanced",
        "primary_financial_goal": "Build an emergency fund",
        "recommendation_inputs_version": 1,
        "household_responsibilities": [],
        "housing_status": "rent",
        "off_ledger_assets": [],
    }
    state = await service.replace_stage_draft(
        owner,
        OnboardingStep.PROFILE,
        profile,
        state.stage(OnboardingStep.PROFILE).version,
    )
    state = (
        await service.review_stage(
            owner,
            OnboardingStep.PROFILE,
            state.stage(OnboardingStep.PROFILE).version,
        )
    ).state
    accounts = {
        "cash_accounts": [
            {
                "draft_id": "cash-usd",
                "name": "USD account",
                "subtype": "checking",
                "currency_code": "USD",
                "balance": 1000,
            },
            {
                "draft_id": "cash-hkd",
                "name": "HKD account",
                "subtype": "savings",
                "currency_code": "HKD",
                "balance": 2000,
            },
        ],
        "has_credit_cards": False,
        "credit_cards": [],
        "installments": [],
    }
    state = await service.replace_stage_draft(
        owner,
        OnboardingStep.ACCOUNTS,
        accounts,
        state.stage(OnboardingStep.ACCOUNTS).version,
    )

    state = (
        await service.review_stage(
            owner,
            OnboardingStep.ACCOUNTS,
            state.stage(OnboardingStep.ACCOUNTS).version,
        )
    ).state
    return service, state


@pytest.mark.asyncio
async def test_accounts_review_initializes_categories_from_reviewed_facts() -> None:
    _service, state = await _service_after_accounts_review()
    rows = state.stage(OnboardingStep.CATEGORIES).draft["categories"]
    semantic_ids = {row["semantic_id"] for row in rows}

    assert len(rows) == 14
    assert "expense.housing.rent" in semantic_ids
    assert "expense.bank_financial_fees" in semantic_ids


@pytest.mark.asyncio
async def test_reentering_categories_does_not_overwrite_user_edits() -> None:
    service, state = await _service_after_accounts_review()
    owner = "user-1"
    category_stage = state.stage(OnboardingStep.CATEGORIES)
    edited_categories = {
        **category_stage.draft,
        "categories": [
            {**row, "name": "My housing"}
            if row["semantic_id"] == "expense.housing"
            else row
            for row in category_stage.draft["categories"]
        ],
    }
    state = await service.replace_stage_draft(
        owner,
        OnboardingStep.CATEGORIES,
        edited_categories,
        category_stage.version,
    )
    state = (
        await service.review_stage(
            owner,
            OnboardingStep.CATEGORIES,
            state.stage(OnboardingStep.CATEGORIES).version,
        )
    ).state
    state = (
        await service.review_stage(
            owner,
            OnboardingStep.BUDGET,
            state.stage(OnboardingStep.BUDGET).version,
        )
    ).state
    account_stage = state.stage(OnboardingStep.ACCOUNTS)
    state = await service.replace_stage_draft(
        owner,
        OnboardingStep.ACCOUNTS,
        account_stage.draft,
        account_stage.version,
    )
    state = (
        await service.review_stage(
            owner,
            OnboardingStep.ACCOUNTS,
            state.stage(OnboardingStep.ACCOUNTS).version,
        )
    ).state
    housing = next(
        row
        for row in state.stage(OnboardingStep.CATEGORIES).draft["categories"]
        if row["semantic_id"] == "expense.housing"
    )

    assert housing["name"] == "My housing"


def test_budget_uses_semantic_weights_and_only_current_expense_leaves() -> None:
    categories = recommended_categories_draft(
        profile_draft={
            "employment_status": "self_employed",
            "household_responsibilities": [],
            "housing_status": "own_with_mortgage",
            "off_ledger_assets": ["business_ownership"],
            "recommendation_inputs_version": 1,
        },
        accounts_draft={},
        locale="zh-Hant",
    )
    categories["categories"] = [
        row
        for row in categories["categories"]
        if row["semantic_id"] != "expense.food.dining_out"
    ]

    allocations = suggested_category_allocations(
        ordinary_expense_budget=100,
        categories_draft=categories,
    )
    amounts_by_draft_id = {
        row["category_draft_id"]: row["amount"] for row in allocations
    }
    rows_by_semantic_id = {row["semantic_id"]: row for row in categories["categories"]}
    parent_ids = {
        row["parent_draft_id"]
        for row in categories["categories"]
        if row.get("parent_draft_id")
    }
    expected_leaf_ids = {
        row["draft_id"]
        for row in categories["categories"]
        if row["category_type"] == "expense" and row["draft_id"] not in parent_ids
    }
    housing_total = sum(
        amounts_by_draft_id[rows_by_semantic_id[semantic_id]["draft_id"]]
        for semantic_id in (
            "expense.housing.mortgage_property_charges",
            "expense.housing.utilities",
            "expense.housing.home_maintenance",
        )
    )
    food_total = amounts_by_draft_id[
        rows_by_semantic_id["expense.food.groceries"]["draft_id"]
    ]
    work_amounts = [
        amounts_by_draft_id[rows_by_semantic_id[semantic_id]["draft_id"]]
        for semantic_id in (
            "expense.work_taxes.business_costs",
            "expense.work_taxes.taxes_professional_fees",
        )
    ]

    assert set(amounts_by_draft_id) == expected_leaf_ids
    assert "category-expense-food-dining_out" not in amounts_by_draft_id
    assert housing_total > food_total * 2
    assert abs(work_amounts[0] - work_amounts[1]) <= 0.01
    assert sum(amounts_by_draft_id.values()) == 100
