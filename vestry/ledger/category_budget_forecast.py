"""Calendar-day category forecasts over canonical, reporting-currency expense flows."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

from vestry.ledger.currencies import quantize_currency_amount


def category_budget_forecast(
    *,
    period_start: date,
    period_end: date,
    as_of_date: date,
    allocated: Decimal,
    spent: Decimal,
    daily_spend: Sequence[Decimal] | None,
    currency: str,
    daily_fixed_spend: Sequence[Decimal] | None = None,
    commitments: Sequence[dict[str, Any]] | None = (),
) -> dict[str, Any]:
    """Use complete days for the rate, then add future days to all observed spend.

    Today is included in actuals but excluded from the rate. Estimates begin after
    the as-of day, so we never invent the rest of today's spend. Negative actuals
    are preserved; net refunds cannot produce a negative future spending rate.
    Scheduled obligations are reported separately and never bend the current-rate
    projection. Fixed actuals are excluded from the rate, not from total spend.
    Allocation and expense inputs are already in the same canonical FX scope.
    """
    days = (period_end - period_start).days + 1
    if days <= 0:
        raise ValueError("category forecast requires a nonempty period")
    if not allocated.is_finite() or not spent.is_finite() or allocated < 0:
        raise ValueError(
            "category forecast requires finite amounts and a nonnegative allocation"
        )
    state = (
        "future"
        if as_of_date < period_start
        else "past"
        if as_of_date > period_end
        else "current"
    )
    observed = max(0, min(days, (as_of_date - period_start).days + 1))
    completed = max(0, observed - 1) if state == "current" else observed
    remaining_days = days - observed
    valid_daily = daily_spend is not None and len(daily_spend) == observed
    if valid_daily:
        valid_daily = (
            all(value.is_finite() for value in daily_spend)
            and sum(daily_spend, Decimal(0)) == spent
        )
    daily = list(daily_spend) if valid_daily else None

    def money(value: Decimal | None) -> float | None:
        return (
            None if value is None else float(quantize_currency_amount(value, currency))
        )

    # Publish cumulative balances first and difference them so daily buckets add
    # exactly to the published category total even with fractional FX amounts.
    cumulative: list[float] | None = [] if daily is not None else None
    published_daily: list[float] | None = [] if daily is not None else None
    running = previous = Decimal(0)
    for amount in daily or ():
        running += amount
        rounded = quantize_currency_amount(running, currency)
        cumulative.append(float(rounded))
        published_daily.append(float(rounded - previous))
        previous = rounded

    fixed = (
        list(daily_fixed_spend)
        if daily_fixed_spend is not None
        else [Decimal(0)] * observed
    )
    if len(fixed) != observed or any(not value.is_finite() for value in fixed):
        raise ValueError("fixed daily spend must match the observed period")
    pending = (
        None
        if commitments is None
        else sum((item["amount"] for item in commitments), Decimal(0))
    )
    unique: dict[str, dict[str, Any]] = {}
    for item in commitments or ():
        key = item["occurrence_key"]
        if key in unique:
            if unique[key] != item:
                raise ValueError("conflicting budget commitment identity")
            continue
        if (
            not period_start <= item["due_date"] <= period_end
            or not item["amount"].is_finite()
            or item["amount"] < 0
        ):
            raise ValueError("invalid budget commitment")
        unique[key] = item
    if pending is not None:
        pending = sum((item["amount"] for item in unique.values()), Decimal(0))
    rate = None
    if daily is not None and completed > 0:
        rate = max(
            Decimal(0),
            sum((daily[i] - fixed[i] for i in range(completed)), Decimal(0))
            / Decimal(completed),
        )
    projected = None
    projected_series: list[float] = []
    status = "pending"
    exhaustion_day = None
    exhaustion_date = None
    if allocated <= 0:
        status = "no_budget"
    elif state == "future":
        status = "not_started"
    elif state == "past":
        status = "period_complete"
        projected = spent
    else:
        if rate is not None:
            projected = spent + rate * remaining_days
            projected_series = [
                money(spent + rate * offset) for offset in range(1, remaining_days + 1)
            ]
            status = "within_budget"
        if spent >= allocated:
            status = "budget_reached"
            # Use the last crossing that remains exhausted after any refunds.
            crossing = observed
            running = Decimal(0)
            for index, amount in enumerate(daily or ()):
                before = running
                running += amount
                if before < allocated <= running:
                    crossing = index + 1
            exhaustion_day = Decimal(crossing)
        elif projected is not None and projected >= allocated and rate > 0:
            exhaustion_day = Decimal(observed) + (allocated - spent) / rate
            status = "runs_out"
        if exhaustion_day is not None:
            exhaustion_date = (
                period_start
                + timedelta(
                    days=int(exhaustion_day.to_integral_value(rounding=ROUND_CEILING))
                    - 1
                )
            ).isoformat()

    even_daily = allocated / days if allocated > 0 else None
    return {
        "method": "fixed_adjusted_current_rate",
        "pending_amount": money(pending),
        "committed_amount": money(spent + pending) if pending is not None else None,
        "commitments_available": commitments is not None,
        "fixed_spent_amount": money(sum(fixed, Decimal(0))),
        "commitments": [
            {
                **item,
                "due_date": item["due_date"].isoformat(),
                "amount": money(item["amount"]),
            }
            for item in unique.values()
        ],
        "period_state": state,
        "status": status,
        "observed_day_count": observed,
        "rate_sample_day_count": completed if daily is not None else 0,
        "daily_spend": published_daily,
        "cumulative_spend": cumulative,
        "projected_cumulative_spend": projected_series,
        "daily_rate": money(rate),
        "even_daily_amount": money(even_daily),
        "remaining_daily_amount": money(
            max(Decimal(0), allocated - spent - pending) / remaining_days
        )
        if allocated > 0
        and remaining_days > 0
        and state == "current"
        and pending is not None
        else None,
        "projected_month_end_amount": money(projected),
        "utilization_pct": float(spent / allocated * 100) if allocated > 0 else None,
        "projected_utilization_pct": float(projected / allocated * 100)
        if allocated > 0 and projected is not None
        else None,
        "pace_ratio": float(rate / even_daily)
        if even_daily is not None and rate is not None
        else None,
        "exhaustion_day": float(exhaustion_day) if exhaustion_day is not None else None,
        "exhaustion_date": exhaustion_date,
    }
