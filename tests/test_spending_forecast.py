"""Forecast invariants shared by REST, VQL, category and account consumers."""

import calendar
import json
from datetime import date
from decimal import Decimal as D

import pytest

from vestry.application.services.budget_plan import BudgetForecast
from vestry.ledger.budget_forecast import (
    budget_scope_forecast,
    grouped_budget_forecasts,
    replay_budget_forecast,
)
from vestry.ledger.spending_forecast import SpendingHistoryMonth, month_end


def history_month(month, amount=0, recurring=0):
    day = date(2026, month, 1)
    n = calendar.monthrange(day.year, day.month)[1]
    return SpendingHistoryMonth(
        day, (D(amount),) + (D(0),) * (n - 1), (D(recurring),) + (D(0),) * (n - 1)
    )


def forecast(
    *,
    daily=None,
    recurring=None,
    pending=(),
    history=(),
    budget=1000,
    start=date(2026, 11, 1),
    as_of=date(2026, 11, 16),
    currency="HKD",
):
    observed = max(0, min(month_end(start).day, (as_of - start).days + 1))
    daily = [D(10)] * observed if daily is None else daily
    return budget_scope_forecast(
        period_start=start,
        period_end=month_end(start),
        as_of_date=as_of,
        allocated=D(budget),
        currency=currency,
        components=[
            {
                "daily_spend": daily,
                "daily_recurring_spend": recurring or [D(0)] * observed,
                "history": history,
                "commitments": pending,
            }
        ],
    )


def test_one_contract_replays_exactly_and_contains_no_parallel_pace_or_progress():
    result = forecast()
    BudgetForecast.model_validate(result)
    assert result["projected_month_end_amount"] == 300
    assert result["projected_remaining_spend"] == 140
    assert result["expected_amount"] == 500
    assert result["health"] == "on_track"
    assert result["today_spend"] == 10
    assert result["today_budget_ratio"] == pytest.approx(10 / 56)
    assert not {"pace", "progress", "daily_spend", "cumulative_spend"} & result.keys()
    assert replay_budget_forecast(result["calculation"]["arguments"]) == result


def test_changed_budget_assesses_the_same_spend_trajectory():
    low, high = forecast(budget=200), forecast(budget=2000)
    assert (
        low["projected_month_end_amount"] == high["projected_month_end_amount"] == 300
    )
    assert low["health"] == "at_risk"
    assert high["health"] == "on_track"
    assert low["exhaustion_date"] == "2026-11-20"


@pytest.mark.parametrize(
    "allocated,spent,currency,start,end,cutoff,expected_daily,expected_even",
    [
        ("3000", "100", "HKD", 1, 10, 2, "322.22", "300.00"),
        ("1000", "1999.97", "HKD", 1, 10, 9, "-499.99", "100.00"),
        ("1.23456", "0", "CLF", 1, 2, 1, "0.6173", "0.6173"),
        ("1000", "100", "HKD", 1, 10, 10, "900.00", "100.00"),
        ("1000", "100", "HKD", 1, 10, 11, "0.00", "100.00"),
    ],
)
def test_allowance_owns_cutoff_day_rounding_and_period_completion(
    allocated, spent, currency, start, end, cutoff, expected_daily, expected_even
):
    observed = min(end, cutoff)
    result = budget_scope_forecast(
        period_start=date(2026, 1, start),
        period_end=date(2026, 1, end),
        as_of_date=date(2026, 1, cutoff),
        allocated=D(allocated),
        currency=currency,
        components=[
            {
                "daily_spend": [D(0)] * (observed - 1) + [D(spent)],
                "daily_recurring_spend": [D(0)] * observed,
                "history": [],
                "commitments": [],
            }
        ],
    )
    assert result["daily_budget_amount"] == D(expected_daily)
    assert result["even_daily_amount"] == D(expected_even)
    if cutoff <= end and D(expected_daily) > 0:
        assert result["today_budget_ratio"] == float(D(spent) / D(expected_daily))


def test_current_rate_excludes_partial_today():
    result = forecast(daily=[D(10)] * 15 + [D(1000)])
    assert result["daily_rate"] == 10
    assert result["projected_remaining_spend"] == 140
    assert result["projected_month_end_amount"] == 1290


