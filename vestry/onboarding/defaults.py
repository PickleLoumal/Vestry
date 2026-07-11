"""Stable product-owned drafts used when entering later onboarding stages."""

from __future__ import annotations

from datetime import date
from typing import Any

from vestry.onboarding.models import OnboardingState, OnboardingStep


def starter_categories_draft() -> dict[str, Any]:
    """Return a fresh hierarchical starter taxonomy with stable draft IDs."""
    roots: tuple[tuple[str, str, str, tuple[tuple[str, str], ...]], ...] = (
        (
            "expense-housing",
            "Housing",
            "expense",
            (("rent-mortgage", "Rent & mortgage"), ("utilities", "Utilities")),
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
                ("fuel", "Fuel"),
                ("ride-hailing", "Ride hailing"),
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
            (("entertainment", "Entertainment"), ("shopping", "Shopping")),
        ),
        (
            "expense-family",
            "Family",
            "expense",
            (("childcare", "Childcare"), ("family-support", "Family support")),
        ),
        (
            "expense-financial-obligations",
            "Financial obligations",
            "expense",
            (("debt-payments", "Debt payments"), ("fees", "Fees")),
        ),
        (
            "expense-travel",
            "Travel",
            "expense",
            (("flights", "Flights"), ("accommodation", "Accommodation")),
        ),
        ("expense-other", "Other expense", "expense", ()),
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
    return {"categories": rows}


def default_draft_for_next_step(step: OnboardingStep) -> dict[str, Any]:
    if step == OnboardingStep.CATEGORIES:
        return starter_categories_draft()
    return {}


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
