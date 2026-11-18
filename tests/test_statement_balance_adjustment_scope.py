from datetime import date
from decimal import Decimal

import pytest

from tests.support.card_statement_basis import build_statement_drafts


@pytest.mark.parametrize("currency", ["HKD", "JPY"])
@pytest.mark.parametrize("imported", [False, True])
def test_account_adjustment_does_not_settle_a_confirmed_statement(currency, imported):
    drafts = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("1000"),
        first_cycle_start=date(2026, 8, 14),
        as_of=date(2026, 10, 13),
        currency=currency,
        confirmed_balances_by_closing_date={date(2026, 9, 14): Decimal("1000")},
        flows=[
            {
                "date": date(2026, 10, 12),
                "card_amount_signed": Decimal("1000"),
                "card_currency": currency,
                "entry_kind": "income" if imported else "reconciliation",
                "record_kind": "balance_adjustment" if imported else "transaction",
            }
        ],
    )
    september = next(d for d in drafts if d.cycle.closing_date == date(2026, 9, 14))
    assert september.statement_balance == Decimal("1000")
    assert september.settled_amount == 0
    assert september.cash_paid_amount == 0


def test_statement_bound_adjustment_settles_only_its_own_statement():
    drafts = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("1000"),
        first_cycle_start=date(2026, 7, 14),
        as_of=date(2026, 10, 13),
        currency="HKD",
        confirmed_balances_by_closing_date={
            date(2026, 8, 14): Decimal("1000"),
            date(2026, 9, 14): Decimal("1000"),
        },
        flows=[
            {
                "date": date(2026, 10, 12),
                "card_amount_signed": Decimal("1000"),
                "card_currency": "HKD",
                "entry_kind": "reconciliation",
                "settlement_closing_date": date(2026, 9, 14),
            }
        ],
    )
    by_date = {d.cycle.closing_date: d for d in drafts}
    assert by_date[date(2026, 8, 14)].settled_amount == 0
    assert by_date[date(2026, 9, 14)].settled_amount == Decimal("1000")
