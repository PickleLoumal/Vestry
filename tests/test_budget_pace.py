from __future__ import annotations

from datetime import date
from decimal import Decimal

from vestry.ledger.budget_pace import BudgetHistoryMonth, BudgetPaceCalculator


def _history_month(
    year: int,
    month: int,
    *,
    first_half_daily: int,
    second_half_daily: int,
    fixed_daily: int = 0,
) -> BudgetHistoryMonth:
    total = tuple([Decimal(first_half_daily)] * 5 + [Decimal(second_half_daily)] * 5)
    fixed = tuple([Decimal(fixed_daily)] * 10)
    return BudgetHistoryMonth(
        month_start=date(year, month, 1),
        daily_total_spend=total,
        daily_fixed_spend=fixed,
    )


def test_budget_pace_exposes_current_rate_projection_and_headroom() -> None:
    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("300"),
    )

    assert pace["status"] == "reserve"
    assert pace["expected_amount"] == Decimal("500.0")
    assert pace["expected_pct"] == 50.0
    assert pace["projection_method"] == "current_rate"
    assert pace["projected_month_end_amount"] == Decimal("500.0")
    assert pace["projected_remaining_spend"] == 200.0
    assert pace["headroom_ratio"] == 3.5
    assert pace["eta_status"] == "lasts_until_month_end"


def test_budget_pace_money_uses_reporting_currency_quantum() -> None:
    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 3),
        as_of_date=date(2026, 1, 2),
        currency="KWD",
        total_amount=Decimal("10"),
        spent=Decimal("1.23456"),
    )

    assert pace["expected_amount"] == Decimal("3.333")
    assert pace["reserve_amount"] == Decimal("2.099")
    assert pace["projected_month_end_amount"] == Decimal("1.852")
    assert pace["projected_remaining_spend"] == Decimal("0.617")


def test_budget_pace_does_not_let_front_loaded_history_excuse_overspend() -> None:
    history = [
        _history_month(
            2025,
            month,
            first_half_daily=120,
            second_half_daily=40,
        )
        for month in (10, 11, 12)
    ]

    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("500"),
        history=history,
    )

    assert pace["expected_basis"] == "historical_blend"
    assert pace["expected_amount"] == Decimal("500.0")
    assert pace["historical_expected_sample_count"] == 3
    assert pace["historical_risk_pct"] is None
    assert pace["historical_required_sample_count"] == 5
    assert pace["projection_method"] == "historical"


def test_budget_pace_can_lower_expected_marker_for_back_loaded_history() -> None:
    history = [
        _history_month(
            2025,
            month,
            first_half_daily=40,
            second_half_daily=120,
        )
        for month in (10, 11, 12)
    ]

    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("300"),
        history=history,
    )

    assert pace["expected_basis"] == "historical_blend"
    assert pace["expected_amount"] < 500.0
    assert pace["historical_blend_weight"] > 0


def test_budget_pace_conditions_five_histories_for_risk_eta_and_quantiles() -> None:
    history = [
        _history_month(
            2025,
            month,
            first_half_daily=40,
            second_half_daily=second_half,
        )
        for month, second_half in zip(
            (8, 9, 10, 11, 12),
            (180, 200, 220, 240, 260),
            strict=True,
        )
    ]

    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("300"),
        history=history,
    )

    assert pace["historical_risk_pct"] == 83.61
    assert pace["historical_risk_band"] == "critical"
    assert pace["historical_projected_p25_amount"] == Decimal("1180.0")
    assert pace["historical_projected_p50_amount"] == Decimal("1260.0")
    assert pace["historical_projected_p75_amount"] == Decimal("1340.0")
    assert pace["projected_month_end_amount"] == Decimal("1260.0")
    assert pace["eta_date"] == "2026-01-09"
    assert pace["eta_basis"] == "historical"
    assert pace["headroom_ratio"] == 0.73


