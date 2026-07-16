from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.application.services.journal import (
    DEFAULT_BUDGET_COMPARISON_POLICY,
    JournalCommand,
    Money,
    build_budget_comparison_snapshot,
    build_journal_spec,
)
from vestry.ledger import models as ledger_models
from vestry.presentation.schemas import budgets as budget_schemas
from vestry.presentation.schemas import transactions as transaction_schemas


def test_ledger_models_expose_journal_fx_and_projection_tables() -> None:
    assert hasattr(ledger_models, "JournalEntryModel")
    assert hasattr(ledger_models, "PostingModel")
    assert hasattr(ledger_models, "FxExecutionContextModel")
    assert hasattr(ledger_models, "FxRateModel")
    assert "journal_entry_id" in ledger_models.TransactionModel.__dict__
    for field_name in (
        "reference_rate",
        "reference_rate_source",
        "gain_loss_amount",
        "gain_loss_currency",
    ):
        assert field_name in ledger_models.FxExecutionContextModel.__dict__


def test_transaction_schemas_lock_multi_currency_write_contract() -> None:
    create_fields = transaction_schemas.TransactionCreateRequest.model_fields
    update_fields = transaction_schemas.TransactionUpdateRequest.model_fields
    response_fields = transaction_schemas.TransactionResponse.model_fields

    for field_name in (
        "currency",
        "entry_kind",
        "original_amount",
        "original_currency",
        "settled_amount",
        "settled_currency",
        "executed_fx_rate",
        "fx_fee_amount",
        "fx_fee_currency",
        "fx_rate_source",
    ):
        assert field_name in create_fields
        assert field_name in update_fields
        assert field_name in response_fields

    for field_name in (
        "reference_fx_rate",
        "reference_fx_rate_source",
        "fx_gain_loss_amount",
        "fx_gain_loss_currency",
    ):
        assert field_name in response_fields

    assert "category_id" in create_fields
    assert "category_id" in update_fields
    assert "category_name" not in create_fields
    assert "category_name" not in update_fields
    assert "category_id" in response_fields
    assert "category_name" in response_fields
    assert "category_path" in response_fields
    assert "idempotency_key" in create_fields
    assert "idempotency_key" not in update_fields
    assert "idempotency_key" in ledger_models.TransactionModel.__dict__
    assert "request_fingerprint" in ledger_models.TransactionModel.__dict__


def test_transaction_parse_response_exposes_category_identity_fields() -> None:
    parse_fields = transaction_schemas.TransactionParseResponse.model_fields

    assert "category_id" in parse_fields
    assert "category_name" in parse_fields
    assert "category_path" in parse_fields


def test_transaction_response_includes_amount_base_for_aggregates() -> None:
    assert "amount_base" in transaction_schemas.TransactionResponse.model_fields


def test_money_enforces_iso_currency_minor_units() -> None:
    assert Money(amount=Decimal("100"), currency="JPY").amount == Decimal("100")
    assert Money(amount=Decimal("1.234"), currency="KWD").amount == Decimal("1.234")

    with pytest.raises(ValueError, match="minor units"):
        Money(amount=Decimal("100.5"), currency="JPY")
    with pytest.raises(ValueError, match="minor units"):
        Money(amount=Decimal("1.2345"), currency="KWD")


def test_budget_schemas_lock_currency_rules() -> None:
    budget_request_fields = budget_schemas.BudgetUpsertRequest.model_fields
    budget_response_fields = budget_schemas.BudgetResponse.model_fields

    for field_name in (
        "comparison_policy",
        "comparison_amount_base",
        "comparison_currency",
    ):
        assert field_name in budget_request_fields
        assert field_name in budget_response_fields

    for field_name in ("budget_amount_original", "budget_currency_original"):
        assert field_name in budget_response_fields

def test_budget_snapshot_defaults_to_fixed_at_create() -> None:
    snapshot = build_budget_comparison_snapshot(
        original_money=Money(amount=Decimal("100"), currency="usd"),
        comparison_money=Money(amount=Decimal("780"), currency="hkd"),
    )

    assert snapshot.comparison_policy == DEFAULT_BUDGET_COMPARISON_POLICY
    assert snapshot.original_money.currency == "USD"
    assert snapshot.comparison_money.currency == "HKD"


def test_foreign_purchase_builds_settlement_postings_and_fx_context() -> None:
    spec = build_journal_spec(
        JournalCommand(
            entry_kind="foreign_purchase",
            occurred_at=date(2026, 3, 17),
            description="Tokyo hotel",
            primary_category_id="travel-category",
            source_account_id="account-hkd",
            destination_account_id=None,
            original_money=Money(amount=Decimal("1680"), currency="jpy"),
            settled_money=Money(amount=Decimal("88.20"), currency="hkd"),
            executed_fx_rate=Decimal("0.0525"),
            fx_rate_source="statement",
            fx_fee_money=Money(amount=Decimal("2.50"), currency="hkd"),
            fx_fee_category_id="fx-fee-category",
            source_type="transaction",
            source_id="tx-command-1",
            external_ref="foreign-purchase-1",
            status="posted",
        ),
        account_currency_map={"account-hkd": "HKD"},
    )

    assert spec.entry_kind == "foreign_purchase"
    assert spec.primary_category_id == "travel-category"
    assert len(spec.postings) == 2

    main_posting, fee_posting = spec.postings
    assert main_posting.account_id == "account-hkd"
    assert main_posting.amount_signed == Decimal("-88.20")
    assert main_posting.currency == "HKD"
    assert main_posting.category_id is None

    assert fee_posting.account_id == "account-hkd"
    assert fee_posting.amount_signed == Decimal("-2.50")
    assert fee_posting.currency == "HKD"
    assert fee_posting.category_id == "fx-fee-category"

    assert spec.fx_execution is not None
    assert spec.fx_execution.original_amount == Decimal("1680")
    assert spec.fx_execution.original_currency == "JPY"
    assert spec.fx_execution.settled_amount == Decimal("88.20")
    assert spec.fx_execution.settled_currency == "HKD"
    assert spec.fx_execution.executed_rate == Decimal("0.0525")


