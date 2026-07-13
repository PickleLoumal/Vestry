"""Stable product-owned drafts used when entering later onboarding stages."""

from __future__ import annotations

from datetime import date
from typing import Any

from vestry.onboarding.budgeting import (
    suggested_category_allocations,
    suggested_tag_allocations,
)
from vestry.onboarding.drafts import validate_stage_draft
from vestry.onboarding.models import OnboardingState, OnboardingStep


def starter_categories_draft() -> dict[str, Any]:
    """Return a fresh hierarchical starter taxonomy with stable draft IDs."""
    roots: tuple[tuple[str, str, str, tuple[tuple[str, str], ...]], ...] = (
        (
            "expense-housing",
            "Housing",
            "expense",
            (
                ("rent-housing-payment", "Rent / housing payment"),
                ("utilities", "Utilities"),
                ("home-maintenance", "Home maintenance"),
            ),
        ),
        (
            "expense-food",
            "Food",
            "expense",
            (("groceries", "Groceries"), ("dining-out", "Dining out")),
        ),
        (
            "expense-transport",
            "Transport",
            "expense",
            (
                ("public-transport", "Public transport"),
                ("ride-hailing", "Ride hailing"),
                ("fuel-parking", "Fuel & parking"),
            ),
        ),
        (
            "expense-health",
            "Health",
            "expense",
            (("medical", "Medical"), ("health-insurance", "Health insurance")),
        ),
        (
            "expense-lifestyle",
            "Lifestyle",
            "expense",
            (
                ("shopping", "Shopping"),
                ("entertainment", "Entertainment"),
                ("subscriptions", "Subscriptions"),
                ("personal-care", "Personal care"),
            ),
        ),
        (
            "expense-family",
            "Family",
            "expense",
            (
                ("childcare-education", "Childcare & education"),
                ("family-support", "Family support"),
                ("pets", "Pets"),
            ),
        ),
        (
            "expense-travel",
            "Travel",
            "expense",
            (
                ("flights-transport", "Flights / transport"),
                ("accommodation", "Accommodation"),
                ("in-trip-spending", "In-trip spending"),
            ),
        ),
        (
            "expense-other",
            "Other",
            "expense",
            (
                ("taxes-government-fees", "Taxes & government fees"),
                ("gifts-donations", "Gifts & donations"),
                ("uncategorized", "Uncategorized"),
            ),
        ),
        (
            "income-employment",
            "Employment",
            "income",
            (("salary", "Salary"), ("bonus", "Bonus")),
        ),
        (
            "income-business",
            "Business",
            "income",
            (("business-revenue", "Business revenue"), ("freelance", "Freelance")),
        ),
        (
            "income-investment",
            "Investment",
            "income",
            (("dividends", "Dividends"), ("interest", "Interest")),
        ),
        ("income-other", "Other income", "income", ()),
    )
    rows: list[dict[str, Any]] = []
    for root_id, root_name, category_type, children in roots:
        rows.append(
            {
                "draft_id": root_id,
                "name": root_name,
                "category_type": category_type,
            }
        )
        for child_suffix, child_name in children:
            rows.append(
                {
                    "draft_id": f"{root_id}-{child_suffix}",
                    "name": child_name,
                    "category_type": category_type,
                    "parent_draft_id": root_id,
                }
            )
    return {"hierarchy_mode": "multi", "categories": rows}


def default_draft_for_next_step(step: OnboardingStep) -> dict[str, Any]:
    if step == OnboardingStep.CATEGORIES:
        return starter_categories_draft()
    return {}


def budget_draft_from_reviewed_stages(
    state: OnboardingState,
    categories_draft: dict[str, Any],
) -> dict[str, Any]:
    """Build the first complete budget suggestion from reviewed upstream facts.

    The model should never have to reconstruct every active category ID or perform
    cent reconciliation.  The suggestion remains a reversible draft for the user to
    review and edit; this function does not write a formal budget.
    """

    baseline = validate_stage_draft(
        OnboardingStep.BASELINE,
        state.stage(OnboardingStep.BASELINE).draft,
    )
    accounts = validate_stage_draft(
        OnboardingStep.ACCOUNTS,
        state.stage(OnboardingStep.ACCOUNTS).draft,
    )
    installment_monthly = sum(
        float(row["installment_amount"])
        for row in accounts.get("installments") or []
    )
    income = float(baseline["average_monthly_take_home_income"])
    all_in_expenses = float(baseline["average_monthly_all_in_expenses"])
    ordinary_expense_budget = round(max(all_in_expenses - installment_monthly, 0), 2)
    planned_monthly_savings = round(max(income - all_in_expenses, 0), 2)
    return {
        "month": date.today().strftime("%Y-%m"),
        "currency": str(baseline["reporting_currency"]).upper(),
        "planned_monthly_savings": planned_monthly_savings,
        "ordinary_expense_budget": ordinary_expense_budget,
        "category_allocations": suggested_category_allocations(
            ordinary_expense_budget=ordinary_expense_budget,
            categories_draft=categories_draft,
        ),
        "tag_allocations": suggested_tag_allocations(
            ordinary_expense_budget=ordinary_expense_budget,
            expense_tag_percentages=dict(baseline["expense_tag_percentages"]),
        ),
        "negative_cash_flow_confirmed": False,
    }


def budget_draft_from_confirmed_categories(
    state: OnboardingState,
    confirmed_categories_draft: dict[str, Any],
) -> dict[str, Any]:
    accounts_draft = state.stage(OnboardingStep.ACCOUNTS).draft
    currency = str(accounts_draft.get("reporting_currency") or "HKD").upper()
    allocations = [
        {"category_id": str(row["entity_id"]), "amount": 0}
        for row in confirmed_categories_draft.get("categories", [])
        if row.get("category_type") == "expense"
        and row.get("parent_draft_id") is None
        and row.get("entity_id")
    ]
    return {
        "month": date.today().strftime("%Y-%m"),
        "scope": "from_month",
        "currency": currency,
        "allocations": allocations,
        "tag_allocations": [
            {"tag": "Fixed Expenses", "amount": 0},
            {"tag": "Daily Expenses", "amount": 0},
            {"tag": "Unexpected Expenses", "amount": 0},
        ],
    }