@pytest.mark.parametrize(
    "currency,spent", [("HKD", "199.999"), ("JPY", "199.9"), ("KWD", "199.9999")]
)
def test_display_rounding_cannot_move_budget_exhaustion_into_actual_history(
    currency, spent
):
    result = forecast(daily=[D(spent)] + [D(0)] * 15, budget=200, currency=currency)
    assert result["spent"] == D(spent)
    assert result["budget_exhausted"] is False
    assert result["exhaustion_date"] == "2026-11-17"
    assert result["eta_status"] == "runs_out_before_month_end"


def test_known_total_without_dates_does_not_invent_a_daily_forecast():
    result = budget_scope_forecast(
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 30),
        as_of_date=date(2026, 11, 16),
        allocated=D(1000),
        currency="HKD",
        components=[
            {
                "daily_spend": None,
                "undated_spend": D("99.999"),
                "daily_recurring_spend": [D(0)] * 16,
                "history": [],
                "commitments": [],
            }
        ],
    )
    assert result["spent"] == D("99.999")
    assert result["daily_budget_amount"] == D("60.00")
    assert result["projected_month_end_amount"] is None
    assert result["unavailable_reason"] == "missing_daily_actuals"
    assert replay_budget_forecast(result["calculation"]["arguments"]) == result


@pytest.mark.parametrize("due_day,as_of_day", [(20, 16), (16, 16), (10, 16), (30, 30)])
def test_pending_occurrence_is_dated_and_posting_does_not_add_it_twice(
    due_day, as_of_day
):
    obligation = {
        "occurrence_key": "sub:one",
        "due_date": date(2026, 11, due_day),
        "amount": D("258.25"),
    }
    blank = [D(0)] * as_of_day
    before = forecast(
        daily=blank, pending=[obligation], as_of=date(2026, 11, as_of_day)
    )
    effective_day = max(due_day, as_of_day)
    assert before["daily_points"][effective_day - 1]["forecast_spend"] == D("258.25")
    posted = blank.copy()
    posted[-1] = D("258.25")
    after = forecast(daily=posted, recurring=posted, as_of=date(2026, 11, as_of_day))
    assert (
        before["projected_month_end_amount"]
        == after["projected_month_end_amount"]
        == D("258.25")
    )


def test_history_removes_bound_recurring_and_uses_future_occurrences():
    history = [history_month(m, 120, 100) for m in range(5, 11)]
    result = forecast(
        daily=[],
        history=history,
        start=date(2026, 12, 1),
        pending=[
            {
                "occurrence_key": "installment:dec",
                "due_date": date(2026, 12, 15),
                "amount": D("258.25"),
            }
        ],
    )
    assert result["projected_month_end_amount"] == D("278.25")
    assert result["daily_points"][14]["forecast_spend"] == D("258.25")
    assert result["period_state"] == "future"
    assert result["historical_sample_count"] == 6


def test_empty_recorded_months_are_zeros_not_dropped_samples():
    result = forecast(
        daily=[],
        start=date(2026, 12, 1),
        history=[history_month(m, 100 if m == 5 else 0) for m in range(5, 11)],
    )
    assert result["projected_month_end_amount"] == 0
    assert result["historical_sample_count"] == 6


