from datetime import date
from decimal import Decimal

import pytest

from vestry.ledger.budget_plan_progress import budget_plan_progress


def progress(daily, projected=310, as_of=date(2026, 10, 2), budget=200):
    return budget_plan_progress(
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        as_of_date=as_of,
        budget=Decimal(budget),
        spent=sum(map(Decimal, daily), Decimal(0)),
        daily_spend=list(map(Decimal, daily)),
        projected_amount=projected,
        currency="HKD",
    )


def test_rounding_reconciles_daily_actuals_and_projection_to_published_totals():
    result = progress(["10.005", "20.005"], projected=320.01)
    assert result["cumulative_spend"][-1] == Decimal("30.01")
    assert sum(Decimal(str(x)) for x in result["daily_spend"]) == Decimal("30.01")
    assert len(result["projected_cumulative_spend"]) == 29
    assert result["projected_cumulative_spend"][0] == Decimal("40.01")
    assert result["projected_cumulative_spend"][-1] == Decimal("320.01")
    assert result["exhaustion_day"] == pytest.approx(18.999)
    assert result["exhaustion_date"] == "2026-10-19"


def test_refund_resets_an_old_crossing_until_budget_is_reached_again():
    result = progress(["250", "-200"], projected=100)
    assert result["cumulative_spend"] == [250, 50]
    assert result["exhaustion_day"] is None
    result = progress(["250", "-10"], projected=310)
    assert result["exhaustion_day"] == 1


def test_missing_forecast_preserves_actuals_without_synthetic_projection():
    result = progress(["0", "0"], projected=None)
    assert result["daily_spend"] == [0, 0]
    assert result["projected_cumulative_spend"] == []
    assert result["exhaustion_date"] is None


@pytest.mark.parametrize(
    "currency,spent", [("HKD", "199.999"), ("JPY", "199.9"), ("KWD", "199.9999")]
)
def test_projection_detects_crossing_when_display_rounds_actuals_up_to_budget(
    currency, spent
):
    result = budget_plan_progress(
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        as_of_date=date(2026, 10, 2),
        budget=Decimal(200),
        spent=Decimal(spent),
        daily_spend=[Decimal(100), Decimal(spent) - Decimal(100)],
        projected_amount=Decimal(3100),
        currency=currency,
    )
    assert result["cumulative_spend"][-1] == Decimal(200)
    assert result["projected_cumulative_spend"][0] == Decimal(300)
    assert result["projected_cumulative_spend"][-1] == Decimal(3100)
    assert 2 < result["exhaustion_day"] < 3
    assert result["exhaustion_date"] == "2026-10-03"


@pytest.mark.parametrize(
    "as_of,daily", [(date(2026, 9, 30), []), (date(2026, 11, 1), ["1"] * 31)]
)
def test_future_and_closed_periods_do_not_draw_a_future_line(as_of, daily):
    result = progress(daily, as_of=as_of)
    assert result["observed_day_count"] == len(daily)
    assert result["projected_cumulative_spend"] == []
