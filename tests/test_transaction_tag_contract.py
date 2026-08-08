"""Canonical transaction-tag hard-cut contract."""

from __future__ import annotations

import pytest

from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    business_tag_literals_for_filter,
    extract_business_tag_from_stored,
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
    row_matches_business_tag_filter,
)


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
        normalize_transaction_tags_for_write(
            ["Fixed Expenses", "Unexpected Expenses"]
        )


def test_canonical_vocabulary_is_single_and_exact() -> None:
    assert CANONICAL_LEDGER_TAGS == (
        "Fixed Expenses",
        "Daily Expenses",
        "Unexpected Expenses",
    )