def test_cross_currency_transfer_keeps_cash_postings_and_records_fx_loss_context() -> (
    None
):
    spec = build_journal_spec(
        JournalCommand(
            entry_kind="fx_exchange",
            occurred_at=date(2026, 7, 13),
            description="Transfer to ICBC",
            primary_category_id=None,
            source_account_id="account-hkd",
            destination_account_id="account-cny",
            original_money=Money(amount=Decimal("2350"), currency="HKD"),
            settled_money=Money(amount=Decimal("2168.42"), currency="CNY"),
            executed_fx_rate=Decimal("0.9227319149"),
            fx_rate_source="actual_received_amount",
            fx_fee_money=None,
            fx_fee_category_id=None,
            source_type="transaction",
            source_id="tx-command-fx-transfer",
            external_ref=None,
            reference_fx_rate=Decimal("0.93"),
            reference_fx_rate_source="fx_rates",
            fx_gain_loss_money=Money(amount=Decimal("-17.08"), currency="CNY"),
        ),
        account_currency_map={"account-hkd": "HKD", "account-cny": "CNY"},
    )

    assert [
        (posting.posting_role, posting.amount_signed, posting.currency)
        for posting in spec.postings
    ] == [
        ("source", Decimal("-2350"), "HKD"),
        ("destination", Decimal("2168.42"), "CNY"),
    ]
    assert spec.fx_execution is not None
    assert spec.fx_execution.reference_rate == Decimal("0.93")
    assert spec.fx_execution.reference_rate_source == "fx_rates"
    assert spec.fx_execution.gain_loss_amount == Decimal("-17.08")
    assert spec.fx_execution.gain_loss_currency == "CNY"


def test_transfer_fee_is_posted_to_the_source_account() -> None:
    spec = build_journal_spec(
        JournalCommand(
            entry_kind="transfer",
            occurred_at=date(2026, 7, 16),
            description="Bank transfer",
            primary_category_id=None,
            source_account_id="source-hkd",
            destination_account_id="destination-hkd",
            original_money=Money(amount=Decimal("100"), currency="HKD"),
            settled_money=Money(amount=Decimal("100"), currency="HKD"),
            executed_fx_rate=None,
            fx_rate_source=None,
            fx_fee_money=Money(amount=Decimal("5"), currency="HKD"),
            fx_fee_category_id="bank-fee",
            source_type="transaction",
            source_id="transfer-with-fee",
            external_ref=None,
        ),
        account_currency_map={
            "source-hkd": "HKD",
            "destination-hkd": "HKD",
        },
    )

    assert [
        (posting.account_id, posting.posting_role, posting.amount_signed)
        for posting in spec.postings
    ] == [
        ("source-hkd", "source", Decimal("-100")),
        ("destination-hkd", "destination", Decimal("100")),
        ("source-hkd", "transfer_fee", Decimal("-5")),
    ]
    assert spec.postings[-1].category_id == "bank-fee"


def test_reconciliation_entry_builds_transfer_postings() -> None:
    spec = build_journal_spec(
        JournalCommand(
            entry_kind="reconciliation",
            occurred_at=date(2026, 4, 3),
            description="Statement reconcile",
            primary_category_id=None,
            source_account_id="contra-1",
            destination_account_id="user-1",
            original_money=Money(amount=Decimal("25.00"), currency="hkd"),
            settled_money=None,
            executed_fx_rate=None,
            fx_rate_source=None,
            fx_fee_money=None,
            fx_fee_category_id=None,
            source_type="reconciliation",
            source_id="idemp-1",
            external_ref=None,
            status="posted",
        ),
        account_currency_map={"contra-1": "HKD", "user-1": "HKD"},
    )

    assert spec.entry_kind == "reconciliation"
    assert len(spec.postings) == 2
    src, dst = spec.postings
    assert src.account_id == "contra-1"
    assert src.amount_signed == Decimal("-25.00")
    assert dst.account_id == "user-1"
    assert dst.amount_signed == Decimal("25.00")


def test_posting_currency_must_match_account_default_currency() -> None:
    with pytest.raises(ValueError, match="default currency"):
        build_journal_spec(
            JournalCommand(
                entry_kind="expense",
                occurred_at=date(2026, 3, 17),
                description="Office supplies",
                primary_category_id="office-category",
                source_account_id="account-hkd",
                destination_account_id=None,
                original_money=Money(amount=Decimal("100"), currency="USD"),
                settled_money=Money(amount=Decimal("100"), currency="USD"),
                executed_fx_rate=None,
                fx_rate_source=None,
                fx_fee_money=None,
                fx_fee_category_id=None,
                source_type="transaction",
                source_id="tx-command-2",
                external_ref="expense-1",
                status="posted",
            ),
            account_currency_map={"account-hkd": "HKD"},
        )
