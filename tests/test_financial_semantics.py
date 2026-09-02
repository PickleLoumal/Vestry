from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.domain.entities.cash_flow import CashFlowItem
from vestry.domain.financial_metrics import SavingsRate
from vestry.ledger.cashflow_windows import (
    CalendarMonthComparisonWindow,
    CalendarMonthPeriodState,
    CashFlowWindow,
    CashFlowWindowMode,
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


def test_calendar_month_comparison_aligns_complete_months_to_month_end() -> None:
    window = CalendarMonthComparisonWindow.resolve(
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
        CalendarMonthComparisonWindow.resolve(
            current_start_date=date(2026, 9, 1),
            current_end_date=date(2026, 9, 10),
            trailing_months=13,
        )


def test_savings_rate_exposes_ratio_and_percentage_points() -> None:
    rate = SavingsRate.from_flows(net=2_500.0, income=10_000.0)

    assert rate.ratio == 0.25
    assert rate.percent == 25.0


@pytest.mark.parametrize("income", [Decimal("1e-1000"), Decimal("1e1000")])
def test_cash_flow_savings_rate_preserves_finite_decimal_range(
    income: Decimal,
) -> None:
    item = CashFlowItem(
        period="2026-07",
        income=income,
        expense=income / Decimal("2"),
    )

    assert item.savings_rate_ratio == 0.5
    assert item.savings_rate_percent == 50.0


def test_existing_duplicate_detection_returns_one_non_overlapping_review_group() -> None:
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
