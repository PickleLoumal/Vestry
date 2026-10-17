from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tests.support.card_statement_basis import (
    build_statement_drafts as _build_statement_drafts,
)
from vestry.ledger.services.credit_card_statements import (
    CardCycle,
    DraftStatement,
    classify_payment,
    compute_due_date,
    current_open_cycle,
    enumerate_closed_cycles,
    payment_progress,
    payment_progress_label,
    remaining_statement_due,
    resolve_payment_amount,
)


def build_statement_drafts(**kwargs):
    """Keep historical cycle fixtures focused on timing, not Posting plumbing."""
    currency = kwargs["currency"]
    card_id = str(kwargs.pop("account_id", "card"))
    posting_flows = []
    for flow in kwargs.get("flows", []):
        if "card_amount_signed" in flow:
            posting_flows.append(flow)
            continue
        amount = Decimal(str(flow["amount"]))
        is_credit = (
            str(flow.get("destination_account_id")) == card_id
            or str(flow.get("type") or "").lower() == "income"
        )
        posting_flows.append(
            {
                "date": flow["date"],
                "card_amount_signed": amount if is_credit else -amount,
                "card_currency": currency,
                "entry_kind": flow.get("entry_kind"),
                "source_type": flow.get("source_type"),
            }
        )
    kwargs["flows"] = posting_flows
    return _build_statement_drafts(**kwargs)


@pytest.mark.parametrize("payment", [Decimal("800"), Decimal("1200")])
def test_correction_changes_forecast_without_becoming_cash_credit_or_spend(payment):
    correction = Decimal("1000") - payment
    flows = [
        {
            "date": date(2026, 7, 20),
            "card_amount_signed": payment,
            "card_currency": "HKD",
            "entry_kind": "transfer",
        },
        {
            "date": date(2026, 7, 20),
            "card_amount_signed": correction,
            "card_currency": "HKD",
            "entry_kind": "reconciliation",
        },
        {
            "date": date(2026, 7, 21),
            "card_amount_signed": Decimal("-50"),
            "card_currency": "HKD",
            "entry_kind": "expense",
        },
    ]
    kwargs = {
        "statement_day": 30,
        "payment_due_day": 10,
        "opening_owed": Decimal("1000"),
        "first_cycle_start": date(2026, 6, 30),
        "currency": "HKD",
    }
    current = _build_statement_drafts(**kwargs, flows=flows, as_of=date(2026, 7, 22))[0]
    assert current.is_open
    assert current.statement_balance == Decimal("50")
    assert current.new_charges == Decimal("50")
    assert sum(current.daily_charges) == current.new_charges
    assert current.daily_charges[-2:] == (Decimal("50"), Decimal(0))
    assert current.cash_payments == payment
    assert current.statement_credits == 0
    assert current.balance_correction_amount == correction
    next_cycle = _build_statement_drafts(
        **kwargs, flows=flows, as_of=date(2026, 8, 20)
    )[-1]
    assert next_cycle.previous_balance == Decimal("50")
    # A void removes the posting from the current journal projection.
    without_correction = _build_statement_drafts(
        **kwargs,
        flows=[flows[0], flows[2]],
        as_of=date(2026, 8, 20),
    )[-1]
    assert without_correction.previous_balance == Decimal("1050") - payment


def test_compute_due_date_rolls_to_next_month_when_due_day_before_closing() -> None:
    assert compute_due_date(date(2026, 5, 16), 8) == date(2026, 6, 8)


def test_compute_due_date_uses_the_next_configured_day_after_closing() -> None:
    assert compute_due_date(date(2026, 5, 12), 28) == date(2026, 5, 28)
    assert compute_due_date(date(2026, 6, 14), 8) == date(2026, 7, 8)
    assert compute_due_date(date(2026, 6, 14), 14) == date(2026, 7, 14)


def test_compute_due_date_clamps_to_month_length() -> None:
    assert compute_due_date(date(2026, 2, 12), 31) == date(2026, 2, 28)
    assert compute_due_date(date(2026, 2, 28), 31) == date(2026, 3, 31)


def test_current_open_cycle_matches_existing_window_semantics() -> None:
    cyc = current_open_cycle(
        statement_day=16,
        payment_due_day=8,
        as_of=date(2026, 4, 28),
    )
    assert isinstance(cyc, CardCycle)
    assert cyc.cycle_start == date(2026, 4, 16)
    assert cyc.closing_date == date(2026, 5, 16)
    assert cyc.due_date == date(2026, 6, 8)


def test_current_open_cycle_advances_on_exact_closing_date() -> None:
    cyc = current_open_cycle(
        statement_day=16,
        payment_due_day=8,
        as_of=date(2026, 5, 16),
    )
    assert cyc.cycle_start == date(2026, 5, 16)
    assert cyc.closing_date == date(2026, 6, 16)
    assert cyc.due_date == date(2026, 7, 8)


