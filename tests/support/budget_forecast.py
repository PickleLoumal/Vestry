"""Synthetic forecast inputs for native budget protocol tests."""

import calendar
from datetime import date
from decimal import Decimal

from vestry.ledger.budget_forecast import budget_scope_forecast


def scope_forecast(*, month: str, day: int, allocated=0, spent=0):
    start = date.fromisoformat(month + "-01")
    return budget_scope_forecast(
        period_start=start,
        period_end=start.replace(day=calendar.monthrange(start.year, start.month)[1]),
        as_of_date=start.replace(day=day),
        allocated=Decimal(str(allocated)),
        currency="HKD",
        components=[
            {
                "daily_spend": [Decimal(str(spent))] + [Decimal(0)] * (day - 1),
                "daily_recurring_spend": [Decimal(0)] * day,
                "history": [],
                "commitments": [],
            }
        ],
    )
