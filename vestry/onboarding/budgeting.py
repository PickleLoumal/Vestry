"""Deterministic onboarding budget suggestions with cent-exact closure."""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal
from typing import Any

ROOT_WEIGHTS: dict[str, Decimal] = {
    "expense-housing": Decimal("35"),
    "expense-food": Decimal("15"),
    "expense-transport": Decimal("10"),
    "expense-health": Decimal("5"),
    "expense-lifestyle": Decimal("10"),
    "expense-family": Decimal("5"),
    "expense-travel": Decimal("10"),
    "expense-other": Decimal("10"),
}

CHILD_WEIGHTS: dict[str, tuple[Decimal, ...]] = {
    "expense-housing": (Decimal("80"), Decimal("15"), Decimal("5")),
    "expense-food": (Decimal("65"), Decimal("35")),
    "expense-transport": (Decimal("40"), Decimal("30"), Decimal("30")),
    "expense-health": (Decimal("50"), Decimal("50")),
    "expense-lifestyle": (Decimal("30"), Decimal("25"), Decimal("20"), Decimal("25")),
    "expense-family": (Decimal("50"), Decimal("30"), Decimal("20")),
    "expense-travel": (Decimal("50"), Decimal("30"), Decimal("20")),
    "expense-other": (Decimal("40"), Decimal("30"), Decimal("30")),
}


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
        (str(row["draft_id"]), ROOT_WEIGHTS.get(str(row["draft_id"]), Decimal("1")))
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
        approved_weights = CHILD_WEIGHTS.get(root_id)
        weights = [
            (
                str(row["draft_id"]),
                approved_weights[index]
                if approved_weights is not None and index < len(approved_weights)
                else Decimal("1"),
            )
            for index, row in enumerate(children)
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
