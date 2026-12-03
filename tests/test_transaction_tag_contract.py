"""Canonical transaction-tag hard-cut contract."""

from __future__ import annotations

import pytest

from vestry.application.services.ledger_commands.contracts import (
    TransactionInsertRow,
    TransactionWriteRow,
)
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    business_tag_literals_for_filter,
    extract_business_tag_from_stored,
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
    row_matches_business_tag_filter,
)
from vestry.presentation.schemas.transactions import TransactionCreateRequest


def test_canonical_business_tag_and_free_form_label_round_trip() -> None:
    tags = normalize_transaction_tags_for_write(
        ["Daily Expenses", "client-trip", "Daily Expenses"]
    )

    assert tags == ["Daily Expenses", "client-trip"]
    assert normalize_tags_for_api(tags) == tags
    assert extract_business_tag_from_stored(tags) == "Daily Expenses"
    assert business_tag_literals_for_filter("Daily Expenses") == frozenset(
        {"Daily Expenses"}
    )
    assert row_matches_business_tag_filter(tags, "Daily Expenses") is True


@pytest.mark.parametrize(
    "retired",
    [
        "daily",
        "日常",
        "日常开支",
        "subscription",
        "cookie_refund_of:old-id",
    ],
)
def test_retired_alias_and_system_tags_fail_closed(retired: str) -> None:
    with pytest.raises(ValueError, match="Retired transaction tag"):
        normalize_transaction_tags_for_write([retired])

    with pytest.raises(ValueError, match="Retired transaction tag"):
        normalize_tags_for_api([retired])


def test_multiple_business_tags_are_rejected() -> None:
    with pytest.raises(ValueError, match="at most one canonical business tag"):
        normalize_transaction_tags_for_write(["Fixed Expenses", "Unexpected Expenses"])


def test_canonical_vocabulary_is_single_and_exact() -> None:
    assert CANONICAL_LEDGER_TAGS == (
        "Fixed Expenses",
        "Daily Expenses",
        "Unexpected Expenses",
    )


@pytest.mark.parametrize(
    "model", [TransactionCreateRequest, TransactionWriteRow, TransactionInsertRow]
)
def test_booking_facts_use_one_classification_contract(model):
    values = dict(
        type="expense",
        amount="10",
        date="2026-10-01",
        description="Coffee",
        source_account_id="card",
        category_id="food",
    )
    with pytest.raises(ValueError, match="requires one budget tag"):
        model.model_validate(
            {
                **values,
                "tags": ["client"],
                "exclude_from_ei": True,
                "exclude_from_budget": True,
            }
        )
    assert model.model_validate(
        {**values, "tags": ["Daily Expenses", "client"]}
    ).tags == ["Daily Expenses", "client"]
    assert not model.model_validate({**values, "type": "income"}).tags
    assert model.model_validate(
        {**values, "type": "income", "tags": ["Daily Expenses"]}
    ).tags == ["Daily Expenses"]
    with pytest.raises(ValueError, match="income requires a category_id"):
        model.model_validate({**values, "type": "income", "category_id": None})
    assert not model.model_validate(
        {
            **values,
            "type": "transfer",
            "category_id": None,
            "destination_account_id": "cash",
        }
    ).tags


@pytest.mark.parametrize("model", [TransactionWriteRow, TransactionInsertRow])
def test_only_a_primary_adjustment_source_bypasses_economic_classification(model):
    row = dict(
        type="expense",
        amount="10",
        date="2026-10-01",
        description="Bank data",
        source_account_id="card",
    )
    adjustment = dict(
        provider="bank", external_id="correction", record_kind="balance_adjustment"
    )
    purchase = dict(provider="bank", external_id="purchase")
    assert not model.model_validate({**row, "sources": [adjustment, purchase]}).tags
    with pytest.raises(ValueError, match="requires a category_id"):
        model.model_validate({**row, "sources": [purchase, adjustment]})
    with pytest.raises(ValueError, match="domain-managed"):
        model.model_validate(
            {**row, "sources": [dict(adjustment, provider="subscription")]}
        )
    with pytest.raises(ValueError, match="Extra inputs"):
        model.model_validate({**row, "source_type": "subscription"})
