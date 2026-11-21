"""Calendar, refunds and recurring-charge behavior of the shared scope forecast."""

from datetime import date
from decimal import Decimal as D

import pytest

from vestry.application.services.budget_plan import BudgetForecast
from vestry.ledger.budget_forecast import budget_scope_forecast


def calculate(
    *,
    daily,
    recurring=None,
    budget="310",
    as_of=date(2026, 10, 10),
    start=date(2026, 10, 1),
    end=date(2026, 10, 31),
    commitments=(),
    currency="HKD",
):
    return BudgetForecast.model_validate(
        budget_scope_forecast(
            period_start=start,
            period_end=end,
            as_of_date=as_of,
            allocated=D(budget),
            currency=currency,
            components=[
                {
                    "daily_spend": None if daily is None else list(map(D, daily)),
                    "daily_recurring_spend": list(
                        map(
                            D,
                            recurring
                            or [0] * min(end.day, max(0, (as_of - start).days + 1)),
                        )
                    ),
                    "commitments": commitments,
                    "history": [],
                }
            ],
        )
    )


def obligation(key="rent", day=20, amount="3000"):
    return {"occurrence_key": key, "due_date": date(2026, 10, day), "amount": D(amount)}


def test_completed_days_rate_excludes_today_but_total_includes_it():
    result = calculate(daily=[10] * 9 + [5])
    assert result.daily_rate == 10
    assert result.projected_month_end_amount == 305
    assert result.daily_points[-1].forecast_cumulative_spend == 305
    assert result.rate_sample_day_count == 9
    assert result.remaining_daily_amount == D("10.24")
    assert result.exhaustion_date is None


def test_daily_currency_amounts_determine_exhaustion_date():
    result = calculate(daily=[1] * 9 + [0], budget="15.5")
    assert result.exhaustion_day == 17
    assert result.exhaustion_date == "2026-10-17"
    assert result.projected_month_end_amount == 30
    assert result.eta_status == "runs_out_before_month_end"


def test_subcent_actuals_cannot_hide_a_forecast_budget_crossing():
    result = calculate(
        daily=[100] + [0] * 14 + ["99.999"], budget="200", as_of=date(2026, 10, 16)
    )
    assert result.spent == D("199.999")
    assert result.eta_status == "runs_out_before_month_end"
    assert result.exhaustion_date == "2026-10-17"


def test_already_exhausted_uses_last_actual_crossing_after_refund():
    result = calculate(daily=[100, -90, 100] + [0] * 7, budget="50")
    assert result.exhaustion_date == "2026-10-03"
    assert result.eta_status == "already_over_budget"
    assert result.projected_month_end_amount > result.spent


@pytest.mark.parametrize("currency", ["HKD", "JPY"])
def test_converted_actual_precision_survives_daily_and_total_aggregation(currency):
    result = calculate(daily=["0.006"] * 3 + [0] * 7, currency=currency)
    assert [p.actual_spend for p in result.daily_points[:3]] == [D(".006")] * 3
    assert sum(p.actual_spend or 0 for p in result.daily_points) == result.spent
    assert result.spent == D(".018")


def test_missing_daily_actuals_are_unknown_and_malformed_calendar_is_rejected():
    missing = calculate(daily=None)
    assert missing.projected_month_end_amount is None
    assert missing.unavailable_reason == "missing_daily_actuals"
    with pytest.raises(ValueError, match="observed calendar"):
        calculate(daily=[10])


def test_first_day_is_unknown_without_history_but_observed_zero_is_zero():
    first = calculate(daily=[50], as_of=date(2026, 10, 1))
    assert first.daily_rate is None
    assert first.availability == "unavailable"
    zero = calculate(daily=[0] * 10)
    assert zero.projected_month_end_amount == 0
    assert zero.exhaustion_date is None


def test_no_allocation_does_not_suppress_expected_spending():
    result = calculate(daily=[10] * 10, budget="0")
    assert result.pace_status == "no_budget"
    assert result.actual_pct is None
    assert result.projected_month_end_amount == 310
    assert result.exhaustion_date is None


def test_completed_month_contains_actuals_only():
    result = calculate(daily=[10] * 31, as_of=date(2026, 11, 1))
    assert result.projected_month_end_amount == 310
    assert result.eta_status == "period_complete"
    assert all(p.forecast_spend is None for p in result.daily_points)


def test_negative_net_spend_is_preserved_without_negative_rate():
    result = calculate(daily=[-10] + [0] * 9)
    assert result.daily_rate == 0
    assert result.projected_month_end_amount == -10


def test_leap_year_and_exact_month_end_exhaustion():
    result = calculate(
        daily=[10] * 10,
        budget="290",
        start=date(2024, 2, 1),
        end=date(2024, 2, 29),
        as_of=date(2024, 2, 10),
    )
    assert result.exhaustion_date == "2024-02-29"
    assert len(result.daily_points) == 29
    assert result.projected_month_end_amount == 290


def test_paid_rent_does_not_inflate_variable_daily_rate():
    result = calculate(
        daily=[6500] + [10] * 15, recurring=[6500] + [0] * 15, as_of=date(2026, 10, 16)
    )
    assert result.daily_rate == D("9.33")
    assert result.projected_month_end_amount == 6790
    assert result.pending_amount == 0
    assert result.committed_amount == 6650


def test_invalid_duplicate_schedule_identity_is_not_silently_summed():
    with pytest.raises(ValueError, match="more than once"):
        calculate(daily=[0] * 10, commitments=[obligation(), obligation()])


def test_missing_schedule_prevents_false_favorable_forecast():
    result = calculate(daily=[10] * 10, commitments=None)
    assert result.pending_amount is None
    assert result.projected_month_end_amount is None
    assert result.health == "unknown"


def test_scheduled_charges_are_steps_on_exact_due_dates():
    result = calculate(
        daily=[10] * 16,
        recurring=[0] * 16,
        as_of=date(2026, 10, 16),
        commitments=[obligation(), obligation("second", 27)],
    )
    assert result.pending_amount == 6000
    assert [p.forecast_cumulative_spend for p in result.daily_points[16:]] == [
        day * 10 + (3000 if day >= 20 else 0) + (3000 if day >= 27 else 0)
        for day in range(17, 32)
    ]
    assert result.projected_month_end_amount == 6310