def test_build_statement_drafts_starts_new_schedule_after_preserved_closing() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=28,
        payment_due_day=25,
        opening_owed=Decimal("400.00"),
        as_of=date(2026, 7, 20),
        flows=[],
        account_id="card",
        first_cycle_start=date(2026, 7, 16),
    )

    assert len(drafts) == 1
    assert drafts[0].cycle.cycle_start == date(2026, 7, 16)
    assert drafts[0].cycle.closing_date == date(2026, 7, 28)


def test_enumerate_closed_cycles_returns_only_cycles_closed_on_or_before_as_of() -> (
    None
):
    cycles = enumerate_closed_cycles(
        statement_day=16,
        payment_due_day=8,
        first_cycle_start=date(2026, 1, 16),
        as_of=date(2026, 4, 28),
    )
    assert [c.closing_date for c in cycles] == [
        date(2026, 2, 16),
        date(2026, 3, 16),
        date(2026, 4, 16),
    ]
    assert cycles[0].cycle_start == date(2026, 1, 16)
    assert cycles[-1].due_date == date(2026, 5, 8)


@pytest.mark.parametrize("balance", ["0", "300", "900"])
@pytest.mark.parametrize("issuer_minimum", [None, Decimal("500")])
def test_minimum_comes_from_statement_and_is_capped_by_balance(balance, issuer_minimum):
    closing = date(2026, 9, 14)
    statement = build_statement_drafts(
        currency="HKD",
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal(balance),
        as_of=date(2026, 9, 15),
        flows=[],
        first_cycle_start=date(2026, 8, 14),
        confirmed_minimums_by_closing_date=(
            {} if issuer_minimum is None else {closing: issuer_minimum}
        ),
    )[0]
    expected = min(Decimal(balance), issuer_minimum or Decimal(0))
    assert statement.minimum_payment_due == expected


def test_resolve_payment_amount_modes() -> None:
    assert resolve_payment_amount(
        minimum_paid_amount=Decimal("0"),
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        currency="HKD",
    ) == Decimal("500.00")
    assert resolve_payment_amount(
        minimum_paid_amount=Decimal("0"),
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        currency="HKD",
    ) == Decimal("2000.00")
    assert resolve_payment_amount(
        minimum_paid_amount=Decimal("0"),
        mode="custom",
        custom_amount=Decimal("1234.5"),
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        currency="HKD",
    ) == Decimal("1234.50")


@pytest.mark.parametrize(
    ("currency", "amount"),
    [
        ("JPY", Decimal("1234")),
        ("KWD", Decimal("1.234")),
        ("CLF", Decimal("1.2345")),
    ],
)
def test_custom_card_payment_preserves_iso_minor_units(
    currency: str,
    amount: Decimal,
) -> None:
    assert (
        resolve_payment_amount(
            minimum_paid_amount=Decimal("0"),
            mode="custom",
            custom_amount=amount,
            minimum_due=Decimal("0"),
            statement_balance=amount,
            currency=currency,
        )
        == amount
    )


def test_custom_card_payment_rejects_invalid_jpy_fraction() -> None:
    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        resolve_payment_amount(
            minimum_paid_amount=Decimal("0"),
            mode="custom",
            custom_amount=Decimal("1234.5"),
            minimum_due=Decimal("0"),
            statement_balance=Decimal("2000"),
            currency="JPY",
        )


def test_statement_draft_preserves_kwd_three_decimal_amounts() -> None:
    drafts = build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("0"),
        confirmed_minimums_by_closing_date={date(2026, 5, 14): Decimal("0.500")},
        as_of=date(2026, 5, 31),
        flows=[
            {
                "date": date(2026, 4, 20),
                "type": "expense",
                "amount": Decimal("1.234"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            }
        ],
        account_id="card",
        first_cycle_start=date(2026, 4, 14),
        currency="KWD",
    )

    statement = next(d for d in drafts if d.cycle.closing_date == date(2026, 5, 14))
    assert statement.new_charges == Decimal("1.234")
    assert statement.statement_balance == Decimal("1.234")
    assert statement.minimum_payment_due == Decimal("0.500")


