"""Canonical forecast path and crossing date for every budget scope."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

from vestry.ledger.currencies import quantize_currency_amount


def budget_plan_progress(
    *,
    period_start: date,
    period_end: date,
    as_of_date: date,
    budget: Decimal,
    spent: Decimal,
    daily_spend: Sequence[Decimal] | None,
    projected_amount: Decimal | None,
    currency: str,
    commitments: Sequence[dict[str, Any]] = (),
    variable_path: Sequence[Decimal] | None = None,
) -> dict[str, Any]:
    """Render the selected forecast and derive its single crossing date.

    Actuals include every expense in the total's scope, including uncategorized
    and fixed spending. Missing dates make daily detail unavailable, not zero.
    """
    days = (period_end - period_start).days + 1
    observed = max(0, min(days, (as_of_date - period_start).days + 1))
    valid = (
        daily_spend is not None
        and len(daily_spend) == observed
        and sum(daily_spend, Decimal(0)) == spent
    )
    daily: list[Decimal] | None = [] if valid else None
    cumulative: list[Decimal] | None = [] if valid else None
    running = previous = Decimal(0)
    crossing = None
    for day, amount in enumerate(daily_spend if valid else (), 1):
        running += amount
        rounded = quantize_currency_amount(running, currency)
        daily.append(rounded - previous)
        cumulative.append(rounded)
        if budget > 0 and running >= budget and running - amount < budget:
            crossing = float(day)
        previous = rounded

    projected: list[Decimal] = []
    if observed > 0 and observed < days and projected_amount is not None:
        # Rounding the anchor can hide a crossing just above actual spend.
        previous = spent
        endpoint = Decimal(str(projected_amount))
        pending = sum((item["amount"] for item in commitments), Decimal(0))
        variable_end = Decimal(str(variable_path[-1])) if variable_path else Decimal(0)
        rate = (endpoint - previous - pending - variable_end) / (days - observed)
        running = previous
        pending_to_date = Decimal(0)
        for step in range(1, days - observed + 1):
            day = as_of_date + timedelta(days=step)
            due = sum(
                (
                    item["amount"]
                    for item in commitments
                    if max(item["due_date"], as_of_date + timedelta(days=1)) == day
                ),
                Decimal(0),
            )
            pending_to_date += due
            variable = (
                Decimal(str(variable_path[step - 1])) if variable_path else Decimal(0)
            )
            following = previous + rate * step + pending_to_date + variable
            projected.append(quantize_currency_amount(following, currency))
            if budget > 0 and running < budget <= following:
                crossing = (
                    observed + step
                    if due
                    else observed
                    + step
                    - 1
                    + float((budget - running) / (following - running))
                )
            running = following
    if spent < budget and (not projected or projected[-1] < budget):
        crossing = None
    return {
        "observed_day_count": observed,
        "daily_spend": daily,
        "cumulative_spend": cumulative,
        "projected_cumulative_spend": projected,
        "exhaustion_day": crossing,
        "exhaustion_date": (
            (
                period_start
                + timedelta(
                    days=int(
                        Decimal(str(crossing)).to_integral_value(rounding=ROUND_CEILING)
                    )
                    - 1
                )
            ).isoformat()
            if crossing is not None
            else None
        ),
    }
