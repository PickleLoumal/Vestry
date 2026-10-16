"""Daily geometry for the total plan, anchored to its existing pace projection."""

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
    projected_amount: float | None,
    currency: str,
) -> dict[str, Any]:
    """Interpolate the published estimate; do not introduce a second estimator.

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
    daily: list[float] | None = [] if valid else None
    cumulative: list[float] | None = [] if valid else None
    running = previous = Decimal(0)
    crossing = None
    for day, amount in enumerate(daily_spend if valid else (), 1):
        running += amount
        rounded = quantize_currency_amount(running, currency)
        daily.append(float(rounded - previous))
        cumulative.append(float(rounded))
        if budget > 0 and running >= budget and running - amount < budget:
            crossing = float(day)
        previous = rounded

    projected: list[float] = []
    if valid and observed > 0 and observed < days and projected_amount is not None:
        endpoint = Decimal(str(projected_amount))
        rate = (endpoint - previous) / (days - observed)
        projected = [
            float(quantize_currency_amount(previous + rate * step, currency))
            for step in range(1, days - observed + 1)
        ]
        if budget > spent and rate > 0 and endpoint >= budget:
            crossing = observed + float((budget - previous) / rate)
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