def test_resolve_payment_amount_uses_remaining_due_after_partial_payment() -> None:
    assert remaining_statement_due(
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("1700"),
        currency="HKD",
    ) == Decimal("300.00")
    assert resolve_payment_amount(
        minimum_paid_amount=Decimal("1700"),
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("1700"),
        currency="HKD",
    ) == Decimal("300.00")
    assert resolve_payment_amount(
        minimum_paid_amount=Decimal("1700"),
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("1700"),
        currency="HKD",
    ) == Decimal("0.00")
    assert resolve_payment_amount(
        minimum_paid_amount=Decimal("1700"),
        mode="custom",
        custom_amount=Decimal("250"),
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("1700"),
        currency="HKD",
    ) == Decimal("250.00")
    assert resolve_payment_amount(
        minimum_paid_amount=Decimal("2000"),
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("2000"),
        currency="HKD",
    ) == Decimal("0.00")


def test_classify_payment_over_exact_under() -> None:
    assert (
        classify_payment(
            paid_amount=Decimal("2000"),
            statement_balance=Decimal("2000"),
            currency="HKD",
        )
        == "exact"
    )
    assert (
        classify_payment(
            paid_amount=Decimal("3000"),
            statement_balance=Decimal("2000"),
            currency="HKD",
        )
        == "over"
    )
    assert (
        classify_payment(
            paid_amount=Decimal("1500"),
            statement_balance=Decimal("2000"),
            currency="HKD",
        )
        == "under"
    )


def test_payment_progress_label_reports_overpaid_percent() -> None:
    overpaid = payment_progress(
        paid_amount=Decimal("4558.67"),
        statement_balance=Decimal("2524.38"),
        currency="HKD",
    )
    paid = payment_progress(
        paid_amount=Decimal("1500.00"),
        statement_balance=Decimal("2000.00"),
        currency="HKD",
    )

    assert (
        payment_progress_label(
            paid_amount=Decimal("4558.67"),
            statement_balance=Decimal("2524.38"),
            currency="HKD",
        )
        == "81% overpaid"
    )
    assert overpaid.label == "81% overpaid"
    assert overpaid.kind == "overpaid"
    assert overpaid.paid_percent == 100
    assert overpaid.overpaid_percent == 81
    assert (
        payment_progress_label(
            paid_amount=Decimal("1500.00"),
            statement_balance=Decimal("2000.00"),
            currency="HKD",
        )
        == "75% paid"
    )
    assert paid.label == "75% paid"
    assert paid.kind == "paid"
    assert paid.paid_percent == 75
    assert paid.overpaid_percent == 0


