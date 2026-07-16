"""
Unit tests for the transaction tag contract helpers in vestry.ledger.tag_query.

Tests cover:
- is_system_or_import_tag
- normalize_transaction_tags_for_write
- extract_business_tag_from_stored
- audit classification logic (pure functions)
"""

from __future__ import annotations

import pytest

from vestry.ledger.tag_query import (
    CANONICAL_BUSINESS_TAGS,
    CANONICAL_LEDGER_TAGS,
    SYSTEM_AND_IMPORT_TAGS,
    extract_business_tag_from_stored,
    is_system_or_import_tag,
    long_business_tag_label,
    normalize_tags_for_api,
    normalize_transaction_tags_for_write,
    short_business_tag_label,
)

# ---------------------------------------------------------------------------
# is_system_or_import_tag
# ---------------------------------------------------------------------------


class TestIsSystemOrImportTag:
    def test_subscription_is_system(self):
        assert is_system_or_import_tag("subscription") is True

    def test_auto_post_is_system(self):
        assert is_system_or_import_tag("auto_post") is True

    def test_installment_is_system(self):
        assert is_system_or_import_tag("installment") is True

    def test_settle_is_system(self):
        assert is_system_or_import_tag("settle") is True

    def test_default_chinese_is_system(self):
        assert is_system_or_import_tag("默认") is True

    def test_cookie_balance_update_is_system(self):
        assert is_system_or_import_tag("cookie_balance_update") is True

    def test_cookie_refund_prefix_is_system(self):
        assert is_system_or_import_tag("cookie_refund_of:abc123") is True
        assert is_system_or_import_tag("cookie_refund_of:") is True

    def test_credit_card_payment_is_system(self):
        assert is_system_or_import_tag("credit-card-payment") is True

    def test_business_tag_is_not_system(self):
        for tag in CANONICAL_BUSINESS_TAGS:
            assert is_system_or_import_tag(tag) is False

    def test_legacy_ledger_tag_is_not_system(self):
        for tag in CANONICAL_LEDGER_TAGS:
            assert is_system_or_import_tag(tag) is False

    def test_free_form_tag_is_not_system(self):
        assert is_system_or_import_tag("travel") is False
        assert is_system_or_import_tag("work") is False


# ---------------------------------------------------------------------------
# normalize_transaction_tags_for_write
# ---------------------------------------------------------------------------


class TestNormalizeTransactionTagsForWrite:
    def test_empty_list_returns_empty(self):
        assert normalize_transaction_tags_for_write([]) == []

    def test_single_business_tag_passes(self):
        result = normalize_transaction_tags_for_write(["日常"])
        assert result == ["Daily Expenses"]

    def test_single_legacy_tag_passes(self):
        result = normalize_transaction_tags_for_write(["日常开支"])
        assert result == ["Daily Expenses"]

    def test_single_english_seed_alias_passes(self):
        result = normalize_transaction_tags_for_write(["fixed"])
        assert result == ["Fixed Expenses"]

    def test_system_tags_are_stripped(self):
        result = normalize_transaction_tags_for_write(["subscription", "日常"])
        assert "subscription" not in result
        assert result == ["Daily Expenses"]

    def test_all_system_tags_stripped_returns_empty(self):
        result = normalize_transaction_tags_for_write(
            ["subscription", "auto_post", "installment"]
        )
        assert result == []

    def test_cookie_refund_tag_stripped(self):
        result = normalize_transaction_tags_for_write(["cookie_refund_of:abc", "固定"])
        assert "cookie_refund_of:abc" not in result
        assert result == ["Fixed Expenses"]

    def test_free_form_tags_preserved(self):
        result = normalize_transaction_tags_for_write(["travel", "work"])
        assert result == ["travel", "work"]

    def test_free_form_and_business_tag_together(self):
        result = normalize_transaction_tags_for_write(["travel", "日常"])
        assert "travel" in result
        assert "Daily Expenses" in result

    def test_two_distinct_business_tags_raises(self):
        with pytest.raises(ValueError, match="at most one business tag"):
            normalize_transaction_tags_for_write(["日常", "固定"])

    def test_two_distinct_legacy_tags_raises(self):
        with pytest.raises(ValueError, match="at most one business tag"):
            normalize_transaction_tags_for_write(["日常开支", "固定支出"])

    def test_mixed_short_and_long_form_raises(self):
        with pytest.raises(ValueError, match="at most one business tag"):
            normalize_transaction_tags_for_write(["日常", "固定支出"])

    def test_duplicate_business_tag_deduplicated_no_error(self):
        # Same tag twice is deduplicated to one — still valid.
        result = normalize_transaction_tags_for_write(["日常", "日常"])
        assert result == ["Daily Expenses"]

    def test_same_bucket_aliases_deduplicated_no_error(self):
        result = normalize_transaction_tags_for_write(
            ["daily", "日常开支", "Daily Expenses"]
        )
        assert result == ["Daily Expenses"]

    def test_order_preserved(self):
        result = normalize_transaction_tags_for_write(["travel", "日常", "work"])
        assert result == ["travel", "Daily Expenses", "work"]

    def test_system_tags_stripped_before_business_check(self):
        # subscription + one business tag → valid after strip
        result = normalize_transaction_tags_for_write(
            ["subscription", "auto_post", "意外"]
        )
        assert result == ["Unexpected Expenses"]

    def test_defaults_chinese_stripped(self):
        result = normalize_transaction_tags_for_write(["默认", "日常"])
        assert "默认" not in result
        assert result == ["Daily Expenses"]


