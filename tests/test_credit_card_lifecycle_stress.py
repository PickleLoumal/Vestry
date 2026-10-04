"""Financial invariants independent of the legacy statement/control tests."""

from datetime import date
from decimal import Decimal as D

import pytest

from vestry.ledger.payment_obligations import (
    ObligationQueryScope,
    project_card_statement_obligation,
)
from vestry.ledger.services.credit_card_statements import build_statement_drafts


def project(flows, *, confirmed=None):
    return build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(0),
        minimum_payment_fixed_amount=None,
        first_cycle_start=date(2026, 7, 14),
        as_of=date(2026, 9, 28),
        flows=flows,
        currency="HKD",
        confirmed_balances_by_closing_date=confirmed,
    )


def flow(day, amount, *, target=None, kind="transfer"):
    return {
        "transaction_id": f"{day}-{amount}",
        "date": day,
        "card_amount_signed": D(amount),
        "card_currency": "HKD",
        "entry_kind": kind,
        "payment_closing_date": target,
    }


@pytest.mark.parametrize("early_day", [date(2026, 9, 10), date(2026, 9, 14)])
def test_confirmed_balance_already_contains_preclose_payments(early_day):
    closing = date(2026, 9, 14)
    rows = project(
        [
            flow(date(2026, 8, 20), "-1000", kind="expense"),
            flow(early_day, "200", target=closing),
        ],
        confirmed={closing: D(800)},
    )
    september = next(row for row in rows if row.cycle.closing_date == closing)
    assert september.statement_balance - september.paid_amount == D(800)


def test_postclose_refund_does_not_change_historical_closing_balance():
    closing = date(2026, 9, 14)
    rows = project(
        [
            flow(date(2026, 8, 20), "-1000", kind="expense"),
            flow(date(2026, 9, 20), "100", kind="income"),
        ]
    )
    september = next(row for row in rows if row.cycle.closing_date == closing)
    assert september.statement_balance == D(1000)
    october = rows[-1]
    assert october.statement_credits == D(100)


def test_late_payment_does_not_rewrite_later_issued_amount():
    closing = date(2026, 9, 14)
    rows = project(
        [
            flow(date(2026, 8, 1), "-1000", kind="expense"),
            flow(date(2026, 8, 20), "-300", kind="expense"),
            flow(date(2026, 9, 20), "1000", target=date(2026, 8, 14)),
        ]
    )
    september = next(row for row in rows if row.cycle.closing_date == closing)
    assert september.statement_balance == D(1300)
    assert september.statement_balance - september.paid_amount == D(300)


@pytest.mark.parametrize("currency", ["HKD", "JPY", "KWD", "CLF"])
@pytest.mark.parametrize("payment", [0, 200, 1000, 1200, 1400, 1500])
@pytest.mark.parametrize("day", [10, 14, 20])
@pytest.mark.parametrize("targeted", [False, True])
def test_date_snapshot_matches_independent_posting_sum(
    currency, payment, day, targeted
):
    closing = date(2026, 9, 14)
    events = [
        flow(date(2026, 9, 10), "-300", kind="expense"),
        flow(date(2026, 9, day), str(payment), target=closing if targeted else None),
        flow(date(2026, 9, 21), "80", kind="income"),
    ]
    for event in events:
        event["card_currency"] = currency
    rows = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(1000),
        minimum_payment_fixed_amount=None,
        first_cycle_start=date(2026, 8, 14),
        as_of=date(2026, 9, 28),
        flows=events,
        currency=currency,
    )
    issued, forecast = rows
    expected_issued = D(1300) - (D(payment) if day <= 14 else 0)
    assert issued.statement_balance == max(expected_issued, 0)
    assert issued.paid_amount == (D(payment) if day > 14 else 0) + 80
    assert forecast.previous_balance == expected_issued
    assert forecast.statement_balance == max(D(1220) - D(payment), 0)
    assert forecast.paid_amount == 0
    assert sum(row.cash_payments for row in rows) == payment
    assert sum(row.statement_credits for row in rows) == 80
    assert sum(row.new_charges for row in rows) == 300
    assert issued.minimum_payment_due == 0


