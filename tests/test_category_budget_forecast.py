from datetime import date
from decimal import Decimal

import pytest

from vestry.application.services.budget_plan import BudgetCategoryForecast
from vestry.ledger.budget_forecast import budget_scope_forecast


def calculate(
    *,
    daily=None,
    spent=None,
    allocated="310",
    as_of=date(2026, 10, 10),
    start=date(2026, 10, 1),
    end=date(2026, 10, 31),
    currency="HKD",
):
    values = [Decimal(str(v)) for v in daily] if daily is not None else None
    result = budget_scope_forecast(
        period_start=start,
        period_end=end,
        as_of_date=as_of,
        allocated=Decimal(allocated),
        spent=Decimal(str(spent))
        if spent is not None
        else sum(values or (), Decimal(0)),
        daily_spend=values,
        currency=currency,
    )
    return BudgetCategoryForecast.model_validate(result)


def test_completed_days_rate_excludes_today_but_total_includes_it():
    result = calculate(daily=[10] * 9 + [5])
    assert result.daily_rate == 10
    assert result.projected_month_end_amount == 305
    assert result.projected_cumulative_spend[-1] == 305
    assert result.rate_sample_day_count == 9
    assert result.remaining_daily_amount == 10.24
    assert result.exhaustion_date is None


def test_unrounded_rate_drives_date_and_projection():
    result = calculate(daily=[1] * 9 + [0], allocated="15.5")
    assert result.exhaustion_day == 16.5
    assert result.exhaustion_date == "2026-10-17"
    assert result.projected_month_end_amount == 30
    assert result.status == "runs_out"


def test_already_exhausted_uses_actual_last_crossing_after_refund():
    result = calculate(daily=[100, -90, 100] + [0] * 7, allocated="50")
    assert result.exhaustion_date == "2026-10-03"
    assert result.status == "budget_reached"
    assert result.projected_month_end_amount > result.cumulative_spend[-1]


@pytest.mark.parametrize(
    "currency, expected", [("HKD", [0.01, 0.0, 0.01]), ("JPY", [0.0, 0.0, 0.0])]
)
def test_fx_rounding_daily_series_reconciles_to_total(currency, expected):
    result = calculate(daily=["0.006", "0.006", "0.006"] + [0] * 7, currency=currency)
    assert result.daily_spend[:3] == expected
    assert sum(Decimal(str(v)) for v in result.daily_spend) == Decimal(
        str(result.cumulative_spend[-1])
    )


@pytest.mark.parametrize("daily", [None, [10], [10] * 10])
def test_missing_incomplete_or_mismatched_history_never_invents_forecast(daily):
    result = calculate(daily=daily, spent=123)
    assert result.daily_spend is None
    assert result.projected_month_end_amount is None
    assert result.status == "pending"


def test_first_day_and_observed_zero_are_distinct():
    first = calculate(daily=[50], as_of=date(2026, 10, 1))
    assert first.status == "pending"
    assert first.daily_rate is None
    zero = calculate(daily=[0] * 10)
    assert zero.status == "within_budget"
    assert zero.projected_month_end_amount == 0
    assert zero.exhaustion_date is None


def test_no_allocation_has_no_percent_or_exhaustion():
    result = calculate(daily=[10] * 10, allocated="0")
    assert result.status == "no_budget"
    assert result.utilization_pct is None
    assert result.projected_month_end_amount is None
    assert result.exhaustion_date is None


def test_past_future_and_month_end_do_not_extrapolate_outside_period():
    past = calculate(daily=[10] * 31, as_of=date(2026, 11, 1))
    assert past.status == "period_complete"
    assert past.projected_month_end_amount == 310
    assert past.projected_cumulative_spend == []
    future = calculate(daily=[], as_of=date(2026, 9, 30))
    assert future.status == "not_started"
    assert future.projected_month_end_amount is None
    last_day = calculate(daily=[10] * 31, as_of=date(2026, 10, 31))
    assert last_day.projected_cumulative_spend == []
    assert last_day.remaining_daily_amount is None


def test_negative_net_spend_is_preserved_without_negative_future_rate():
    result = calculate(daily=[-10] + [0] * 9)
    assert result.daily_spend[0] == -10
    assert result.daily_rate == 0
    assert result.projected_month_end_amount == -10
    assert result.exhaustion_date is None


def test_leap_year_and_exact_month_end_exhaustion():
    result = calculate(
        daily=[10] * 10,
        allocated="290",
        start=date(2024, 2, 1),
        end=date(2024, 2, 29),
        as_of=date(2024, 2, 10),
    )
    assert result.exhaustion_date == "2024-02-29"
    assert len(result.projected_cumulative_spend) == 19


