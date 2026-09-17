from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.ledger.services.credit_card_statements import (
    CardCycle,
    DraftStatement,
    classify_payment,
    compute_due_date,
    compute_minimum_payment,
    current_open_cycle,
    enumerate_closed_cycles,
    payment_progress,
    payment_progress_label,
    remaining_statement_due,
    resolve_payment_amount,
)
from vestry.ledger.services.credit_card_statements import (
    build_statement_drafts as _build_statement_drafts,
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
        "minimum_payment_fixed_amount": None,
        "first_cycle_start": date(2026, 6, 30),
        "currency": "HKD",
    }
    current = _build_statement_drafts(**kwargs, flows=flows, as_of=date(2026, 7, 22))[0]
    assert current.is_open
    assert current.statement_balance - current.cash_payments == Decimal("50")
    assert current.new_charges == Decimal("50")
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


def test_card_posting_controls_cross_currency_payment_and_manual_close_boundary() -> (
    None
):
    drafts = _build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("0"),
        minimum_payment_fixed_amount=Decimal("0"),
        as_of=date(2026, 5, 20),
        first_cycle_start=date(2026, 4, 16),
        manual_close_dates_by_closing_date={
            date(2026, 5, 16): date(2026, 5, 10)
        },
        flows=[
            {
                "date": date(2026, 4, 20),
                "card_amount_signed": Decimal("-1200"),
                "card_currency": "HKD",
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 5, 8),
                "card_amount_signed": Decimal("780"),
                "card_currency": "HKD",
                "entry_kind": "credit_card_payment",
            },
            {
                "date": date(2026, 5, 11),
                "card_amount_signed": Decimal("390"),
                "card_currency": "HKD",
                "entry_kind": "credit_card_payment",
            },
        ],
    )

    assert drafts[0].cash_payments == Decimal("780.00")
    assert drafts[1].cash_payments == Decimal("390.00")
    assert drafts[1].statement_balance == Decimal("420.00")


def test_build_statement_drafts_starts_new_schedule_after_preserved_closing() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=28,
        payment_due_day=25,
        opening_owed=Decimal("400.00"),
        minimum_payment_fixed_amount=Decimal("100.00"),
        minimum_payment_rule="fixed_amount",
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


def test_compute_minimum_payment_unset_rule_defaults_to_full_remaining() -> None:
    # No rule => issuer_default => full remaining (NOT min(balance, fixed)),
    # matching the frontend null -> issuer_default normalization.
    assert compute_minimum_payment(
        Decimal("900.00"), Decimal("500.00"), currency="HKD"
    ) == Decimal("900.00")
    assert compute_minimum_payment(
        Decimal("300.00"), Decimal("500.00"), currency="HKD"
    ) == Decimal("300.00")
    assert compute_minimum_payment(
        Decimal("0.00"), Decimal("500.00"), currency="HKD"
    ) == Decimal("0.00")


def test_compute_minimum_payment_issuer_default_pays_full_remaining() -> None:
    # issuer_default => full remaining, regardless of any fixed amount
    assert compute_minimum_payment(
        Decimal("900.00"),
        Decimal("0.00"),
        minimum_payment_rule="issuer_default",
        currency="HKD",
    ) == Decimal("900.00")
    assert compute_minimum_payment(
        Decimal("900.00"),
        Decimal("500.00"),
        minimum_payment_rule="issuer_default",
        currency="HKD",
    ) == Decimal("900.00")


def test_compute_minimum_payment_fixed_amount_caps_at_remaining() -> None:
    assert compute_minimum_payment(
        Decimal("900.00"),
        Decimal("500.00"),
        minimum_payment_rule="fixed_amount",
        currency="HKD",
    ) == Decimal("500.00")
    assert compute_minimum_payment(
        Decimal("300.00"),
        Decimal("500.00"),
        minimum_payment_rule="fixed_amount",
        currency="HKD",
    ) == Decimal("300.00")


