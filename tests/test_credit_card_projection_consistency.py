from datetime import date
from decimal import Decimal as D

import pytest

from tests.support.card_statement_basis import build_statement_drafts


def project(flows, *, confirmed=None, currency="HKD"):
    return build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=D("1000"),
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
        "settlement_closing_date": correction,
    }


@pytest.mark.parametrize(
    "payment_date",
    [date(2026, 9, 10), date(2026, 9, 28), date(2026, 10, 17), date(2026, 11, 10)],
)
def test_payment_binding_owns_display_once_without_moving_posted_money(payment_date):
    def build(target):
        return build_statement_drafts(
            statement_day=14,
            payment_due_day=8,
            opening_owed=D("10000"),
            as_of=date(2026, 11, 20),
            first_cycle_start=date(2026, 8, 14),
            currency="HKD",
            flows=[
                {**flow("payment", "1000", target=target), "date": payment_date},
                # A refund with target metadata must still follow its posting date.
                {
                    **flow("refund", "40", kind="income", target=target),
                    "date": payment_date,
                },
            ],
        )

    dated = build(None)
    bound = build(date(2026, 10, 14))
    owner = next(d for d in bound if "payment" in d.credit_transaction_ids)
    assert owner.cycle.closing_date == date(2026, 10, 14)
    assert owner.activity_amounts["payment"] == D("1000")
    assert sum("payment" in d.credit_transaction_ids for d in bound) == 1
    assert [d.cycle for d in bound if "refund" in d.credit_transaction_ids] == [
        d.cycle for d in dated if "refund" in d.credit_transaction_ids
    ]
    for before, after in zip(dated, bound, strict=True):
        for field in (
            "statement_balance",
            "previous_balance",
            "settled_amount",
            "cycle_cash_payments",
            "cash_paid_amount",
            "payments_credits",
            "daily_statement_balances",
        ):
            assert getattr(before, field) == getattr(after, field), field
        # Binding changes the chart's display ownership, not posted money.
        expected = (
            D("1000")
            if after.cycle.closing_date == date(2026, 10, 14)
            and after.cycle.cycle_start <= payment_date <= after.cycle.due_date
            else D(0)
        )
        assert sum(after.daily_payments) == expected


def test_unknown_payment_binding_falls_back_to_posting_cycle():
    drafts = project([flow("payment", "1000", target=date(2030, 1, 14))])
    owner = next(d for d in drafts if "payment" in d.credit_transaction_ids)
    assert owner.cycle.closing_date == date(2026, 10, 14)


@pytest.mark.parametrize("payment,correction", [("800", "200"), ("1200", "-200")])
def test_closed_reconciliation_and_delete_use_one_projection(payment, correction):
    target = date(2026, 9, 14)
    activities = [
        flow("payment", payment, target=target),
        flow("correction", correction, kind="reconciliation", correction=target),
        flow("purchase", "-300", kind="expense"),
    ]
    september, october, november = project(activities)
    assert september.statement_balance == september.settled_amount == 1000
    assert september.credit_transaction_ids == ("payment",)
    assert not october.credit_transaction_ids
    assert october.cycle_cash_payments == D(payment)
    assert not september.correction_transaction_ids
    assert october.previous_balance == 1000
    assert october.statement_balance == november.previous_balance == 300
    assert october.charge_transaction_ids == ("purchase",)
    assert october.correction_transaction_ids == ("correction",)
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
    assert results[0].statement_balance == 1000
    assert results[0].settled_amount == 1000
    assert results[1].previous_balance == 1000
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
    assert after[0].statement_balance == after[0].settled_amount == 1200
    assert after[1].previous_balance == 1200
    assert after[1].statement_balance == 0
    deleted = project(activities[:1], confirmed=base)
    assert deleted[0].statement_balance == 1200
    assert deleted[1].previous_balance == 1200
    assert deleted[1].statement_balance == 400


def test_explicit_late_payment_preserves_date_owned_cash_and_historical_amount():
    item = flow("late", "300", target=date(2026, 9, 14))
    item["date"] = date(2026, 10, 12)
    statements = project([item])
    assert statements[0].cycle_cash_payments == 0
    assert statements[0].cash_paid_amount == statements[0].settled_amount == 300
    assert sum(statements[0].daily_payments) == 0
    assert statements[0].statement_balance == statements[1].previous_balance == 1000
    assert statements[1].cycle_cash_payments == 300
    assert statements[1].statement_balance == 700
    assert statements[1].settled_amount == 0