def test_build_statement_drafts_carries_unpaid_principal_forward() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("1000.00"),
        confirmed_minimums_by_closing_date={date(2026, 2, 16): Decimal("400.00")},
        as_of=date(2026, 3, 1),
        flows=[
            {
                "date": date(2026, 2, 20),
                "type": "expense",
                "amount": Decimal("500.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 1, 16),
    )
    feb = next(d for d in drafts if d.cycle.closing_date == date(2026, 2, 16))
    assert isinstance(feb, DraftStatement)
    assert feb.previous_balance == Decimal("1000.00")
    assert feb.new_charges == Decimal("0.00")
    assert feb.statement_balance == Decimal("1000.00")
    assert feb.minimum_payment_due == Decimal("400.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.previous_balance == Decimal("1000.00")
    assert open_draft.new_charges == Decimal("500.00")
    assert open_draft.statement_balance == Decimal("1500.00")


def test_installment_reclassification_is_not_reported_as_cash_payment() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("3000.00"),
        as_of=date(2026, 5, 31),
        flows=[
            {
                "date": date(2026, 4, 20),
                "type": "transfer",
                "amount": Decimal("3000.00"),
                "source_account_id": "installment-contra",
                "destination_account_id": "card",
                "entry_kind": "transfer",
                "source_type": "installment",
            }
        ],
        account_id="card",
        first_cycle_start=date(2026, 4, 14),
    )

    statement = next(d for d in drafts if d.cycle.closing_date == date(2026, 5, 14))
    assert statement.statement_balance == Decimal("0.00")
    assert statement.cash_payments == Decimal("0.00")
    assert statement.paid_amount == Decimal("0.00")
    assert statement.statement_credits == Decimal("3000.00")


def test_build_statement_drafts_charge_in_grace_window_belongs_to_next_cycle() -> None:
    # A purchase dated in [closing, due] is billed by the NEXT cycle, not the
    # one that just closed (spec: billed after grace).
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("0.00"),
        as_of=date(2026, 5, 31),
        flows=[
            {
                "date": date(2026, 5, 20),
                "type": "expense",
                "amount": Decimal("300.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 4, 16),
    )

    may_statement = next(d for d in drafts if d.cycle.closing_date == date(2026, 5, 16))
    assert may_statement.new_charges == Decimal("0.00")
    assert may_statement.statement_balance == Decimal("0.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.new_charges == Decimal("300.00")
    assert open_draft.statement_balance == Decimal("300.00")


def test_chart_payments_include_billing_and_grace_dates_but_not_credits():
    def flow(day, amount, kind, **extra):
        return {
            "date": day,
            "card_amount_signed": Decimal(amount),
            "card_currency": "HKD",
            "entry_kind": kind,
            **extra,
        }

    drafts = _build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal(0),
        first_cycle_start=date(2026, 9, 14),
        as_of=date(2026, 11, 10),
        currency="HKD",
        flows=[
            flow(date(2026, 9, 20), "-500", "expense"),
            flow(date(2026, 9, 28), "100", "credit_card_payment"),
            flow(date(2026, 9, 28), "25", "income"),
            flow(date(2026, 9, 28), "30", "reconciliation"),
            flow(date(2026, 9, 28), "40", "transfer", source_type="installment"),
            flow(date(2026, 10, 16), "200", "transfer"),
            flow(date(2026, 11, 8), "50", "fx_exchange"),
            flow(date(2026, 11, 9), "80", "transfer"),
        ],
    )
    draft = next(d for d in drafts if d.cycle.closing_date == date(2026, 10, 14))
    assert len(draft.daily_payments) == 56
    assert draft.daily_payments[14] == 100
    assert draft.daily_payments[32] == 200
    assert draft.daily_payments[-1] == 50
    assert sum(draft.daily_payments) == 350
    assert draft.new_charges == 500
    assert len(draft.daily_statement_balances) == 31
    assert draft.daily_statement_balances[0] == 0
    assert draft.daily_statement_balances[6] == 500
    assert draft.daily_statement_balances[14] == 305
    assert draft.daily_statement_balances[-1] == draft.statement_balance == 305


def test_chart_statement_balances_use_canonical_snapshots_and_confirmations():
    from datetime import timedelta

    start = date(2026, 9, 14)
    closing = date(2026, 10, 14)
    # Opening coverage starts after the chart; the canonical balance includes
    # historical postings embedded in its opening snapshot, not a sum of flows.
    balances = {
        start + timedelta(days=i): None if i < 2 else Decimal(-1000 + i)
        for i in range(34)
    }
    drafts = _build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal(0),
        first_cycle_start=start,
        as_of=date(2026, 10, 17),
        currency="HKD",
        flows=[],
        ledger_balances_by_date=balances,
        confirmed_balances_by_closing_date={closing: Decimal("900")},
    )
    issued, upcoming = drafts
    assert issued.daily_statement_balances[:3] == (None, None, Decimal(998))
    assert issued.daily_statement_balances[-2:] == (Decimal(971), Decimal(900))
    # The issuer difference carries forward once, without rewriting earlier days.
    assert upcoming.daily_statement_balances[1] == Decimal(899)
    assert upcoming.daily_statement_balances[-1] == upcoming.statement_balance == 897


@pytest.mark.parametrize("currency", ["HKD", "USD"])
def test_chart_bound_payments_only_appear_on_their_statement(currency):
    sept = date(2026, 9, 14)
    oct_ = date(2026, 10, 14)
    nov = date(2026, 11, 14)
    flows = [
        {
            "date": date(2026, 9, 27),
            "card_amount_signed": Decimal("4738.09"),
            "card_currency": currency,
            "entry_kind": "credit_card_payment",
            "payment_closing_date": sept,
            "transaction_id": "prior-payment",
        },
        {
            "date": date(2026, 10, 17),
            "card_amount_signed": Decimal("5800.39"),
            "card_currency": currency,
            "entry_kind": "credit_card_payment",
            "payment_closing_date": oct_,
            "transaction_id": "current-payment",
        },
        {
            "date": date(2026, 10, 16),
            "card_amount_signed": Decimal("-218"),
            "card_currency": currency,
            "entry_kind": "expense",
            "transaction_id": "new-charge",
        },
    ]
    rows = _build_statement_drafts(
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("10538.48"),
        first_cycle_start=date(2026, 8, 14),
        as_of=date(2026, 10, 17),
        currency=currency,
        flows=flows,
    )
    by_date = {row.cycle.closing_date: row for row in rows}
    assert sum(by_date[sept].daily_payments) == Decimal("4738.09")
    assert sum(by_date[oct_].daily_payments) == Decimal("5800.39")
    assert sum(by_date[nov].daily_payments) == 0
    assert by_date[oct_].daily_payments[
        (date(2026, 10, 17) - by_date[oct_].cycle.cycle_start).days
    ] == Decimal("5800.39")
    # Posting-date balance still includes the prior bill's payment.
    assert by_date[nov].statement_balance == Decimal("218")
    assert by_date[nov].daily_statement_balances[-1] == Decimal("218")
    assert "current-payment" in by_date[oct_].credit_transaction_ids
    assert "current-payment" not in by_date[nov].credit_transaction_ids