def test_budget_pace_excludes_fixed_history_from_variable_replay() -> None:
    history = [
        _history_month(
            2025,
            month,
            first_half_daily=200,
            second_half_daily=100,
            fixed_daily=100,
        )
        for month in (8, 9, 10, 11, 12)
    ]

    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("2000"),
        spent=Decimal("1200"),
        fixed_allowance=Decimal("1000"),
        fixed_spend=Decimal("1000"),
        history=history,
    )

    assert pace["historical_projected_p50_amount"] == Decimal("1200.0")
    assert pace["historical_risk_pct"] < 25
    assert pace["eta_status"] == "lasts_until_month_end"


def test_budget_pace_makes_actual_exhaustion_authoritative() -> None:
    history = [
        _history_month(
            2025,
            month,
            first_half_daily=10,
            second_half_daily=10,
        )
        for month in (8, 9, 10, 11, 12)
    ]

    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        as_of_date=date(2026, 1, 11),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("1100"),
        history=history,
    )

    assert pace["eta_date"] == "2026-01-11"
    assert pace["eta_status"] == "already_over_budget"
    assert pace["eta_basis"] == "actual"
    assert pace["historical_risk_pct"] == 100.0
    assert pace["historical_risk_band"] == "critical"


def test_budget_plan_pace_reports_reserve_deficit_and_on_pace() -> None:
    reserve = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("300"),
    )
    assert reserve["status"] == "reserve"
    assert reserve["expected_pct"] == 50.0
    assert reserve["actual_pct"] == 30.0
    assert reserve["delta_pct"] == -20.0
    assert reserve["reserve_amount"] == 200.0
    assert reserve["deficit_amount"] == 0.0

    deficit = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("700"),
    )
    assert deficit["status"] == "deficit"
    assert deficit["reserve_amount"] == 0.0
    assert deficit["deficit_amount"] == 200.0

    on_pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("515"),
    )
    assert on_pace["status"] == "on_pace"
    assert on_pace["delta_pct"] == 1.5


def test_budget_plan_pace_front_loads_fixed_allocation() -> None:
    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        as_of_date=date(2026, 6, 2),
        currency="HKD",
        total_amount=Decimal("16500"),
        spent=Decimal("2929.20"),
        fixed_allowance=Decimal("6320"),
        fixed_spend=Decimal("2929.20"),
    )

    assert pace["status"] == "reserve"
    assert pace["expected_pct"] == 40.36
    assert pace["actual_pct"] == 17.75
    assert pace["reserve_amount"] == Decimal("3730.13")
    assert pace["eta_date"] is None
    assert pace["eta_status"] == "lasts_until_month_end"
    assert pace["projected_month_end_amount"] == Decimal("6320.0")


def test_budget_plan_pace_eta_does_not_repeat_front_loaded_fixed_allowance() -> None:
    pace = BudgetPaceCalculator.calculate(
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        as_of_date=date(2026, 6, 2),
        currency="HKD",
        total_amount=Decimal("16500"),
        spent=Decimal("8757.03"),
        fixed_allowance=Decimal("6320"),
        fixed_spend=Decimal("7809.40"),
    )

    assert pace["status"] == "deficit"
    assert pace["expected_pct"] == 49.09
    assert pace["actual_pct"] == 53.07
    assert pace["delta_pct"] == 3.99
    assert pace["deficit_amount"] == Decimal("657.94")
    assert pace["eta_date"] == "2026-06-19"
    assert pace["eta_status"] == "runs_out_before_month_end"


def test_budget_plan_pace_handles_eta_and_zero_budget() -> None:
    day_zero = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        as_of_date=date(2026, 1, 1),
        currency="HKD",
        total_amount=Decimal("3100"),
        spent=Decimal("250"),
    )
    assert day_zero["eta_date"] is None
    assert day_zero["eta_status"] == "available_after_first_elapsed_day"

    runs_out = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        as_of_date=date(2026, 1, 11),
        currency="HKD",
        total_amount=Decimal("3100"),
        spent=Decimal("2000"),
    )
    assert runs_out["eta_date"] == "2026-01-18"
    assert runs_out["eta_status"] == "runs_out_before_month_end"

    zero_budget = BudgetPaceCalculator.calculate(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        as_of_date=date(2026, 1, 11),
        currency="HKD",
        total_amount=Decimal("0"),
        spent=Decimal("200"),
    )
    assert zero_budget["status"] == "no_budget"
    assert zero_budget["eta_status"] == "no_budget"