def test_bottom_up_total_categories_tags_and_other_reconcile_at_currency_precision():
    history = []
    for month, a, b in [(8, 100, 0), (9, 0, 100), (10, 100, 100)]:
        groups = {
            json.dumps(["a", "Fixed Expenses"]): history_month(month, a),
            json.dumps(["b", "Flexible Expenses"]): history_month(month, b),
            json.dumps(["", ""]): history_month(month, "0.01"),
        }
        base = history_month(month, a + b)
        history.append(
            SpendingHistoryMonth(
                base.month_start,
                base.daily_total_spend,
                base.daily_fixed_spend,
                groups=groups,
            )
        )
    result = grouped_budget_forecasts(
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 31),
        as_of_date=date(2026, 11, 16),
        currency="HKD",
        daily_groups={},
        recurring_groups={},
        history=history,
        commitments=[],
        category_allocations={"a": D(500), "b": D(500)},
        tag_allocations={"Fixed Expenses": D(500), "Flexible Expenses": D(500)},
        total_allocation=D(1000),
    )
    a, b, other = result["categories"]["a"], result["categories"]["b"], result["other"]
    assert (
        result["total"]["projected_month_end_amount"]
        == a["projected_month_end_amount"]
        + b["projected_month_end_amount"]
        + other["projected_month_end_amount"]
        == D("200.01")
    )
    assert (
        result["tags"]["Fixed Expenses"]["projected_month_end_amount"]
        == a["projected_month_end_amount"]
    )
    for i, point in enumerate(result["total"]["daily_points"]):
        assert point["forecast_cumulative_spend"] == sum(
            s["daily_points"][i]["forecast_cumulative_spend"] for s in [a, b, other]
        )
    for item in [result["total"], a, b, other]:
        assert replay_budget_forecast(item["calculation"]["arguments"]) == item


def test_missing_schedule_is_unknown_while_completed_history_is_actual():
    unknown = forecast(pending=None)
    assert unknown["availability"] == "unavailable"
    assert unknown["health"] == "unknown"
    assert unknown["projected_month_end_amount"] is None
    past = forecast(daily=[D(10)] * 31, start=date(2026, 10, 1), pending=None)
    assert past["projected_month_end_amount"] == 310
    assert past["health"] == "complete"
    assert all(p["forecast_spend"] is None for p in past["daily_points"])


def test_signed_refund_changes_current_actual_not_a_replacement_obligation():
    result = forecast(daily=[D(-90)] + [D(10)] * 15, recurring=[D(-100)] + [D(0)] * 15)
    assert result["daily_rate"] == 10
    assert result["projected_month_end_amount"] == 200


@pytest.mark.parametrize(
    "currency,amount",
    [("JPY", "1"), ("HKD", "1.23"), ("KWD", "1.234"), ("CLF", "1.2345")],
)
def test_forecast_daily_amounts_reconcile_in_currency_minor_units(currency, amount):
    result = forecast(daily=[D(amount)] + [D(0)] * 15, currency=currency)
    assert result["projected_month_end_amount"] == sum(
        p["actual_spend"] or D(0) for p in result["daily_points"]
    ) + sum(p["forecast_spend"] or D(0) for p in result["daily_points"])
    assert (
        result["daily_points"][-1]["forecast_cumulative_spend"]
        == result["projected_month_end_amount"]
    )


def test_unavailable_new_schedule_cannot_disappear_from_an_empty_category():
    result = grouped_budget_forecasts(
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 31),
        as_of_date=date(2026, 11, 16),
        currency="HKD",
        daily_groups={},
        recurring_groups={},
        history=[history_month(m) for m in range(5, 11)],
        commitments=[{"category_id": "new", "amount": None, "due_date": None}],
        category_allocations={"new": D(100)},
        tag_allocations={},
        total_allocation=D(100),
    )
    assert result["total"]["availability"] == "unavailable"
    assert result["categories"]["new"]["projected_month_end_amount"] is None
    assert result["other"]["projected_month_end_amount"] == 0


def test_forecast_proof_components_and_occurrences_have_canonical_order():
    groups = [json.dumps([root, ""]) for root in ("b", "a")]
    commitments = [
        {
            "category_id": root,
            "occurrence_key": key,
            "due_date": date(2026, 11, 18),
            "amount": D(10),
        }
        for root, key in [("b", "b2"), ("a", "a2"), ("a", "a1")]
    ]

    def arguments(rows):
        return grouped_budget_forecasts(
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            as_of_date=date(2026, 11, 16),
            currency="HKD",
            daily_groups={g: [D(0)] * 16 for g in groups},
            recurring_groups={},
            commitments=rows,
            history=[],
            category_allocations={},
            tag_allocations={},
            total_allocation=D(0),
        )["total"]["calculation"]["arguments"]

    proof = arguments(commitments)
    assert [
        [row["occurrence_key"] for row in component["commitments"]]
        for component in proof["components"]
    ] == [[], ["a1", "a2"], ["b2"]]
    assert arguments(list(reversed(commitments))) == proof
