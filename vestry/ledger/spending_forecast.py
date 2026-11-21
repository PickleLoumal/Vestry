"""Dated spending projections and bottom-up aggregation, shared by every client.

Predict disjoint category/tag groups before summing them. Marginal medians are
not additive; aggregate forecasts therefore never take another median. Known
recurring occurrences replace their historical amounts, rather than being added
to a baseline that already contains them. Budget limits are not predictor inputs.
"""

from __future__ import annotations

import calendar
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from vestry.ledger.currencies import quantize_currency_amount

HISTORY_MONTHS = 6
MIN_HISTORY_MONTHS = 3
MIN_RISK_MONTHS = 5
ZERO = Decimal(0)


@dataclass(frozen=True)
class SpendingHistoryMonth:
    month_start: date
    daily_total_spend: tuple[Decimal, ...]
    daily_fixed_spend: tuple[Decimal, ...]
    categories: dict[str, SpendingHistoryMonth] = field(default_factory=dict)
    tags: dict[str, SpendingHistoryMonth] = field(default_factory=dict)
    groups: dict[str, SpendingHistoryMonth] = field(default_factory=dict)

    def __post_init__(self):
        if not self.daily_total_spend or len(self.daily_total_spend) != len(
            self.daily_fixed_spend
        ):
            raise ValueError("Historical spending requires equal nonempty daily series")

    @property
    def total_spend(self):
        return sum(self.daily_total_spend, ZERO)

    @property
    def daily_variable_spend(self):
        return tuple(
            a - b
            for a, b in zip(self.daily_total_spend, self.daily_fixed_spend, strict=True)
        )