def test_resolve_payment_amount_modes() -> None:
    assert resolve_payment_amount(
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        currency="HKD",
    ) == Decimal("500.00")
    assert resolve_payment_amount(
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        currency="HKD",
    ) == Decimal("2000.00")
    assert resolve_payment_amount(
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
    assert resolve_payment_amount(
        mode="custom",
        custom_amount=amount,
        minimum_due=Decimal("0"),
        statement_balance=amount,
        currency=currency,
    ) == amount


def test_custom_card_payment_rejects_invalid_jpy_fraction() -> None:
    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        resolve_payment_amount(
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
        minimum_payment_fixed_amount=Decimal("0.500"),
        minimum_payment_rule="fixed_amount",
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
        mode="full",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("1700"),
        currency="HKD",
    ) == Decimal("300.00")
    assert resolve_payment_amount(
        mode="minimum",
        custom_amount=None,
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("1700"),
        currency="HKD",
    ) == Decimal("0.00")
    assert resolve_payment_amount(
        mode="custom",
        custom_amount=Decimal("250"),
        minimum_due=Decimal("500"),
        statement_balance=Decimal("2000"),
        paid_amount=Decimal("1700"),
        currency="HKD",
    ) == Decimal("250.00")
    assert resolve_payment_amount(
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


def test_build_statement_drafts_issuer_default_minimum_is_full_remaining() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("1000.00"),
        minimum_payment_fixed_amount=None,
        minimum_payment_rule="issuer_default",
        as_of=date(2026, 3, 1),
        flows=[],
        account_id="card",
        first_cycle_start=date(2026, 1, 16),
    )
    feb = next(d for d in drafts if d.cycle.closing_date == date(2026, 2, 16))
    assert feb.statement_balance == Decimal("1000.00")
    assert feb.minimum_payment_due == Decimal("1000.00")


def test_build_statement_drafts_carries_unpaid_principal_forward() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("1000.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        minimum_payment_rule="fixed_amount",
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


def test_build_statement_drafts_can_disable_positive_debt_carry_forward() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("1000.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        minimum_payment_rule="fixed_amount",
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
        carry_forward_disabled_closing_dates={date(2026, 2, 16)},
    )

    feb = next(d for d in drafts if d.cycle.closing_date == date(2026, 2, 16))
    assert feb.statement_balance == Decimal("1000.00")
    assert feb.paid_amount == Decimal("0.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.previous_balance == Decimal("0.00")
    assert open_draft.new_charges == Decimal("500.00")
    assert open_draft.statement_balance == Decimal("500.00")


def test_build_statement_drafts_separates_cash_payments_and_statement_credits() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("0.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 5, 31),
        flows=[
            {
                "date": date(2026, 4, 14),
                "type": "expense",
                "amount": Decimal("1000.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 5, 14),
                "type": "expense",
                "amount": Decimal("500.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 4, 20),
                "type": "transfer",
                "amount": Decimal("1200.00"),
                "source_account_id": "checking",
                "destination_account_id": "card",
                "entry_kind": "transfer",
            },
            {
                "date": date(2026, 5, 13),
                "type": "income",
                "amount": Decimal("25.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "income",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 4, 14),
    )

    statement = next(d for d in drafts if d.cycle.closing_date == date(2026, 5, 14))
    assert statement.new_charges == Decimal("1500.00")
    assert statement.statement_balance == Decimal("1475.00")
    assert statement.payments_credits == Decimal("1225.00")
    assert statement.paid_amount == Decimal("1200.00")
    assert statement.cash_payments == Decimal("1200.00")
    assert statement.statement_credits == Decimal("25.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.previous_balance == Decimal("275.00")


def test_installment_reclassification_is_not_reported_as_cash_payment() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("3000.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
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


def test_build_statement_drafts_carries_overpayment_credit_forward() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("1000.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 3, 1),
        flows=[
            {
                "date": date(2026, 2, 20),
                "type": "transfer",
                "amount": Decimal("1200.00"),
                "source_account_id": "checking",
                "destination_account_id": "card",
                "entry_kind": "transfer",
            },
            {
                "date": date(2026, 2, 22),
                "type": "expense",
                "amount": Decimal("150.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 1, 16),
    )

    feb = next(d for d in drafts if d.cycle.closing_date == date(2026, 2, 16))
    assert feb.payments_credits == Decimal("1200.00")
    # statement_balance is gross (B); overpayment shows via paid_amount + the
    # signed remaining that carries forward as the next previous_balance.
    assert feb.statement_balance == Decimal("1000.00")
    assert feb.paid_amount == Decimal("1200.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.previous_balance == Decimal("-200.00")
    assert open_draft.payments_credits == Decimal("0.00")
    assert open_draft.new_charges == Decimal("150.00")
    assert open_draft.statement_balance == Decimal("0.00")
    assert open_draft.minimum_payment_due == Decimal("0.00")


def test_build_statement_drafts_can_disable_overpaid_credit_carry_forward() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("1000.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 3, 1),
        flows=[
            {
                "date": date(2026, 2, 20),
                "type": "transfer",
                "amount": Decimal("1200.00"),
                "source_account_id": "checking",
                "destination_account_id": "card",
                "entry_kind": "transfer",
            },
            {
                "date": date(2026, 2, 22),
                "type": "expense",
                "amount": Decimal("150.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 1, 16),
        carry_forward_disabled_closing_dates={date(2026, 2, 16)},
    )

    feb = next(d for d in drafts if d.cycle.closing_date == date(2026, 2, 16))
    assert feb.statement_balance == Decimal("1000.00")
    assert feb.paid_amount == Decimal("1200.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.previous_balance == Decimal("0.00")
    assert open_draft.new_charges == Decimal("150.00")
    assert open_draft.statement_balance == Decimal("150.00")


def test_build_statement_drafts_applies_post_closing_payment_to_previous() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("0.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 5, 31),
        flows=[
            {
                "date": date(2026, 5, 10),
                "type": "expense",
                "amount": Decimal("1000.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 5, 26),
                "type": "transfer",
                "amount": Decimal("600.00"),
                "source_account_id": "checking",
                "destination_account_id": "card",
                "entry_kind": "transfer",
            },
            {
                "date": date(2026, 5, 27),
                "type": "expense",
                "amount": Decimal("200.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 4, 16),
    )

    may_statement = next(d for d in drafts if d.cycle.closing_date == date(2026, 5, 16))
    assert may_statement.new_charges == Decimal("1000.00")
    assert may_statement.payments_credits == Decimal("600.00")
    # gross billed (B); the 600 grace payment carries the 400 remaining forward
    assert may_statement.statement_balance == Decimal("1000.00")
    assert may_statement.paid_amount == Decimal("600.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.previous_balance == Decimal("400.00")
    assert open_draft.new_charges == Decimal("200.00")
    assert open_draft.payments_credits == Decimal("0.00")
    assert open_draft.statement_balance == Decimal("600.00")


def test_build_statement_drafts_late_payment_settles_carried_prior_statement() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=1,
        payment_due_day=25,
        opening_owed=Decimal("0.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 5, 2),
        flows=[
            {
                "date": date(2026, 3, 21),
                "type": "expense",
                "amount": Decimal("2820.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 3, 22),
                "type": "expense",
                "amount": Decimal("255.66"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "installment_charge",
            },
            {
                "date": date(2026, 4, 28),
                "type": "transfer",
                "amount": Decimal("294.93"),
                "source_account_id": "checking",
                "destination_account_id": "card",
                "entry_kind": "transfer",
            },
            {
                "date": date(2026, 4, 29),
                "type": "transfer",
                "amount": Decimal("2993.72"),
                "source_account_id": "reconciliation",
                "destination_account_id": "card",
                "entry_kind": "reconciliation",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 2, 1),
    )

    april_statement = next(
        draft for draft in drafts if draft.cycle.closing_date == date(2026, 4, 1)
    )
    assert april_statement.statement_balance == Decimal("3075.66")
    assert april_statement.payments_credits == Decimal("0.00")
    # Only the real funding-account transfer is cash paid. Reconciliation is a
    # bookkeeping adjustment, not issuer activity, so it is absent from the
    # statement's payment and credit figures.
    assert april_statement.paid_amount == Decimal("294.93")

    may_statement = next(
        draft for draft in drafts if draft.cycle.closing_date == date(2026, 5, 1)
    )
    assert may_statement.previous_balance == Decimal("3075.66")
    assert may_statement.payments_credits == Decimal("294.93")
    assert may_statement.paid_amount == Decimal("294.93")
    assert may_statement.statement_credits == Decimal("0.00")


def test_build_statement_drafts_manual_close_moves_payment_to_next_cycle() -> None:
    base_kwargs = {
        "currency": "HKD",
        "statement_day": 14,
        "payment_due_day": 8,
        "opening_owed": Decimal("0.00"),
        "minimum_payment_fixed_amount": Decimal("400.00"),
        "as_of": date(2026, 6, 30),
        "flows": [
            {
                "date": date(2026, 6, 10),
                "type": "expense",
                "amount": Decimal("3000.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 6, 28),
                "type": "transfer",
                "amount": Decimal("1000.00"),
                "source_account_id": "checking",
                "destination_account_id": "card",
                "entry_kind": "transfer",
            },
        ],
        "account_id": "card",
        "first_cycle_start": date(2026, 5, 14),
    }

    default_drafts = build_statement_drafts(**base_kwargs)
    june_statement = next(
        d for d in default_drafts if d.cycle.closing_date == date(2026, 6, 14)
    )
    open_draft = next(d for d in default_drafts if d.is_open)
    assert june_statement.paid_amount == Decimal("1000.00")
    assert open_draft.payments_credits == Decimal("0.00")

    manual_close_drafts = build_statement_drafts(
        **base_kwargs,
        manual_close_dates_by_closing_date={date(2026, 6, 14): date(2026, 6, 28)},
    )
    june_statement = next(
        d for d in manual_close_drafts if d.cycle.closing_date == date(2026, 6, 14)
    )
    open_draft = next(
        d for d in manual_close_drafts if d.cycle.closing_date == date(2026, 7, 14)
    )
    # The transfer is date-owned by the next cycle, while still settling debt
    # carried from the manually closed statement.
    assert june_statement.payments_credits == Decimal("0.00")
    assert june_statement.paid_amount == Decimal("1000.00")
    assert open_draft.payments_credits == Decimal("1000.00")


def test_build_statement_drafts_manual_close_moves_later_charge_to_next_cycle() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("0.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 6, 30),
        flows=[
            {
                "date": date(2026, 6, 12),
                "type": "expense",
                "amount": Decimal("800.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 6, 28),
                "type": "expense",
                "amount": Decimal("200.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 5, 14),
        manual_close_dates_by_closing_date={date(2026, 6, 14): date(2026, 6, 28)},
    )

    june_statement = next(
        d for d in drafts if d.cycle.closing_date == date(2026, 6, 14)
    )
    open_draft = next(
        d for d in drafts if d.cycle.closing_date == date(2026, 7, 14)
    )
    assert june_statement.new_charges == Decimal("800.00")
    assert open_draft.new_charges == Decimal("200.00")


def test_build_statement_drafts_manual_close_of_open_cycle_opens_next_cycle() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=14,
        payment_due_day=8,
        opening_owed=Decimal("0.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 6, 30),
        flows=[
            {
                "date": date(2026, 6, 20),
                "type": "expense",
                "amount": Decimal("800.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 6, 29),
                "type": "expense",
                "amount": Decimal("200.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 5, 14),
        manual_close_dates_by_closing_date={date(2026, 7, 14): date(2026, 6, 28)},
    )

    july_statement = next(
        d for d in drafts if d.cycle.closing_date == date(2026, 7, 14)
    )
    open_draft = next(
        d for d in drafts if d.cycle.closing_date == date(2026, 8, 14)
    )
    assert july_statement.is_open is False
    assert july_statement.new_charges == Decimal("800.00")
    assert open_draft.is_open is True
    assert open_draft.new_charges == Decimal("200.00")


def test_build_statement_drafts_charge_in_grace_window_belongs_to_next_cycle() -> None:
    # A purchase dated in [closing, due] is billed by the NEXT cycle, not the
    # one that just closed (spec: billed after grace).
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("0.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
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


def test_merchant_credit_is_not_called_cash_paid() -> None:
    drafts = build_statement_drafts(
        currency="HKD",
        statement_day=16,
        payment_due_day=8,
        opening_owed=Decimal("0.00"),
        minimum_payment_fixed_amount=Decimal("400.00"),
        as_of=date(2026, 5, 31),
        flows=[
            {
                "date": date(2026, 5, 10),
                "type": "expense",
                "amount": Decimal("1000.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 5, 26),
                "type": "income",
                "amount": Decimal("600.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "income",
            },
        ],
        account_id="card",
        first_cycle_start=date(2026, 4, 16),
    )

    may_statement = next(d for d in drafts if d.cycle.closing_date == date(2026, 5, 16))
    assert may_statement.payments_credits == Decimal("600.00")
    assert may_statement.statement_balance == Decimal("400.00")
    assert may_statement.paid_amount == Decimal("0.00")

    open_draft = next(d for d in drafts if d.is_open)
    assert open_draft.previous_balance == Decimal("400.00")
    assert open_draft.payments_credits == Decimal("0.00")
    assert open_draft.statement_balance == Decimal("400.00")


@pytest.mark.parametrize("closed", [False, True, False, True])
def test_targeted_payment_stays_with_statement_across_close_reopen(closed):
    drafts = _build_statement_drafts(
        statement_day=19,
        payment_due_day=3,
        first_cycle_start=date(2026, 8, 19),
        opening_owed=Decimal("1485.01"),
        minimum_payment_fixed_amount=None,
        as_of=date(2026, 9, 17),
        currency="HKD",
        manual_close_dates_by_closing_date=(
            {date(2026, 9, 19): date(2026, 9, 17)} if closed else {}
        ),
        flows=[
            {
                "date": date(2026, 9, 17),
                "card_amount_signed": Decimal("893.71"),
                "card_currency": "HKD",
                "entry_kind": "transfer",
                "payment_closing_date": date(2026, 9, 19),
            }
        ],
    )
    september = drafts[0]
    assert september.cash_payments == Decimal("893.71")
    assert september.payments_credits == Decimal("893.71")
    if closed:
        october = drafts[1]
        assert october.cash_payments == 0
        assert october.paid_amount == 0
        assert october.previous_balance == Decimal("591.30")


@pytest.mark.parametrize("currency,payment", [("JPY", "894"), ("KWD", "893.711")])
@pytest.mark.parametrize("carry_disabled", [False, True])
def test_bound_payment_manual_close_preserves_currency_precision_and_carry(
    currency, payment, carry_disabled
):
    drafts = _build_statement_drafts(
        statement_day=19,
        payment_due_day=3,
        currency=currency,
        first_cycle_start=date(2026, 8, 19),
        as_of=date(2026, 9, 17),
        opening_owed=Decimal("1485"),
        minimum_payment_fixed_amount=None,
        manual_close_dates_by_closing_date={date(2026, 9, 19): date(2026, 9, 17)},
        carry_forward_disabled_closing_dates={date(2026, 9, 19)}
        if carry_disabled
        else set(),
        flows=[
            {
                "date": date(2026, 9, 17),
                "card_amount_signed": Decimal(payment),
                "card_currency": currency,
                "entry_kind": "transfer",
                "payment_closing_date": date(2026, 9, 19),
            }
        ],
    )
    assert drafts[0].cash_payments == Decimal(payment)
    assert drafts[1].cash_payments == 0
    assert drafts[1].previous_balance == (
        0 if carry_disabled else Decimal("1485") - Decimal(payment)
    )


def test_explicit_late_payment_keeps_date_owned_cash_and_fifo_settlement():
    drafts = _build_statement_drafts(
        statement_day=19,
        payment_due_day=3,
        currency="HKD",
        first_cycle_start=date(2026, 8, 19),
        as_of=date(2026, 10, 4),
        opening_owed=Decimal("1000"),
        minimum_payment_fixed_amount=None,
        flows=[
            {
                "date": date(2026, 10, 4),
                "card_amount_signed": Decimal("300"),
                "card_currency": "HKD",
                "entry_kind": "transfer",
                "payment_closing_date": date(2026, 9, 19),
            }
        ],
    )
    assert drafts[0].cash_payments == 0
    assert drafts[0].paid_amount == 300
    assert drafts[1].cash_payments == 300
