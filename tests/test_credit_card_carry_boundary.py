"""Carry controls reset derived billing segments, never the posted account."""

from datetime import date
from decimal import Decimal as D

import pytest

from tests.support.card_statement_basis import build_statement_drafts

SEP = date(2026, 9, 14)
OCT = date(2026, 10, 14)
NOV = date(2026, 11, 14)


def event(day, amount, *, target=None, correction=False):
    return {
        "date": day,
        "card_amount_signed": D(amount),
        "card_currency": "HKD",
        "entry_kind": "reconciliation"
        if correction
        else "transfer"
        if D(amount) > 0
        else "expense",
        "payment_closing_date": target if not correction else None,
        "settlement_closing_date": target if correction else None,
    }


def build(
    *,
    flows=(),
    disabled=(SEP,),
    opening="740.17",
    as_of=date(2026, 10, 17),
    confirmed=None,
):
    return build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(opening),
        first_cycle_start=date(2026, 8, 15),
        as_of=as_of,
        flows=list(flows),
        currency="HKD",
        carry_forward_disabled_closing_dates=set(disabled),
        confirmed_balances_by_closing_date=confirmed,
    )


def test_screenshot_amount_curve_and_remaining_share_reset_boundary():
    rows = build(
        flows=[
            event(date(2026, 9, 20), "-3692.12"),
            event(date(2026, 10, 16), "528", target=OCT),
            event(date(2026, 10, 17), "1000", target=OCT),
        ]
    )
    prior, current, upcoming = rows
    assert prior.statement_balance == D("740.17")
    assert prior.paid_amount == 0  # Explicit new-bill payments do not pay old carry.
    assert current.previous_balance == 0
    assert current.statement_balance == D("3692.12")
    assert current.daily_statement_balances[0] == 0
    assert current.daily_statement_balances[-1] == current.statement_balance
    assert current.paid_amount == current.settlement_cash_payments == 1528
    assert current.statement_balance - current.paid_amount == D("2164.12")
    assert upcoming.statement_balance == D("2164.12")
    assert current.excluded_carry_amount == D("740.17")


@pytest.mark.parametrize("target", [None, SEP])
@pytest.mark.parametrize("amount,expected_paid", [(200, 0), (1000, 0), (1200, 200)])
def test_payment_of_excluded_debt_cannot_pay_new_bill_twice(
    target, amount, expected_paid
):
    rows = build(
        opening="1000",
        flows=[
            event(date(2026, 9, 20), "-300"),
            event(date(2026, 10, 16), str(amount), target=target),
        ],
    )
    assert rows[1].statement_balance == 300
    assert rows[1].paid_amount == rows[1].settlement_cash_payments == expected_paid
    assert rows[1].excluded_carry_amount == 1000  # Closing snapshot is immutable.
    assert rows[2].statement_balance == 300 - expected_paid


def test_later_payments_do_not_rewrite_historical_curve_or_exclusion():
    flows = [
        event(date(2026, 9, 20), "-300"),
        event(date(2026, 10, 16), "200", target=SEP),
    ]
    before = build(opening="1000", flows=flows, as_of=OCT)[1]
    after = build(opening="1000", flows=flows)[1]
    assert before.statement_balance == after.statement_balance == 300
    assert before.daily_statement_balances == after.daily_statement_balances
    assert before.excluded_carry_amount == after.excluded_carry_amount == 1000


def test_restore_recomputes_full_balance_without_modifying_input():
    flows = [event(date(2026, 9, 20), "-3692.12")]
    disabled = build(flows=flows)
    restored = build(flows=flows, disabled=())
    assert disabled[1].statement_balance == D("3692.12")
    assert restored[1].statement_balance == D("4432.29")
    assert restored[1].previous_balance == D("740.17")
    assert disabled[0].statement_balance == restored[0].statement_balance


def test_repeated_boundaries_do_not_subtract_prior_carry_twice():
    rows = build(
        opening="1000",
        as_of=date(2026, 11, 17),
        disabled=(SEP, OCT),
        flows=[
            event(date(2026, 9, 20), "-300"),
            event(date(2026, 10, 20), "-200"),
            event(date(2026, 11, 16), "100", target=NOV),
        ],
    )
    assert [row.previous_balance for row in rows] == [1000, 0, 0, 200]
    assert [row.statement_balance for row in rows] == [1000, 300, 200, 100]
    assert rows[2].excluded_carry_amount == 1300
    assert rows[2].paid_amount == 100


@pytest.mark.parametrize("opening", ["-200", "0", "200"])
def test_signed_carry_is_reset_without_erasing_account_credit(opening):
    rows = build(opening=opening, flows=[event(date(2026, 9, 20), "-300")])
    assert rows[0].statement_balance == D(opening)
    assert rows[1].previous_balance == rows[1].daily_statement_balances[0] == 0
    assert rows[1].statement_balance == 300
    assert rows[1].excluded_carry_amount == D(opening)


