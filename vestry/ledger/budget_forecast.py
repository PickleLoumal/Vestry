"""One flat forecast and budget assessment contract, for every spending scope."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from pydantic_core import to_jsonable_python

from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.spending_forecast import (
    HISTORY_MONTHS,
    MIN_RISK_MONTHS,
    SpendingHistoryMonth,
    aggregate_spending,
    project_spending,
    weighted_quantile,
)

ZERO = Decimal(0)


def remaining_daily_budget(*, allocated, spent, remaining_days, currency):
    """Distribute known remaining budget across days including the cutoff day."""
    if spent is None:
        return None
    return quantize_currency_amount(
        (allocated - spent) / remaining_days if remaining_days else ZERO, currency
    )


def budget_scope_forecast(
    *,
    period_start: date,
    period_end: date,
    as_of_date: date,
    allocated: Decimal,
    currency: str,
    components: list[dict[str, Any]],
) -> dict[str, Any]:
    """Predict disjoint components once, sum them, then assess their budget.

    The captured inputs replay this entire calculation, including prediction.
    Allocations affect assessment only, never the expected spending trajectory.
    """
    arguments = to_jsonable_python(dict(locals()))
    projections = [
        project_spending(
            period_start=period_start,
            period_end=period_end,
            as_of=as_of_date,
            currency=currency,
            **component,
        )
        for component in components
    ]
    projection = aggregate_spending(projections)
    return assess_projection(
        projection=projection,
        period_start=period_start,
        period_end=period_end,
        as_of_date=as_of_date,
        allocated=allocated,
        currency=currency,
        calculation={"evaluator_version": "budget-forecast-v2", "arguments": arguments},
    )


def allocation_percentage(value, allocated):
    if value is None or allocated <= 0:
        return None
    return round(float(value / allocated * 100), 2)


def assess_projection(
    *,
    projection,
    period_start,
    period_end,
    as_of_date,
    allocated,
    currency,
    calculation,
):
    days = (period_end - period_start).days + 1
    observed = max(0, min(days, (as_of_date - period_start).days + 1))
    complete = max(0, observed - 1) if as_of_date <= period_end else observed
    future_days = days - observed
    state = (
        "future"
        if as_of_date < period_start
        else "past"
        if as_of_date > period_end
        else "current"
    )

    def money(x):
        return None if x is None else quantize_currency_amount(x, currency)

    spent = projection.spent
    total = projection.total
    expected = allocated * Decimal(complete) / days
    actual_pct, expected_pct = allocation_percentage(spent, allocated), allocation_percentage(expected, allocated)
    delta_pct = (
        None
        if actual_pct is None or expected_pct is None
        else round(actual_pct - expected_pct, 2)
    )
    pace_status = (
        "no_budget"
        if allocated <= 0
        else "future"
        if state == "future"
        else "past"
        if state == "past"
        else "on_pace"
        if delta_pct is None or abs(delta_pct) <= 2
        else "reserve"
        if delta_pct < 0
        else "deficit"
    )
    cumulative = [] if projection.daily_actual is not None else None
    running = ZERO
    crossing = None
    for day, amount in enumerate(projection.daily_actual or (), 1):
        previous = running
        running += amount
        cumulative.append(running)
        if allocated > 0 and previous < allocated <= running:
            crossing = float(day)
    projected_cumulative = [None] * days
    projection_start = max(observed - 1, 0)
    for index, amount in enumerate(projection.daily_future or ()):
        if index < projection_start or state == "past":
            continue
        previous = running
        running += amount
        projected_cumulative[index] = running
        if allocated > 0 and previous < allocated <= running:
            crossing = float(index + 1)
    if total is None or total < allocated:
        crossing = None
    exhaustion_date = (
        (period_start + timedelta(days=int(crossing) - 1)).isoformat()
        if crossing is not None
        else None
    )
    if allocated <= 0:
        outcome = "no_budget"
    elif state == "past":
        outcome = "period_complete"
    elif spent is not None and spent >= allocated:
        outcome = "already_over_budget"
    elif total is None:
        outcome = "unavailable"
    elif crossing is not None:
        outcome = "runs_out_before_month_end"
    else:
        outcome = "lasts_until_month_end"
    samples, weights = projection.history_totals, projection.history_weights
    risk = None
    band = None
    if allocated > 0 and len(samples) >= MIN_RISK_MONTHS and state != "past":
        risk = round(
            float(
                sum(
                    (
                        w
                        for amount, w in zip(samples, weights, strict=True)
                        if amount >= allocated
                    ),
                    ZERO,
                )
                / sum(weights, ZERO)
                * 100
            ),
            2,
        )
        band = (
            "low"
            if risk < 25
            else "watch"
            if risk < 50
            else "high"
            if risk < 75
            else "critical"
        )
    health = (
        "no_budget"
        if allocated <= 0
        else "complete"
        if state == "past"
        else "exhausted"
        if spent is not None and spent >= allocated
        else "unknown"
        if total is None
        else {
            "low": "on_track",
            "watch": "watch",
            "high": "at_risk",
            "critical": "critical",
        }[band]
        if band
        else "at_risk"
        if total >= allocated
        else "on_track"
    )
    remaining_budget = None if spent is None else allocated - spent
    today_spend = (
        projection.daily_actual[-1]
        if state == "current" and projection.daily_actual
        else None
    )
    daily_budget = remaining_daily_budget(
        allocated=allocated,
        spent=spent,
        remaining_days=days - complete,
        currency=currency,
    )
    scheduled = projection.scheduled
    remaining_daily = (
        max(ZERO, remaining_budget - scheduled) / future_days
        if remaining_budget is not None and scheduled is not None and future_days
        else None
    )
    points = []
    for index in range(days):
        actual = (
            cumulative[index] if cumulative is not None and index < observed else None
        )
        projected = (
            projected_cumulative[index]
            if index >= projection_start and projection.daily_future is not None
            else None
        )
        amount = (
            projection.daily_actual[index]
            if projection.daily_actual is not None and index < observed
            else None
        )
        future_amount = (
            projection.daily_future[index]
            if state != "past"
            and projection.daily_future is not None
            and index >= projection_start
            else None
        )
        value = actual if index < observed else projected
        points.append(
            {
                "day": index + 1,
                "date": (period_start + timedelta(days=index)).isoformat(),
                "actual_spend": amount,
                "actual_cumulative_spend": actual,
                "forecast_spend": future_amount,
                "forecast_cumulative_spend": projected,
                "utilization_pct": allocation_percentage(value, allocated),
                "is_over_budget": value is not None
                and allocated > 0
                and value >= allocated,
            }
        )
    return {
        "calculation": calculation,
        "period_day_count": days,
        "has_budget": allocated > 0,
        "budget_exhausted": spent is not None and allocated > 0 and spent >= allocated,
        "actual_ratio": float(spent / allocated)
        if allocated > 0 and spent is not None
        else None,
        "expected_ratio": float(expected / allocated) if allocated > 0 else None,
        "projected_ratio": float(total / allocated)
        if allocated > 0 and total is not None
        else None,
        "observed_daily_average": money(spent / observed)
        if spent is not None and observed
        else None,
        "today_spend": today_spend,
        "today_budget_ratio": float(today_spend / daily_budget)
        if today_spend is not None and daily_budget is not None and daily_budget > 0
        else None,
        "overspend_amount": money(max(ZERO, spent - allocated))
        if spent is not None
        else None,
        "headroom_ratio": float(max(ZERO, remaining_budget) / projection.remaining)
        if remaining_budget is not None and projection.remaining
        else None,
        "pace_ratio": float(projection.daily_rate / (allocated / days))
        if allocated > 0 and projection.daily_rate is not None
        else None,
        "availability": "available" if total is not None else "unavailable",
        "unavailable_reason": projection.unavailable_reason,
        "period_state": state,
        "projection_method": projection.method,
        "pace_status": pace_status,
        "health": health,
        "eta_status": outcome,
        "observed_day_count": observed,
        "rate_sample_day_count": complete,
        "spent": spent,
        "pending_amount": money(scheduled),
        "committed_amount": money(spent + scheduled)
        if spent is not None and scheduled is not None
        else None,
        "commitments_available": scheduled is not None,
        "daily_points": points,
        "daily_rate": money(projection.daily_rate),
        "even_daily_amount": money(allocated / days),
        "daily_budget_amount": daily_budget,
        "remaining_daily_amount": money(remaining_daily),
        "projected_month_end_amount": total,
        "projected_remaining_spend": projection.remaining,
        "projected_utilization_pct": allocation_percentage(total, allocated),
        "actual_pct": actual_pct,
        "expected_amount": money(expected),
        "expected_pct": expected_pct,
        "delta_pct": delta_pct,
        "reserve_amount": money(max(ZERO, expected - spent))
        if spent is not None
        else None,
        "deficit_amount": money(max(ZERO, spent - expected))
        if spent is not None
        else None,
        "remaining_budget_after_forecast": money(max(ZERO, allocated - total))
        if total is not None
        else None,
        "exhaustion_day": crossing,
        "exhaustion_date": exhaustion_date,
        "historical_sample_count": len(weights),
        "historical_window_months": HISTORY_MONTHS,
        "historical_risk_pct": risk,
        "historical_risk_band": band,
        "historical_projected_p25_amount": money(
            weighted_quantile(samples, weights, Decimal(".25"))
        )
        if samples
        else None,
        "historical_projected_p50_amount": money(
            weighted_quantile(samples, weights, Decimal(".5"))
        )
        if samples
        else None,
        "historical_projected_p75_amount": money(
            weighted_quantile(samples, weights, Decimal(".75"))
        )
        if samples
        else None,
        "historical_unavailable_reason": None
        if risk is not None
        else "insufficient_history"
        if state != "past"
        else "period_complete",
    }


def replay_budget_forecast(arguments):
    """Decode the persisted, versioned calculation inputs at the evidence boundary."""
    values = dict(arguments)
    for key in ("period_start", "period_end", "as_of_date"):
        values[key] = date.fromisoformat(values[key])
    values["allocated"] = Decimal(values["allocated"])
    components = []
    for raw in values["components"]:
        component = dict(raw)
        if "undated_spend" in component:
            component["undated_spend"] = Decimal(component["undated_spend"])
        for key in ("daily_spend", "daily_recurring_spend"):
            component[key] = (
                [Decimal(x) for x in component[key]]
                if component[key] is not None
                else None
            )
        component["history"] = [
            SpendingHistoryMonth(
                date.fromisoformat(h["month_start"]),
                tuple(map(Decimal, h["daily_total_spend"])),
                tuple(map(Decimal, h["daily_fixed_spend"])),
            )
            for h in component["history"]
        ]
        if component["commitments"] is not None:
            component["commitments"] = [
                {
                    **x,
                    "due_date": date.fromisoformat(x["due_date"]),
                    "amount": Decimal(x["amount"]),
                }
                for x in component["commitments"]
            ]
        components.append(component)
    values["components"] = components
    return budget_scope_forecast(**values)


FORECAST_OUTPUT_UNITS = {
    **dict.fromkeys(
        (
            "spent",
            "pending_amount",
            "committed_amount",
            "daily_rate",
            "even_daily_amount",
            "daily_budget_amount",
            "remaining_daily_amount",
            "projected_month_end_amount",
            "projected_remaining_spend",
            "expected_amount",
            "reserve_amount",
            "deficit_amount",
            "remaining_budget_after_forecast",
            "historical_projected_p25_amount",
            "historical_projected_p50_amount",
            "historical_projected_p75_amount",
            "today_spend",
            "observed_daily_average",
            "overspend_amount",
        ),
        "currency",
    ),
    **dict.fromkeys(
        (
            "projected_utilization_pct",
            "actual_pct",
            "expected_pct",
            "delta_pct",
            "historical_risk_pct",
        ),
        "percent",
    ),
    **dict.fromkeys(
        (
            "availability",
            "unavailable_reason",
            "period_state",
            "projection_method",
            "pace_status",
            "health",
            "eta_status",
            "historical_risk_band",
            "historical_unavailable_reason",
        ),
        "string",
    ),
    "exhaustion_date": "date",
    "historical_sample_count": "count",
    "historical_window_months": "month",
    "period_day_count": "day",
    **dict.fromkeys(
        (
            "actual_ratio",
            "expected_ratio",
            "projected_ratio",
            "headroom_ratio",
            "pace_ratio",
            "today_budget_ratio",
        ),
        "ratio",
    ),
}


def grouped_budget_forecasts(
    *,
    period_start,
    period_end,
    as_of_date,
    currency,
    daily_groups,
    recurring_groups,
    history,
    commitments,
    category_allocations,
    tag_allocations,
    total_allocation,
    undated_spend_by_group=None,
):
    """One bottom-up forecast across crossed root-category / business-tag groups."""
    import json

    observed = max(
        0,
        min((period_end - period_start).days + 1, (as_of_date - period_start).days + 1),
    )

    def group_key(root, tag):
        return json.dumps([root or "", tag or ""])

    keys = set(daily_groups)
    for h in history:
        keys.update(h.groups)
    pending_groups = {}
    unknown_groups = set()
    for item in commitments or ():
        due = item["due_date"]
        if due is not None and not period_start <= due <= period_end:
            continue
        key = group_key(item.get("category_id"), item.get("business_tag"))
        if item["amount"] is None:
            unknown_groups.add(key)
        else:
            pending_groups.setdefault(key, []).append(item)
        keys.add(key)
    keys.add(group_key(None, None))
    components, projections = {}, {}
    for key in sorted(keys):
        component = {
            "daily_spend": daily_groups.get(key, [ZERO] * observed),
            "daily_recurring_spend": recurring_groups.get(key, [ZERO] * observed),
            "history": [
                h.groups.get(key)
                or SpendingHistoryMonth(
                    h.month_start,
                    tuple(ZERO for _ in h.daily_total_spend),
                    tuple(ZERO for _ in h.daily_total_spend),
                )
                for h in history
            ],
            "commitments": sorted(
                pending_groups.get(key, []),
                key=lambda x: (x["due_date"], x["occurrence_key"]),
            )
            if commitments is not None and key not in unknown_groups
            else None,
        }
        if key in (undated_spend_by_group or {}):
            component["undated_spend"] = undated_spend_by_group[key]
        components[key] = component
        projections[key] = project_spending(
            period_start=period_start,
            period_end=period_end,
            as_of=as_of_date,
            currency=currency,
            **component,
        )

    def assess(selected, allocation):
        selected = sorted(selected)
        if selected:
            parts = [components[key] for key in selected]
            projection = aggregate_spending([projections[key] for key in selected])
        else:
            parts = [
                {
                    "daily_spend": [ZERO] * observed,
                    "daily_recurring_spend": [ZERO] * observed,
                    "history": [
                        SpendingHistoryMonth(
                            h.month_start,
                            tuple(ZERO for _ in h.daily_total_spend),
                            tuple(ZERO for _ in h.daily_total_spend),
                        )
                        for h in history
                    ],
                    "commitments": [] if commitments is not None else None,
                }
            ]
            projection = project_spending(
                period_start=period_start,
                period_end=period_end,
                as_of=as_of_date,
                currency=currency,
                **parts[0],
            )
        arguments = to_jsonable_python(
            {
                "period_start": period_start,
                "period_end": period_end,
                "as_of_date": as_of_date,
                "allocated": allocation,
                "currency": currency,
                "components": parts,
            }
        )
        return assess_projection(
            projection=projection,
            period_start=period_start,
            period_end=period_end,
            as_of_date=as_of_date,
            allocated=allocation,
            currency=currency,
            calculation={
                "evaluator_version": "budget-forecast-v2",
                "arguments": arguments,
            },
        )

    return {
        "total": assess(keys, total_allocation),
        "categories": {
            root: assess((k for k in keys if json.loads(k)[0] == root), amount)
            for root, amount in category_allocations.items()
        },
        "tags": {
            tag: assess((k for k in keys if json.loads(k)[1] == tag), amount)
            for tag, amount in tag_allocations.items()
        },
        "other": assess(
            (k for k in keys if json.loads(k)[0] not in category_allocations), ZERO
        ),
    }