@pytest.mark.parametrize("allocated", ["-1", "NaN", "Infinity"])
def test_invalid_allocation_is_rejected(allocated):
    with pytest.raises(ValueError):
        calculate(daily=[0] * 10, allocated=allocated)


def scheduled_forecast(
    *, fixed, daily, commitments=(), as_of=date(2026, 10, 16), allocated="10000"
):
    return BudgetCategoryForecast.model_validate(
        budget_scope_forecast(
            period_start=date(2026, 10, 1),
            period_end=date(2026, 10, 31),
            as_of_date=as_of,
            allocated=Decimal(allocated),
            spent=sum(map(Decimal, daily)),
            daily_spend=list(map(Decimal, daily)),
            daily_fixed_spend=list(map(Decimal, fixed)),
            commitments=commitments,
            currency="HKD",
        )
    )


def obligation(key="rent", due=20, amount="3000"):
    return {
        "occurrence_key": key,
        "due_date": date(2026, 10, due),
        "amount": Decimal(amount),
        "source": "subscription",
    }


def test_paid_rent_is_not_multiplied_by_elapsed_day_average():
    daily = ["6500"] + ["10"] * 15
    result = scheduled_forecast(daily=daily, fixed=["6500"] + ["0"] * 15)
    assert result.daily_rate == 9.33  # 14 completed days with variable spend / 15 days
    assert result.fixed_spent_amount == 6500
    assert result.projected_month_end_amount == 6790
    assert result.pending_amount == 0
    assert result.committed_amount == 6650


def test_pending_to_posted_moves_amount_without_double_counting():
    before = scheduled_forecast(
        daily=["0"] * 16, fixed=["0"] * 16, commitments=[obligation(due=16)]
    )
    after = scheduled_forecast(daily=["0"] * 15 + ["3000"], fixed=["0"] * 15 + ["3000"])
    assert before.committed_amount == after.committed_amount == 3000
    assert before.projected_month_end_amount == after.projected_month_end_amount == 3000
    assert after.projected_month_end_amount == 3000
    assert before.pending_amount == 3000
    assert after.pending_amount == 0
    assert after.daily_rate == 0


def test_pending_charge_enters_forecast_on_due_date_without_changing_rate():
    result = scheduled_forecast(
        daily=["0"] * 16, fixed=["0"] * 16, commitments=[obligation()], allocated="2000"
    )
    assert result.projected_cumulative_spend[:3] == [0, 0, 0]
    assert result.projected_cumulative_spend[3:] == [3000] * 12
    assert result.exhaustion_day == 20
    assert result.exhaustion_date == "2026-10-20"
    assert result.pace.eta_date == result.exhaustion_date
    assert result.remaining_daily_amount == 0


def test_duplicate_occurrence_identity_cannot_double_commit():
    row = obligation()
    result = scheduled_forecast(
        daily=["0"] * 16, fixed=["0"] * 16, commitments=[row, row]
    )
    assert result.pending_amount == 3000
    assert len(result.commitments) == 1
    with pytest.raises(ValueError, match="conflicting"):
        scheduled_forecast(
            daily=["0"] * 16,
            fixed=["0"] * 16,
            commitments=[row, obligation(amount="4000")],
        )


def test_unavailable_commitments_do_not_silently_assume_zero():
    result = scheduled_forecast(daily=["10"] * 16, fixed=["0"] * 16, commitments=None)
    assert result.pending_amount is None
    assert result.committed_amount is None
    assert result.projected_month_end_amount == 310
    assert result.remaining_daily_amount is None
    assert result.status == "within_budget"
    assert len(result.cumulative_spend) == 16


def test_fixed_refund_does_not_erase_variable_spending_rate():
    result = scheduled_forecast(
        daily=["110", "-90"] + ["10"] * 14, fixed=["100", "-100"] + ["0"] * 14
    )
    assert result.daily_rate == 10
    assert result.projected_month_end_amount == 310


def test_last_day_current_rate_projection_stays_at_actual():
    result = scheduled_forecast(
        daily=["0"] * 31,
        fixed=["0"] * 31,
        as_of=date(2026, 10, 31),
        commitments=[obligation(due=31)],
        allocated="2000",
    )
    assert result.projected_month_end_amount == 0
    assert result.exhaustion_date is None


def test_scheduled_charges_are_steps_on_top_of_variable_rate():
    result = scheduled_forecast(
        daily=["10"] * 16,
        fixed=["0"] * 16,
        commitments=[obligation(due=20), obligation(key="second", due=27)],
    )
    assert result.pending_amount == 6000
    assert result.projected_cumulative_spend == [
        day * 10 + (3000 if day >= 20 else 0) + (3000 if day >= 27 else 0)
        for day in range(17, 32)
    ]
    assert result.projected_month_end_amount == 6310
