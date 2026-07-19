"""Resolve onboarding estimates into real complete-month financial history."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import text

from vestry.ledger.db import session_scope
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.ledger.business_date import ledger_business_date

CANONICAL_TAGS = (
    "Fixed Expenses",
    "Daily Expenses",
    "Unexpected Expenses",
)


def blend_financial_baseline(
    *,
    baseline: dict[str, Any],
    cash_flow: list[dict[str, Any]],
    tagged_cash_flow: dict[str, list[dict[str, Any]]] | None = None,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Blend only complete natural months after the baseline was confirmed."""
    today = as_of or ledger_business_date()
    current_period = today.strftime("%Y-%m")
    confirmed = baseline.get("confirmed_at")
    if isinstance(confirmed, str):
        confirmed = datetime.fromisoformat(confirmed.replace("Z", "+00:00"))
    if not isinstance(confirmed, datetime):
        confirmed = datetime.now(UTC)
    confirmed_period = confirmed.strftime("%Y-%m")
    eligible = sorted(
        (
            row
            for row in cash_flow
            if confirmed_period < str(row.get("period") or "") < current_period
        ),
        key=lambda row: str(row["period"]),
    )[-3:]
    count = len(eligible)
    actual_weight = min(count, 3) / 3
    estimate_weight = 1 - actual_weight

    estimate_income = float(baseline["average_monthly_take_home_income"])
    estimate_expense = float(baseline["average_monthly_all_in_expenses"])
    actual_income = (
        sum(float(row.get("income") or 0) for row in eligible) / count
        if count
        else estimate_income
    )
    actual_expense = (
        sum(float(row.get("expense") or 0) for row in eligible) / count
        if count
        else estimate_expense
    )

    estimate_tags = baseline["expense_tag_percentages"]
    actual_tags = dict(estimate_tags)
    tagged_cash_flow = tagged_cash_flow or {}
    if count and tagged_cash_flow:
        expense_by_tag = {
            tag: sum(
                float(row.get("expense") or 0)
                for row in tagged_cash_flow.get(tag, [])
                if str(row.get("period") or "")
                in {str(item["period"]) for item in eligible}
            )
            for tag in CANONICAL_TAGS
        }
        tagged_total = sum(expense_by_tag.values())
        if tagged_total > 0:
            actual_tags = {
                tag: expense_by_tag[tag] / tagged_total * 100 for tag in CANONICAL_TAGS
            }

    source = "user_estimate" if count == 0 else "mixed_value"
    if count >= 3:
        source = "real_history"
    return {
        "monthly_income": round(
            actual_income * actual_weight + estimate_income * estimate_weight,
            2,
        ),
        "monthly_expense": round(
            actual_expense * actual_weight + estimate_expense * estimate_weight,
            2,
        ),
        "expense_tag_percentages": {
            tag: round(
                float(actual_tags[tag]) * actual_weight
                + float(estimate_tags[tag]) * estimate_weight,
                4,
            )
            for tag in CANONICAL_TAGS
        },
        "complete_month_count": count,
        "source": source,
        "periods": [str(row["period"]) for row in eligible],
    }


class FinancialBaselineResolver:
    async def resolve(
        self,
        *,
        owner_user_id: str | None,
        cash_flow: list[dict[str, Any]],
        tagged_cash_flow: dict[str, list[dict[str, Any]]] | None = None,
        as_of: date | None = None,
    ) -> dict[str, Any] | None:
        if not owner_user_id:
            return None
        with ledger_owner_scope(owner_user_id):
            async with session_scope() as session:
                row = (
                    (
                        await session.execute(
                            text(
                                """
                            SELECT average_monthly_take_home_income,
                                   average_monthly_all_in_expenses,
                                   expense_tag_percentages, confirmed_at
                            FROM user_financial_baselines
                            WHERE owner_user_id = :owner_user_id
                            """
                            ),
                            {"owner_user_id": owner_user_id},
                        )
                    )
                    .mappings()
                    .first()
                )
        if row is None:
            return None
        return blend_financial_baseline(
            baseline=dict(row),
            cash_flow=cash_flow,
            tagged_cash_flow=tagged_cash_flow,
            as_of=as_of,
        )
