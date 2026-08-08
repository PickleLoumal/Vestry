from __future__ import annotations

from datetime import date
from decimal import Decimal

from vestry.application.services.recurring_journal import (
    build_installment_adjustment_payload,
    build_installment_charge_payload,
    build_installment_fee_payload,
    build_subscription_charge_payload,
)


def test_subscription_payload_uses_journal_source_and_external_ref() -> None:
    payload = build_subscription_charge_payload(
        subscription_id="sub-1",
        occurrence_key="subscription:sub-1:2026-03-17",
        name="Claude Pro",
        amount=Decimal("20"),
        billing_currency="USD",
        settlement_account_id="account-hkd",
        settlement_currency="HKD",
        category_id="category-ai-tools",
        posted_date=date(2026, 3, 17),
        settled_amount=Decimal("156"),
        executed_fx_rate=Decimal("7.8"),
        fx_rate_source="fx_table",
        tags=["subscription", "auto_post"],
    )

    assert payload["tags"] == []
    assert payload["source_type"] == "subscription"
    assert payload["source_id"] == "sub-1"
    assert payload["entry_kind"] == "subscription_charge"
    assert payload["description"] == "Claude Pro"
    assert payload["external_ref"] == "subscription:sub-1:2026-03-17"
    assert payload["source_occurrence_id"] == "subscription:sub-1:2026-03-17"
    assert payload["original_currency"] == "USD"
    assert payload["settled_currency"] == "HKD"
    assert payload["executed_fx_rate"] == Decimal("7.8")
    assert payload["category_id"] == "category-ai-tools"
    assert "category_name" not in payload


def test_subscription_payload_preserves_user_business_tag_after_strip() -> None:
    payload = build_subscription_charge_payload(
        subscription_id="sub-1",
        occurrence_key="subscription:sub-1:2026-03-17",
        name="Claude Pro",
        amount=Decimal("20"),
        billing_currency="USD",
        settlement_account_id="account-hkd",
        settlement_currency="HKD",
        category_id="category-ai-tools",
        posted_date=date(2026, 3, 17),
        settled_amount=Decimal("156"),
        executed_fx_rate=Decimal("7.8"),
        fx_rate_source="fx_table",
        tags=["subscription", "auto_post", "固定支出"],
    )
    assert payload["tags"] == ["Fixed Expenses"]


def test_installment_payload_keeps_payment_number_and_fee() -> None:
    payload = build_installment_charge_payload(
        installment_id="inst-1",
        name="MacBook",
        payment_number=3,
        installments_total=12,
        installment_amount=Decimal("500"),
        contract_currency="USD",
        settlement_account_id="account-hkd",
        settlement_currency="HKD",
        posted_date=date(2026, 3, 17),
        category_id="category-hardware",
        settled_amount=Decimal("3900"),
        executed_fx_rate=Decimal("7.8"),
        fx_fee_amount=Decimal("15"),
        fx_fee_currency="HKD",
        fx_rate_source="fx_table",
        tags=["installment"],
    )

    assert payload["tags"] == []
    assert payload["source_type"] == "installment"
    assert payload["source_id"] == "inst-1"
    assert payload["entry_kind"] == "installment_charge"
    assert payload["description"] == "Installment: MacBook (3/12)"
    assert payload["external_ref"] == "installment:inst-1:3"
    assert payload["source_occurrence_id"] == "installment:inst-1:3"
    assert payload["fx_fee_amount"] == Decimal("15")
    assert payload["fx_fee_currency"] == "HKD"
    assert payload["category_id"] == "category-hardware"
    assert "category_name" not in payload


def test_installment_adjustment_payload_restores_card_balance_and_is_excluded() -> None:
    payload = build_installment_adjustment_payload(
        installment_id="inst-1",
        name="March statement conversion",
        total_amount=Decimal("3000"),
        currency="HKD",
        card_account_id="account-card",
        contra_account_id="contra-installment",
        posted_date=date(2026, 4, 14),
    )

    assert payload["type"] == "transfer"
    # Journal semantics remain an ordinary transfer; installment provenance is
    # carried by source entity + occurrence identity instead of a private kind.
    assert payload["entry_kind"] == "transfer"
    assert payload["source_account_id"] == "contra-installment"
    assert payload["destination_account_id"] == "account-card"
    assert payload["amount"] == Decimal("3000")
    assert payload["currency"] == "HKD"
    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True
    assert (
        payload["description"] == "Installment adjustment: March statement conversion"
    )


def test_installment_fee_payload_is_a_distinct_recognized_expense() -> None:
    payload = build_installment_fee_payload(
        installment_id="inst-1",
        name="MacBook",
        payment_number=3,
        installments_total=12,
        fee_amount=Decimal("8.30"),
        contract_currency="HKD",
        settlement_account_id="account-card",
        settlement_currency="HKD",
        posted_date=date(2026, 3, 17),
    )

    assert payload["entry_kind"] == "adjustment"
    assert payload["source_type"] == "installment_fee"
    assert payload["external_ref"] == "installment_fee:inst-1:3"
    assert payload["source_occurrence_id"] == "installment_fee:inst-1:3"
    assert payload["amount"] == Decimal("8.30")
    assert payload["exclude_from_budget"] is False
    assert payload["exclude_from_ei"] is False
