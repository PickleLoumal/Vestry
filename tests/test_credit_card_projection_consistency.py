from datetime import date
from decimal import Decimal as D

import pytest

from vestry.ledger.services.credit_card_statements import build_statement_drafts


def project(flows, *, confirmed=None, currency="HKD"):
    return build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D("1000"),
        minimum_payment_fixed_amount=None,
        as_of=date(2026, 10, 20),
        first_cycle_start=date(2026, 8, 14),
        currency=currency,
        flows=flows,
        confirmed_balances_by_closing_date=confirmed,
    )


def flow(id, amount, *, kind="transfer", target=None, correction=None):
    return {
        "transaction_id": id,
        "date": date(2026, 9, 27),
        "card_amount_signed": D(amount),
        "card_currency": "HKD",
        "entry_kind": kind,
        "payment_closing_date": target,
        "correction_closing_date": correction,
    }


@pytest.mark.parametrize("payment,correction", [("800", "200"), ("1200", "-200")])
def test_closed_reconciliation_and_delete_use_one_projection(payment, correction):
    target = date(2026, 9, 14)
    activities = [
        flow("payment", payment, target=target),
        flow("correction", correction, kind="reconciliation", correction=target),
        flow("purchase", "-300", kind="expense"),
    ]
    september, october, november = project(activities)
    assert september.statement_balance == september.paid_amount == D(payment)
    assert october.credit_transaction_ids == ("payment",)
    assert september.correction_transaction_ids == ("correction",)
    assert october.previous_balance == D(payment)
    assert october.statement_balance == november.previous_balance == 300
    assert october.charge_transaction_ids == ("purchase",)
    assert not october.correction_transaction_ids
    # Voiding a correction removes its posting from the canonical read view.
    removed = project([activities[0], activities[2]])
    assert removed[0].statement_balance == 1000
    assert removed[1].previous_balance == 1000
    assert removed[1].statement_balance == max(D("1300") - D(payment), 0)


@pytest.mark.parametrize(
    "currency,payment,correction",
    [("JPY", "800", "200"), ("KWD", "800.123", "199.877")],
)
def test_targeted_correction_preserves_currency_precision(
    currency, payment, correction
):
    target = date(2026, 9, 14)
    activities = [
        flow("p", payment, target=target),
        flow("r", correction, kind="reconciliation", correction=target),
    ]
    for item in activities:
        item["card_currency"] = currency
    results = project(activities, currency=currency)
    assert results[0].statement_balance == D(payment)
    assert results[0].paid_amount == D(payment)
    assert results[1].previous_balance == D(payment)
    assert results[1].statement_balance == 0


def test_confirmed_amount_survives_incomplete_import_but_payment_does_not_freeze():
    target = date(2026, 9, 14)
    base = {target: D("1200")}
    activities = [
        flow("p", "800", target=target),
        flow("r", "400", kind="reconciliation", correction=target),
    ]
    before = project([], confirmed=base)[0]
    after = project(activities, confirmed=base)
    assert before.statement_balance == 1200
    assert after[0].statement_balance == after[0].paid_amount == 800
    assert after[1].previous_balance == 800
    assert after[1].statement_balance == 0
    deleted = project(activities[:1], confirmed=base)
    assert deleted[0].statement_balance == 1200
    assert deleted[1].previous_balance == 1200
    assert deleted[1].statement_balance == 400


def test_explicit_late_payment_preserves_date_owned_cash_and_historical_amount():
    item = flow("late", "300", target=date(2026, 9, 14))
    item["date"] = date(2026, 10, 12)
    statements = project([item])
    assert statements[0].cash_payments == 0
    assert statements[0].paid_amount == 300
    assert statements[0].statement_balance == statements[1].previous_balance == 1000
    assert statements[1].cash_payments == 300
    assert statements[1].statement_balance == 700
    assert statements[1].paid_amount == 0
