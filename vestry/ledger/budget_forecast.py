"""Shared budget forecast over canonical, reporting-currency expense flows."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic_core import to_jsonable_python

from vestry.ledger.budget_pace import BudgetHistoryMonth, BudgetPaceCalculator
from vestry.ledger.currencies import quantize_currency_amount


def budget_scope_forecast(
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
    fixed_allowance: Decimal = Decimal(0),
    history: Sequence[BudgetHistoryMonth] = (),
) -> dict[str, Any]:
    """One forecast adapter for total, category and business-tag budget caps.

    Complete-day variable spending excludes fixed tagged and settled recurring
    transactions. Known pending occurrences enter once, on their due dates;
    an unspent fixed allowance is a reserve, not an additional obligation.
    """
    arguments = to_jsonable_python(dict(locals()))
    days = (period_end - period_start).days + 1
    if days <= 0:
        raise ValueError("budget forecast requires a nonempty period")
    if not allocated.is_finite() or not spent.is_finite() or allocated < 0:
        raise ValueError(
            "budget forecast requires finite amounts and a nonnegative allocation"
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

    def money(value: Decimal | None) -> Decimal | None:
        return None if value is None else quantize_currency_amount(value, currency)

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
    pace = BudgetPaceCalculator.calculate(
        period_start=period_start,
        period_end=period_end,
        as_of_date=as_of_date,
        currency=currency,
        total_amount=allocated,
        spent=spent,
        fixed_allowance=fixed_allowance,
        fixed_spend=sum(fixed, Decimal(0)),
        fixed_pending=pending or Decimal(0),
        history=history,
        daily_spend=daily,
        variable_daily_rate=rate,
        require_daily_rate=True,
        commitments=list(unique.values())
        if state == "current" and remaining_days > 0
        else (),
    )
    progress = pace.pop("progress")
    if pending is None and state == "current" and pace["health"] == "on_track":
        # Missing schedule/FX evidence cannot certify a favorable outcome.
        pace["health"] = "unknown"
    pace["calculation"] = {
        "evaluator_version": "budget-forecast-v1",
        "arguments": arguments,
    }
    projected = pace["projected_month_end_amount"]
    status = {
        "no_budget": "no_budget",
        "not_started": "not_started",
        "period_complete": "period_complete",
        "already_over_budget": "budget_reached",
        "runs_out_before_month_end": "runs_out",
        "available_after_first_elapsed_day": "pending",
        "lasts_until_month_end": "within_budget",
    }[pace["eta_status"]]

    even_daily = allocated / days if allocated > 0 else None
    return {
        "method": pace["projection_method"],
        "pace": pace,
        **progress,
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
        "rate_sample_day_count": completed if daily is not None else 0,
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
        "projected_month_end_amount": projected,
        "utilization_pct": float(spent / allocated * 100) if allocated > 0 else None,
        "projected_utilization_pct": float(Decimal(str(projected)) / allocated * 100)
        if allocated > 0 and projected is not None
        else None,
        "pace_ratio": float(rate / even_daily)
        if even_daily is not None and rate is not None
        else None,
    }
