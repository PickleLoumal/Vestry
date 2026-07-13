from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from vestry.onboarding.baseline_resolver import blend_financial_baseline


@pytest.mark.parametrize(
    ("rows", "expected_income", "expected_expense", "expected_source"),
    [
        ([], 30000, 18000, "user_estimate"),
        (
            [{"period": "2026-05", "income": 33000, "expense": 21000}],
            31000,
            19000,
            "mixed_value",
        ),
        (
            [
                {"period": "2026-04", "income": 33000, "expense": 21000},
                {"period": "2026-05", "income": 36000, "expense": 24000},
            ],
            33000,
            21000,
            "mixed_value",
        ),
        (
            [
                {"period": "2026-03", "income": 30000, "expense": 15000},
                {"period": "2026-04", "income": 33000, "expense": 18000},
                {"period": "2026-05", "income": 36000, "expense": 21000},
            ],
            33000,
            18000,
            "real_history",
        ),
    ],
)
def test_baseline_blends_one_two_and_three_complete_months(
    rows,
    expected_income,
    expected_expense,
    expected_source,
) -> None:
    result = blend_financial_baseline(
        baseline={
            "average_monthly_take_home_income": 30000,
            "average_monthly_all_in_expenses": 18000,
            "expense_tag_percentages": {
                "Fixed Expenses": 50,
                "Daily Expenses": 40,
                "Unexpected Expenses": 10,
            },
            "confirmed_at": datetime(2026, 2, 15, tzinfo=UTC),
        },
        cash_flow=[
            *rows,
            {"period": "2026-06", "income": 999999, "expense": 999999},
        ],
        as_of=date(2026, 6, 20),
    )

    assert result["monthly_income"] == expected_income
    assert result["monthly_expense"] == expected_expense
    assert result["source"] == expected_source
