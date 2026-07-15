"""Deterministic onboarding budget suggestions with cent-exact closure."""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal
from typing import Any

NEUTRAL_ROOT_WEIGHT = Decimal("5")

ROOT_WEIGHTS_BY_SEMANTIC_ID: dict[str, Decimal] = {
    "expense.housing": Decimal("35"),
    "expense.food": Decimal("15"),
    "expense.transport": Decimal("10"),
    "expense.health_wellbeing": Decimal("5"),
    "expense.health_protection": NEUTRAL_ROOT_WEIGHT,
    "expense.lifestyle": Decimal("10"),
    "expense.household_care": NEUTRAL_ROOT_WEIGHT,
    "expense.education_development": NEUTRAL_ROOT_WEIGHT,
    "expense.work_taxes": NEUTRAL_ROOT_WEIGHT,
    "expense.property_costs": NEUTRAL_ROOT_WEIGHT,
    "expense.bank_financial_fees": NEUTRAL_ROOT_WEIGHT,
    "expense.other": Decimal("10"),
}

CHILD_WEIGHTS_BY_SEMANTIC_ID: dict[str, Decimal] = {
    "expense.housing.contribution": Decimal("80"),
    "expense.housing.rent": Decimal("80"),
    "expense.housing.mortgage_property_charges": Decimal("80"),
    "expense.housing.property_charges": Decimal("80"),
    "expense.housing.utilities": Decimal("15"),
    "expense.housing.home_maintenance": Decimal("5"),
    "expense.food.groceries": Decimal("65"),
    "expense.food.dining_out": Decimal("35"),
}


def _semantic_id(row: dict[str, Any]) -> str:
    return str(row.get("semantic_id") or row["draft_id"])


def _allocate(total: Decimal, rows: list[tuple[str, Decimal]]) -> dict[str, Decimal]:
    total_cents = int((total * 100).quantize(Decimal("1")))
    weight_sum = sum((weight for _, weight in rows), Decimal("0"))
    raw = [Decimal(total_cents) * weight / weight_sum for _, weight in rows]
    cents = [int(value.to_integral_value(rounding=ROUND_DOWN)) for value in raw]
    remainder = total_cents - sum(cents)
    order = sorted(
        range(len(rows)),
        key=lambda index: raw[index] - cents[index],
        reverse=True,
    )
    for index in order[:remainder]:
        cents[index] += 1
    return {
        row_id: Decimal(cents[index]) / 100 for index, (row_id, _) in enumerate(rows)
    }


def suggested_category_allocations(
    *,
    ordinary_expense_budget: float,
    categories_draft: dict[str, Any],
) -> list[dict[str, Any]]:
    """Allocate roots or leaves using the approved onboarding templates."""
    total = Decimal(str(ordinary_expense_budget)).quantize(Decimal("0.01"))
    rows = list(categories_draft.get("categories") or [])
    expense_rows = [row for row in rows if row.get("category_type") == "expense"]
    roots = [row for row in expense_rows if row.get("parent_draft_id") is None]
    weighted_roots = [
        (
            str(row["draft_id"]),
            ROOT_WEIGHTS_BY_SEMANTIC_ID.get(
                _semantic_id(row),
                NEUTRAL_ROOT_WEIGHT,
            ),
        )
        for row in roots
    ]
    root_amounts = _allocate(total, weighted_roots)
    if categories_draft.get("hierarchy_mode", "multi") == "single":
        return [
            {"category_draft_id": root_id, "amount": float(amount)}
            for root_id, amount in root_amounts.items()
        ]

    result: list[dict[str, Any]] = []
    for root in roots:
        root_id = str(root["draft_id"])
        children = [
            row for row in expense_rows if row.get("parent_draft_id") == root_id
        ]
        if not children:
            result.append(
                {"category_draft_id": root_id, "amount": float(root_amounts[root_id])}
            )
            continue
        weights = [
            (
                str(row["draft_id"]),
                CHILD_WEIGHTS_BY_SEMANTIC_ID.get(
                    _semantic_id(row),
                    Decimal("1"),
                ),
            )
            for row in children
        ]
        child_amounts = _allocate(root_amounts[root_id], weights)
        result.extend(
            {"category_draft_id": child_id, "amount": float(amount)}
            for child_id, amount in child_amounts.items()
        )
    return result


def suggested_tag_allocations(
    *,
    ordinary_expense_budget: float,
    expense_tag_percentages: dict[str, float],
) -> list[dict[str, Any]]:
    total = Decimal(str(ordinary_expense_budget)).quantize(Decimal("0.01"))
    rows = [
        (tag, Decimal(str(expense_tag_percentages[tag])))
        for tag in ("Fixed Expenses", "Daily Expenses", "Unexpected Expenses")
    ]
    amounts = _allocate(total, rows)
    return [{"tag": tag, "amount": float(amounts[tag])} for tag, _ in rows]