def test_bank_confirmation_is_authoritative_and_reanchors_later_cycles():
    rows = build(
        opening="1000",
        confirmed={OCT: D(1250)},
        flows=[
            event(date(2026, 9, 20), "-300"),
            event(date(2026, 10, 16), "100", target=OCT),
        ],
    )
    assert rows[0].paid_amount == 100  # Confirmed bill reunites the old debt.
    assert rows[1].statement_balance == 1250
    assert rows[1].excluded_carry_amount == 0
    assert rows[1].ledger_difference == -50
    assert rows[2].statement_balance == 1150
    assert rows[2].previous_balance == 1250


def test_old_statement_correction_does_not_consume_new_statement_payment():
    rows = build(
        opening="1000",
        flows=[
            event(date(2026, 9, 20), "-300"),
            event(date(2026, 10, 16), "200", target=SEP, correction=True),
            event(date(2026, 10, 17), "100", target=OCT),
        ],
    )
    assert rows[1].paid_amount == rows[1].settlement_cash_payments == 100
    assert rows[2].statement_balance == 200


@pytest.mark.parametrize("currency", ["HKD", "JPY", "KWD"])
def test_repo_api_and_chat_share_adjusted_amount_without_second_exclusion(currency):
    import uuid

    from vestry.application.services.ledger_read_contract import (
        LedgerStatementHistoryItem,
    )
    from vestry.application.services.ledger_reads import LedgerReadService
    from vestry.ledger.models import CreditCardStatementModel
    from vestry.ledger.repositories.credit_card_statement import (
        CreditCardStatementRepository,
    )
    from vestry.presentation.schemas.accounts import CreditCardStatementResponse

    flows = [
        event(date(2026, 9, 20), "-300"),
        event(date(2026, 9, 21), "200", target=SEP),
    ]
    for flow in flows:
        flow["card_currency"] = currency
    drafts = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D(1000),
        first_cycle_start=date(2026, 8, 15),
        as_of=date(2026, 10, 17),
        flows=flows,
        currency=currency,
        carry_forward_disabled_closing_dates={SEP},
    )
    draft = drafts[1]
    row = CreditCardStatementModel(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        cycle_start_date=draft.cycle.cycle_start,
        closing_date=OCT,
        due_date=draft.cycle.due_date,
    )
    payload = CreditCardStatementRepository()._statement_to_dict(
        row, activity=draft, is_open=False, as_of=date(2026, 10, 17), currency=currency
    )
    api = CreditCardStatementResponse.model_validate(payload)
    assert (
        api.statement_balance == api.remaining_due == api.planned_payment_amount == 300
    )
    assert api.excluded_carry_amount == 800
    assert api.cycle_cash_payments == api.excluded_carry_settlement_amount == 200
    assert api.balance_basis_adjustment == 0
    assert sum(api.spending_progress.daily_payments) == 0
    assert (
        api.previous_balance
        + api.new_charges
        - api.payments_credits
        - api.balance_correction_amount
        + api.excluded_carry_settlement_amount
        - api.balance_basis_adjustment
    ) == api.statement_balance
    service = object.__new__(LedgerReadService)
    chat = LedgerStatementHistoryItem.model_validate(
        service._card_statement_history_item(
            payload, current_id=str(row.id), currency=currency
        )
    )
    assert (
        chat.statement_balance
        == chat.remaining_due
        == chat.planned_payment_amount
        == 300
    )
    assert chat.excluded_carry_settlement_amount == 200


def test_new_payment_cannot_settle_any_snapshot_before_intervening_reset():
    rows = build(
        opening="1000",
        as_of=date(2026, 11, 17),
        disabled=(OCT,),
        flows=[
            event(date(2026, 9, 20), "-300"),
            event(date(2026, 10, 20), "-200"),
            event(date(2026, 11, 16), "100", target=NOV),
        ],
    )
    assert rows[0].paid_amount == rows[1].paid_amount == 0
    assert rows[2].statement_balance == 200
    assert rows[2].paid_amount == 100


def test_same_day_cash_and_refund_allocation_is_independent_of_input_order():
    cash = event(date(2026, 10, 16), "200")
    refund = {**event(date(2026, 10, 16), "200"), "entry_kind": "income"}
    for credits in ([cash, refund], [refund, cash]):
        rows = build(opening="200", flows=[event(date(2026, 9, 20), "-300"), *credits])
        assert rows[1].paid_amount == 200
        assert rows[1].settlement_cash_payments == 0
        assert rows[2].statement_balance == 100
