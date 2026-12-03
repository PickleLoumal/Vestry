from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext

import pytest
from pydantic import ValidationError

from vestry.domain.financial_metrics import (
    MonthlyCashFlow,
    RunwayMetric,
    RunwayState,
    SavingsRate,
    calculate_burn_statistics,
)
from vestry.ledger.cashflow_windows import (
    CalendarMonthPeriodState,
    CashFlowWindow,
    CashFlowWindowMode,
    PeriodComparisonWindow,
)
from vestry.ledger.transaction_duplicates import (
    ExistingTransaction,
    detect_duplicate_review_groups,
)


def test_complete_cashflow_window_has_exact_zero_ambiguity_calendar_scope() -> None:
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=3,
        as_of=date(2026, 7, 21),
    )

    assert window.periods == ("2026-06", "2026-05", "2026-04")
    assert window.start_date == date(2026, 4, 1)
    assert window.end_date == date(2026, 6, 30)
    assert window.partial_periods == ()


def test_unknown_comparison_cannot_silently_use_previous_period() -> None:
    with pytest.raises(ValueError, match="Unknown period comparison"):
        PeriodComparisonWindow.resolve(
            compare_to="previous",
            current_start_date=date(2026, 9, 1),
            current_end_date=date(2026, 9, 30),
        )


def test_calendar_month_comparison_aligns_complete_months_to_month_end() -> None:
    window = PeriodComparisonWindow.resolve(
        compare_to="calendar_month",
        current_start_date=date(2026, 9, 1),
        current_end_date=date(2026, 9, 30),
        trailing_months=3,
    )

    assert window.period_state is CalendarMonthPeriodState.COMPLETE
    assert window.alignment == "calendar_month"
    assert window.trailing_periods == (
        (date(2026, 8, 1), date(2026, 8, 31)),
        (date(2026, 7, 1), date(2026, 7, 31)),
        (date(2026, 6, 1), date(2026, 6, 30)),
    )


def test_calendar_month_comparison_rejects_out_of_contract_trailing_count() -> None:
    with pytest.raises(ValueError, match="between 1 and 12"):
        PeriodComparisonWindow.resolve(
            compare_to="calendar_month",
            current_start_date=date(2026, 9, 1),
            current_end_date=date(2026, 9, 10),
            trailing_months=13,
        )


def test_monthly_cashflow_uses_published_decimal_precision_for_recurring_means() -> (
    None
):
    with localcontext(prec=6):
        monthly = MonthlyCashFlow.from_rows(
            [
                {"income": 1, "expense": 2},
                {"income": 0, "expense": 0},
                {"income": 0, "expense": 0},
            ]
        )
    assert monthly.average.net == Decimal("-0.3333333333333333333333333333")


def test_savings_rate_exposes_ratio_and_percentage_points() -> None:
    rate = SavingsRate.from_flows(net=Decimal("176"), income=Decimal("1000"))

    assert rate.ratio == Decimal("0.176")
    assert rate.percent == Decimal("17.600")


def test_survival_runway_uses_average_net_burn() -> None:
    result = RunwayMetric.from_net_flow(
        liquid_assets=Decimal("12000"),
        average_net=Decimal("-1000"),
    )

    assert result.months == Decimal("12")
    assert result.state is RunwayState.FINITE
    assert result.monthly_net_burn == Decimal("1000")


def test_survival_runway_distinguishes_non_depleting_and_depleted_states() -> None:
    non_depleting = RunwayMetric.from_net_flow(
        liquid_assets=Decimal("12000"),
        average_net=Decimal("1000"),
    )
    depleted = RunwayMetric.from_net_flow(
        liquid_assets=Decimal("0"),
        average_net=Decimal("-1000"),
    )

    assert non_depleting.months is None
    assert non_depleting.state is RunwayState.NOT_DEPLETING
    assert non_depleting.monthly_net_burn == Decimal("0")
    assert depleted.months == Decimal("0")
    assert depleted.state is RunwayState.DEPLETED


def test_survival_runway_preserves_decimal_amount_in_json() -> None:
    metric = RunwayMetric(
        months=Decimal("8.5"),
        state=RunwayState.FINITE,
        monthly_net_burn=Decimal("1000"),
    )

    assert metric.model_dump(mode="json") == {
        "months": 8.5,
        "state": "finite",
        "monthly_net_burn": "1000",
    }

    with pytest.raises(ValidationError, match="finite JSON number"):
        RunwayMetric(
            months=Decimal("1e10000"),
            state=RunwayState.FINITE,
            monthly_net_burn=Decimal("1"),
        )


def test_survival_runway_rejects_numeric_non_depleting_state() -> None:
    with pytest.raises(ValidationError, match="non-depleting"):
        RunwayMetric(
            months=Decimal("12"),
            state=RunwayState.NOT_DEPLETING,
            monthly_net_burn=Decimal("0"),
        )


@pytest.mark.parametrize(
    ("liquid_assets", "average_net", "message"),
    [
        (-1, 0, "liquid_assets"),
        (1000, float("inf"), "finite"),
        (1000, float("nan"), "finite"),
    ],
)
def test_survival_runway_rejects_invalid_inputs(
    liquid_assets, average_net, message
) -> None:
    with pytest.raises(ValueError, match=message):
        RunwayMetric.from_net_flow(liquid_assets=liquid_assets, average_net=average_net)


def test_burn_statistics_describe_monthly_net_burn() -> None:
    assert calculate_burn_statistics([0.0, 1_000.0, 2_000.0]) == {
        "mean": 1_000.0,
        "median": 1_000.0,
        "std": 1_000.0,
        "mad": 1_000.0,
    }


def test_burn_statistics_preserve_precision_until_currency_publication() -> None:
    statistics = calculate_burn_statistics([1.234, 1.235, 1.236])

    assert statistics["mean"] == pytest.approx(1.235)
    assert statistics["median"] == pytest.approx(1.235)
    assert statistics["std"] == pytest.approx(0.001)
    assert statistics["mad"] == pytest.approx(0.001)


def test_burn_statistics_report_empty_snapshot() -> None:
    assert calculate_burn_statistics([]) == {
        "mean": 0.0,
        "median": 0.0,
        "std": 0.0,
        "mad": 0.0,
    }


@pytest.mark.parametrize("value", [-1.0, float("inf"), float("nan")])
def test_burn_statistics_reject_invalid_observations(value: float) -> None:
    with pytest.raises(ValueError, match="non-negative finite"):
        calculate_burn_statistics([value])


def test_duplicate_detection_returns_one_non_overlapping_review_group() -> None:
    transactions = (
        ExistingTransaction(
            transaction_id="tx-1",
            account_id="cash",
            booked_on=date(2026, 7, 4),
            amount=Decimal("36"),
            currency="HKD",
            description="烘干衣服",
        ),
        ExistingTransaction(
            transaction_id="tx-2",
            account_id="cash",
            booked_on=date(2026, 7, 4),
            amount=Decimal("36"),
            currency="HKD",
            description="烘干衣服",
        ),
        ExistingTransaction(
            transaction_id="tx-3",
            account_id="cash",
            booked_on=date(2026, 7, 4),
            amount=Decimal("36"),
            currency="HKD",
            description="烘干衣服",
        ),
    )

    (group,) = detect_duplicate_review_groups(transactions)

    assert group.member_transaction_ids == ("tx-1", "tx-2", "tx-3")
    assert group.strongest_match_kind == "exact_fingerprint"
    assert group.confidence_tier == "high"
    assert group.disposition == "manual_review"
