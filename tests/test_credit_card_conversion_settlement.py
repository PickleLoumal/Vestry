"""Conversion credits settle the purchase's debt, not an unrelated earlier bill."""

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from tests.support.card_statement_basis import build_statement_drafts
from vestry.ledger.models import CreditCardStatementModel
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.services.credit_card_statements import resolve_payment_amount


@pytest.mark.parametrize(
    "purchase_date", [date(2026, 11, 10), date(2026, 11, 15), None]
)
@pytest.mark.parametrize("exclude_carry", [False, True])
def test_conversion_settlement_follows_source_purchase(purchase_date, exclude_carry):
    closing = date(2026, 11, 11)
    billed_purchase = purchase_date is not None and purchase_date <= closing
    old_charges = Decimal("7181.67") - (Decimal(3099) if billed_purchase else 0)

    def flow(identifier, posted_on, amount, kind="expense", **fields):
        return dict(
            transaction_id=identifier,
            date=posted_on,
            card_amount_signed=Decimal(amount),
            card_currency="HKD",
            entry_kind=kind,
            **fields,
        )

    drafts = build_statement_drafts(
        statement_day=11,
        payment_due_day=8,
        opening_owed=Decimal(0),
        first_cycle_start=date(2026, 10, 13),
        as_of=date(2026, 11, 17),
        currency="HKD",
        carry_forward_disabled_closing_dates={closing} if exclude_carry else set(),
        flows=[
            flow("old-charges", date(2026, 11, 9), -old_charges),
            flow("purchase", purchase_date or date(2026, 11, 15), -3099),
            flow(
                "payment",
                date(2026, 11, 14),
                3000,
                "credit_card_payment",
                payment_closing_date=closing,
            ),
            flow(
                "first-installment",
                date(2026, 11, 15),
                "-258.25",
                source_type="installment",
            ),
            flow(
                "conversion",
                date(2026, 11, 17),
                3099,
                "transfer",
                source_type="installment",
                converted_purchase_date=purchase_date,
            ),
        ],
    )
    old, current = drafts
    record = CreditCardStatementModel(
        id=UUID(int=1),
        account_id=UUID(int=2),
        ledger_id=UUID(int=3),
        cycle_start_date=old.cycle.cycle_start,
        closing_date=closing,
        due_date=old.cycle.due_date,
    )
    row = CreditCardStatementRepository()._statement_to_dict(
        record,
        activity=old,
        is_open=False,
        as_of=date(2026, 11, 17),
        currency="HKD",
    )
    expected_due = Decimal("1082.67") if billed_purchase else Decimal("4181.67")
    assert row["statement_balance"] == Decimal("7181.67")
    assert row["remaining_due"] == expected_due
    assert row["settled_amount"] == Decimal("7181.67") - expected_due
    assert row["cash_paid_amount"] == sum(old.daily_payments) == Decimal(3000)
    assert (
        resolve_payment_amount(
            mode="full",
            custom_amount=None,
            minimum_due=row["minimum_payment_due"],
            statement_balance=row["statement_balance"],
            settled_amount=row["settled_amount"],
            cash_paid_amount=row["cash_paid_amount"],
            currency="HKD",
        )
        == expected_due
    )
    assert "conversion" not in row["credit_transaction_ids"]
    assert current.credit_transaction_ids == ("conversion",)
    assert current.statement_credits == Decimal(3099)
    if exclude_carry and not billed_purchase:
        assert current.excluded_carry_amount == Decimal("4181.67")
        assert current.statement_balance == Decimal("258.25")


def test_statement_model_has_unambiguous_settlement_fields():
    from vestry.application.services.ledger_read_contract import (
        LedgerCreditCardPaymentStatement,
    )
    from vestry.presentation.schemas.accounts import CreditCardStatementResponse

    for model in (LedgerCreditCardPaymentStatement, CreditCardStatementResponse):
        assert {
            "settled_amount",
            "cash_paid_amount",
            "remaining_due",
        } <= model.model_fields.keys()
        assert "paid_amount" not in model.model_fields
        assert "planned_payment_amount" not in model.model_fields
        assert not any(
            name.startswith("payment_progress_") for name in model.model_fields
        )
