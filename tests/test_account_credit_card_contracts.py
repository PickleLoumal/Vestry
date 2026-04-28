from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.ledger.models import AccountModel, CreditCardProfileModel
from vestry.ledger.repositories.account import (
    LedgerAccountRepository,
    compute_credit_card_statement_summary,
)
from vestry.presentation.schemas.accounts import AccountCreateRequest


def test_account_create_request_accepts_credit_card_profile() -> None:
    request = AccountCreateRequest(
        name="HSBC Red",
        account_type="liability",
        subtype="credit_card",
        credit_card={
            "issuer": "HSBC",
            "credit_limit": 50000,
            "statement_day": 12,
            "payment_due_day": 28,
            "grace_period_days": 20,
            "autopay_mode": "statement_balance",
            "minimum_payment_rule": "fixed_amount",
            "minimum_payment_fixed_amount": 800,
        },
    )

    assert request.subtype == "credit_card"
    assert request.credit_card is not None
    assert request.credit_card.credit_limit == 50000
    assert request.credit_card.statement_day == 12
    assert request.credit_card.minimum_payment_fixed_amount == 800


def test_account_create_request_rejects_credit_card_profile_for_non_credit_card_subtype() -> (
    None
):
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="Everyday Cash",
            account_type="asset",
            subtype="checking",
            credit_card={"statement_day": 12},
        )


def test_account_repo_serializes_credit_card_metrics() -> None:
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Red",
        type="liability",
        subtype="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("5000.00"),
        statement_day=12,
        payment_due_day=28,
        grace_period_days=20,
        autopay_mode="statement_balance",
        minimum_payment_rule="issuer_default",
    )

    payload = LedgerAccountRepository()._to_account_dict(account, -1250.0)

    assert payload["subtype"] == "credit_card"
    assert payload["credit_card"] is not None
    assert payload["credit_card"]["available_credit"] == 3750.0
    assert payload["credit_card"]["utilization_pct"] == 25.0


def test_account_repo_serializes_credit_card_metrics_for_negative_liability_balance() -> (
    None
):
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Red",
        type="liability",
        subtype="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("10000.00"),
        statement_day=12,
        payment_due_day=28,
        grace_period_days=20,
        autopay_mode="statement_balance",
        minimum_payment_rule="fixed_amount",
        minimum_payment_fixed_amount=Decimal("500.00"),
    )

    payload = LedgerAccountRepository()._to_account_dict(account, -1123.69)

    assert payload["credit_card"] is not None
    assert payload["credit_card"]["minimum_payment_fixed_amount"] == 500.0
    assert payload["credit_card"]["available_credit"] == pytest.approx(8876.31)
    assert payload["credit_card"]["utilization_pct"] == pytest.approx(11.2369)


def test_account_repo_treats_positive_credit_card_balance_as_card_credit() -> None:
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Red",
        type="liability",
        subtype="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("10000.00"),
        statement_day=12,
        payment_due_day=28,
        grace_period_days=20,
        autopay_mode="statement_balance",
        minimum_payment_rule="issuer_default",
    )

    payload = LedgerAccountRepository()._to_account_dict(account, 123.69)

    assert payload["credit_card"] is not None
    assert payload["credit_card"]["available_credit"] == pytest.approx(10123.69)
    assert payload["credit_card"]["utilization_pct"] == 0.0


def test_account_repo_counts_remaining_installments_in_credit_exposure() -> None:
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Travel",
        type="liability",
        subtype="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("10000.00"),
        statement_day=16,
        payment_due_day=8,
        grace_period_days=20,
        autopay_mode="statement_balance",
        minimum_payment_rule="issuer_default",
    )

    payload = LedgerAccountRepository()._to_account_dict(
        account,
        -123.69,
        installment_outstanding_amount=5923.0,
    )

    assert payload["current_balance"] == pytest.approx(-6046.69)
    assert payload["credit_card"] is not None
    assert payload["credit_card"]["installment_outstanding_amount"] == 5923.0
    assert payload["credit_card"]["total_exposure_amount"] == pytest.approx(6046.69)
    assert payload["credit_card"]["available_credit"] == pytest.approx(3953.31)
    assert payload["credit_card"]["utilization_pct"] == pytest.approx(60.4669)


def test_credit_card_statement_summary_uses_open_cycle_and_ignores_reconciliation() -> None:
    summary = compute_credit_card_statement_summary(
        statement_day=16,
        as_of=date(2026, 4, 28),
        flows=[
            {
                "date": date(2026, 4, 16),
                "type": "expense",
                "amount": Decimal("1249.57"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 4, 22),
                "type": "transfer",
                "amount": Decimal("374.30"),
                "source_account_id": "reconciliation",
                "destination_account_id": "card",
                "entry_kind": "reconciliation",
            },
            {
                "date": date(2026, 4, 22),
                "type": "expense",
                "amount": Decimal("475.00"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "subscription_charge",
            },
            {
                "date": date(2026, 4, 27),
                "type": "expense",
                "amount": Decimal("237.50"),
                "source_account_id": "card",
                "destination_account_id": None,
                "entry_kind": "expense",
            },
        ],
        account_id="card",
    )

    assert summary is not None
    assert summary["next_statement_cycle_start"] == "2026-04-16"
    assert summary["next_statement_cycle_end"] == "2026-05-16"
    assert summary["next_statement_amount"] == pytest.approx(1962.07)