# ---------------------------------------------------------------------------
# extract_business_tag_from_stored
# ---------------------------------------------------------------------------


class TestExtractBusinessTagFromStored:
    def test_none_returns_none(self):
        assert extract_business_tag_from_stored(None) is None

    def test_empty_list_returns_none(self):
        assert extract_business_tag_from_stored([]) is None

    def test_single_business_tag_returned(self):
        assert extract_business_tag_from_stored(["日常"]) == "日常"

    def test_legacy_tag_returned(self):
        assert extract_business_tag_from_stored(["固定支出"]) == "固定支出"

    def test_system_tags_only_returns_none(self):
        assert extract_business_tag_from_stored(["subscription", "auto_post"]) is None

    def test_system_plus_business_returns_business(self):
        result = extract_business_tag_from_stored(["subscription", "日常"])
        assert result == "日常"

    def test_free_form_only_returns_none(self):
        assert extract_business_tag_from_stored(["travel", "work"]) is None

    def test_returns_first_business_tag(self):
        # In practice only one should exist; returns first found.
        result = extract_business_tag_from_stored(["travel", "日常", "固定"])
        assert result == "日常"

    def test_cookie_refund_stripped_before_check(self):
        result = extract_business_tag_from_stored(["cookie_refund_of:abc", "意外"])
        assert result == "意外"


class TestNormalizeTagsForApi:
    def test_backend_markers_never_reach_user_visible_tags(self):
        assert normalize_tags_for_api(
            ["subscription", "auto_post", "credit-card-payment", "fixed"]
        ) == ["Fixed Expenses"]

    def test_preserves_free_form_user_labels(self):
        assert normalize_tags_for_api(["travel", "Daily Expenses"]) == [
            "travel",
            "Daily Expenses",
        ]


class TestLongBusinessTagLabel:
    def test_long_form_passthrough(self) -> None:
        assert long_business_tag_label("固定支出") == "Fixed Expenses"
        assert long_business_tag_label("日常开支") == "Daily Expenses"
        assert long_business_tag_label("意外支出") == "Unexpected Expenses"

    def test_short_form_maps_to_long(self) -> None:
        assert long_business_tag_label("固定") == "Fixed Expenses"
        assert long_business_tag_label("日常") == "Daily Expenses"
        assert long_business_tag_label("意外") == "Unexpected Expenses"


class TestShortBusinessTagLabelAlias:
    def test_alias_matches_long_helper(self) -> None:
        assert short_business_tag_label("固定") == long_business_tag_label("固定")
        assert short_business_tag_label("固定支出") == "Fixed Expenses"


# ---------------------------------------------------------------------------
# Constant sanity checks
# ---------------------------------------------------------------------------


class TestConstants:
    def test_canonical_business_tags_non_empty(self):
        assert len(CANONICAL_BUSINESS_TAGS) > 0

    def test_canonical_ledger_tags_non_empty(self):
        assert len(CANONICAL_LEDGER_TAGS) > 0

    def test_system_tags_non_empty(self):
        assert len(SYSTEM_AND_IMPORT_TAGS) > 0

    def test_no_overlap_between_business_and_system(self):
        overlap = set(CANONICAL_BUSINESS_TAGS) & SYSTEM_AND_IMPORT_TAGS
        assert overlap == set(), f"Unexpected overlap: {overlap}"

    def test_no_overlap_between_legacy_and_system(self):
        overlap = set(CANONICAL_LEDGER_TAGS) & SYSTEM_AND_IMPORT_TAGS
        assert overlap == set(), f"Unexpected overlap: {overlap}"