def shift_month(day: date, offset: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def cumulative_at(values: Sequence[Decimal], fraction: Decimal) -> Decimal:
    scaled = max(ZERO, min(Decimal(1), fraction)) * len(values)
    completed = int(scaled)
    return sum(values[:completed], ZERO) + (
        values[completed] * (scaled - completed) if completed < len(values) else ZERO
    )


def weighted_quantile(
    values: Sequence[Decimal], weights: Sequence[Decimal], q: Decimal
) -> Decimal:
    pairs = sorted(zip(values, weights, strict=True))
    threshold = sum(weights, ZERO) * q
    running = ZERO
    for value, weight in pairs:
        running += weight
        if running >= threshold:
            return value
    return pairs[-1][0]


def rounded_daily(values: Sequence[Decimal], currency: str) -> tuple[Decimal, ...]:
    running = previous = ZERO
    result = []
    for value in values:
        running += value
        rounded = quantize_currency_amount(running, currency)
        result.append(rounded - previous)
        previous = rounded
    return tuple(result)


@dataclass(frozen=True)
class SpendingProjection:
    daily_actual: tuple[Decimal, ...] | None
    daily_future: tuple[Decimal, ...] | None
    scheduled: Decimal | None
    daily_rate: Decimal | None
    history_totals: tuple[Decimal, ...]
    history_weights: tuple[Decimal, ...]
    method: str
    unavailable_reason: str | None = None
    undated_spend: Decimal | None = None

    @property
    def spent(self):
        return (
            sum(self.daily_actual, ZERO)
            if self.daily_actual is not None
            else self.undated_spend
        )

    @property
    def remaining(self):
        return sum(self.daily_future, ZERO) if self.daily_future is not None else None

    @property
    def total(self):
        return (
            self.spent + self.remaining
            if self.spent is not None and self.remaining is not None
            else None
        )


def project_spending(
    *,
    period_start: date,
    period_end: date,
    as_of: date,
    currency: str,
    daily_spend: Sequence[Decimal] | None,
    daily_recurring_spend: Sequence[Decimal],
    history: Sequence[SpendingHistoryMonth],
    commitments: Sequence[dict] | None,
    undated_spend: Decimal | None = None,
) -> SpendingProjection:
    days = (period_end - period_start).days + 1
    observed = max(0, min(days, (as_of - period_start).days + 1))
    complete = max(0, observed - 1) if as_of <= period_end else observed
    actual = tuple(daily_spend) if daily_spend is not None else None
    if actual is not None and len(actual) != observed:
        raise ValueError("Actual spending must match the observed calendar period")
    if len(daily_recurring_spend) != observed:
        raise ValueError("Recurring actuals must match the observed calendar period")
    scheduled = (
        None if commitments is None else sum((x["amount"] for x in commitments), ZERO)
    )
    rate = (
        max(
            ZERO,
            sum(
                (daily_spend[i] - daily_recurring_spend[i] for i in range(complete)),
                ZERO,
            )
            / complete,
        )
        if actual is not None and complete
        else None
    )
    history = sorted(
        (h for h in history if h.month_start < as_of.replace(day=1)),
        key=lambda h: h.month_start,
    )
    weights = tuple(
        Decimal(
            str(
                math.exp(
                    -(
                        (as_of.year - h.month_start.year) * 12
                        + as_of.month
                        - h.month_start.month
                    )
                    / 3
                )
            )
        )
        for h in history
    )
    if as_of > period_end:
        return SpendingProjection(
            actual,
            (ZERO,) * days,
            ZERO,
            rate,
            (),
            (),
            "actual",
            undated_spend=undated_spend,
        )
    if actual is None:
        return SpendingProjection(
            None,
            None,
            scheduled,
            rate,
            (),
            weights,
            "none",
            "missing_daily_actuals",
            undated_spend=undated_spend,
        )
    if commitments is None:
        return SpendingProjection(
            actual, None, None, rate, (), weights, "none", "missing_schedule_evidence"
        )

    future_days = days - observed
    pending_daily = [ZERO] * days
    pending_start = max(as_of, period_start)
    seen = set()
    for item in commitments:
        if item["occurrence_key"] in seen:
            raise ValueError("Recurring occurrence was supplied more than once")
        seen.add(item["occurrence_key"])
        if not period_start <= item["due_date"] <= period_end:
            raise ValueError("Recurring occurrence is outside the forecast period")
        pending_daily[(max(item["due_date"], pending_start) - period_start).days] += (
            item["amount"]
        )

    if len(history) >= MIN_HISTORY_MONTHS:
        paths = []
        for h in history:
            before = cumulative_at(h.daily_variable_spend, Decimal(observed) / days)
            paths.append(
                [
                    max(
                        ZERO,
                        cumulative_at(
                            h.daily_variable_spend, Decimal(observed + i + 1) / days
                        )
                        - before,
                    )
                    for i in range(future_days)
                ]
            )
        variable_path = [
            weighted_quantile([p[i] for p in paths], weights, Decimal("0.5"))
            for i in range(future_days)
        ]
        samples = tuple(
            sum(actual, ZERO) + scheduled + (p[-1] if p else ZERO) for p in paths
        )
        method = "historical"
    elif rate is not None or not future_days:
        variable_path = [rate * (i + 1) for i in range(future_days)]
        samples = ()
        method = "current_rate"
    else:
        return SpendingProjection(
            actual, None, scheduled, rate, (), weights, "none", "insufficient_history"
        )

    previous = ZERO
    future = pending_daily
    for index, cumulative in enumerate(variable_path, observed):
        future[index] += cumulative - previous
        previous = cumulative
    return SpendingProjection(
        actual,
        rounded_daily(future, currency),
        scheduled,
        rate,
        samples,
        weights,
        method,
    )


def aggregate_spending(projections: Sequence[SpendingProjection]) -> SpendingProjection:
    """Sum disjoint groups without another prediction or loss of actual precision."""
    if not projections:
        raise ValueError("Aggregation requires a calendar-shaped zero group")

    def series(name):
        values = [getattr(p, name) for p in projections]
        if any(value is None for value in values):
            return None
        return tuple(sum(parts, ZERO) for parts in zip(*values, strict=True))

    def amount(name):
        values = [getattr(p, name) for p in projections]
        return None if any(v is None for v in values) else sum(values, ZERO)

    weights = projections[0].history_weights
    if any(p.history_weights != weights for p in projections):
        raise ValueError("Aggregate forecasts require the same historical calendar")
    methods = {p.method for p in projections}
    return SpendingProjection(
        series("daily_actual"),
        series("daily_future"),
        amount("scheduled"),
        amount("daily_rate"),
        series("history_totals")
        if all(p.daily_future is not None for p in projections)
        else (),
        weights,
        next(iter(methods)) if len(methods) == 1 else "mixed",
        next((p.unavailable_reason for p in projections if p.unavailable_reason), None),
        amount("spent"),
    )