def test_missing_import_retains_issuer_balance_and_minimum():
    rows = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(0),
        minimum_payment_fixed_amount=None,
        first_cycle_start=date(2026, 8, 14),
        as_of=date(2026, 9, 28),
        flows=[],
        currency="HKD",
        confirmed_balances_by_closing_date={date(2026, 9, 14): D(1200)},
        confirmed_minimums_by_closing_date={date(2026, 9, 14): D(100)},
    )
    assert rows[0].statement_balance == rows[1].statement_balance == 1200
    assert rows[0].minimum_payment_due == 100


@pytest.mark.parametrize("disabled", [False, True])
@pytest.mark.parametrize("paid", [0, 200, 800, 1000, 1200])
def test_carry_control_excludes_residual_without_duplicating_later_payment(
    disabled, paid
):
    target = date(2026, 9, 14)
    rows = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(1000),
        minimum_payment_fixed_amount=None,
        first_cycle_start=date(2026, 8, 14),
        as_of=date(2026, 9, 28),
        currency="HKD",
        carry_forward_disabled_closing_dates={target} if disabled else set(),
        flows=[
            flow(date(2026, 9, 20), "-300", kind="expense"),
            flow(date(2026, 9, 21), str(paid), target=target),
        ],
    )
    assert rows[0].statement_balance == 1000
    assert rows[0].paid_amount == paid
    assert rows[1].statement_balance == (300 if disabled else 1300 - paid)
    assert rows[1].excluded_carry_amount == (1000 - paid if disabled else 0)


def test_payment_to_separate_forecast_does_not_reintroduce_excluded_carry():
    rows = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(1000),
        minimum_payment_fixed_amount=None,
        first_cycle_start=date(2026, 8, 14),
        as_of=date(2026, 9, 28),
        currency="HKD",
        carry_forward_disabled_closing_dates={date(2026, 9, 14)},
        flows=[
            flow(date(2026, 9, 20), "-300", kind="expense"),
            flow(date(2026, 9, 21), "300", target=date(2026, 10, 14)),
        ],
    )
    assert rows[0].paid_amount == 0
    assert rows[1].statement_balance == 0
    assert rows[1].excluded_carry_amount == 1000


def test_postclose_refund_reduces_full_due_without_inventing_minimum_settlement():
    closing = date(2026, 9, 14)
    rows = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(1000),
        minimum_payment_fixed_amount=None,
        first_cycle_start=date(2026, 8, 14),
        as_of=date(2026, 9, 28),
        currency="HKD",
        confirmed_minimums_by_closing_date={closing: D(100)},
        flows=[flow(date(2026, 9, 20), "80", kind="income")],
    )
    assert rows[0].statement_balance == 1000
    assert rows[0].paid_amount == 80
    assert rows[0].settlement_cash_payments == 0
    assert rows[0].minimum_payment_due == 100


@pytest.mark.parametrize(
    "balances, expected",
    [
        ((800, 800), (800, 0)),
        ((800, 1100), (800, 300)),
        ((100, 300), (100, 200)),
        ((1000, 800), (1000, 0)),
    ],
)
def test_upcoming_cumulative_snapshots_cover_each_cash_requirement_once(
    balances, expected
):
    scope = ObligationQueryScope.create(
        ledger_id="test-ledger",
        as_of=date(2026, 10, 3),
        horizon_days=40,
        timezone="Asia/Hong_Kong",
        include_overdue=True,
        source_types=["card_statement"],
    )
    covered = D(0)
    amounts = []
    for index, balance in enumerate(balances):
        source = {
            "id": f"stmt-{index}",
            "account_id": "card",
            "remaining_due": D(balance),
        }
        projected = project_card_statement_obligation(
            source,
            scope=scope,
            due_date=date(2026, 10 + index, 8),
            account_name="Test card",
            currency="HKD",
            covered_statement_amount=covered,
        )
        amounts.append(projected.amount)
        assert projected.detail_snapshot["settlement_remaining_due"] == balance
        assert source["remaining_due"] == balance
        covered = max(covered, D(balance))
    assert tuple(amounts) == expected
