# The full-width fixtures are intentional coverage for Unicode normalization.
# ruff: noqa: RUF001

from datetime import date
from decimal import Decimal

from vestry.imports.matching import (
    AccountAlias,
    AccountCandidate,
    CategoryAlias,
    ExistingAccount,
    ExistingCategory,
    ExistingTransaction,
    SourceCategoryPath,
    TransactionCandidate,
    detect_transaction_duplicates,
    resolve_account,
    resolve_category,
    transaction_fingerprint,
)


def test_resolve_account_exactly_matches_unicode_normalized_name() -> None:
    result = resolve_account(
        AccountCandidate(name="ＡＣＭＥ　Savings", currency="hkd"),
        (
            ExistingAccount(
                account_id="account-1",
                name="acme savings",
                currency="HKD",
            ),
        ),
    )

    assert result.match_kind == "exact"
    assert result.account_id == "account-1"
    assert result.confidence == 1.0
    assert {item.code for item in result.evidence} >= {
        "normalized_name",
        "currency_equal",
    }
    assert result.proposed_account is None


def test_resolve_account_honors_a_user_confirmed_alias() -> None:
    result = resolve_account(
        AccountCandidate(name="Everyday Card", currency="HKD"),
        (
            ExistingAccount(
                account_id="account-1",
                name="HSBC Red Credit Card",
                currency="HKD",
            ),
        ),
        aliases=(AccountAlias(source_name="everyday card", account_id="account-1"),),
    )

    assert result.match_kind == "exact"
    assert result.account_id == "account-1"
    assert result.confidence == 1.0
    assert {item.code for item in result.evidence} >= {
        "user_alias",
        "currency_equal",
    }


def test_resolve_account_rejects_known_currency_or_last4_conflicts() -> None:
    candidate = AccountCandidate(
        name="Everyday Card",
        currency="HKD",
        card_last4="•••• １２３４",
    )
    result = resolve_account(
        candidate,
        (
            ExistingAccount(
                account_id="wrong-currency",
                name="Everyday Card",
                currency="USD",
                card_last4="1234",
            ),
            ExistingAccount(
                account_id="wrong-card",
                name="Everyday Card",
                currency="HKD",
                card_last4="9999",
            ),
        ),
        aliases=(
            AccountAlias(source_name="Everyday Card", account_id="wrong-currency"),
        ),
    )

    assert result.match_kind == "new_account"
    assert result.account_id is None
    assert result.proposed_account == candidate


def test_resolve_account_strongly_matches_unique_card_last4() -> None:
    result = resolve_account(
        AccountCandidate(
            name="Everyday spending",
            currency="HKD",
            institution="HSBC",
            card_last4="1234",
        ),
        (
            ExistingAccount(
                account_id="card-1",
                name="Red Mastercard",
                currency="HKD",
                institution="The Hongkong and Shanghai Banking Corporation",
                card_last4="1234",
            ),
            ExistingAccount(
                account_id="card-2",
                name="Visa Signature",
                currency="HKD",
                institution="Other Bank",
                card_last4="5678",
            ),
        ),
    )

    assert result.match_kind == "strong"
    assert result.account_id == "card-1"
    assert result.confidence >= 0.9
    assert {item.code for item in result.evidence} >= {
        "card_last4_equal",
        "currency_equal",
    }


def test_resolve_account_fuzzily_matches_a_unique_similar_name() -> None:
    result = resolve_account(
        AccountCandidate(name="HSBC Premier Savings Acct", currency="HKD"),
        (
            ExistingAccount(
                account_id="savings-1",
                name="HSBC Premier Savings Account",
                currency="HKD",
            ),
            ExistingAccount(
                account_id="wallet-1",
                name="Travel Wallet",
                currency="HKD",
            ),
        ),
    )

    assert result.match_kind == "fuzzy"
    assert result.account_id == "savings-1"
    assert 0.8 <= result.confidence < 0.9
    similarity = next(
        item for item in result.evidence if item.code == "name_similarity"
    )
    assert similarity.score is not None
    assert similarity.score >= 0.8


def test_resolve_account_does_not_choose_between_ambiguous_fuzzy_matches() -> None:
    result = resolve_account(
        AccountCandidate(name="HSBC Savings", currency="HKD"),
        (
            ExistingAccount(
                account_id="savings-1",
                name="HSBC Savings One",
                currency="HKD",
            ),
            ExistingAccount(
                account_id="savings-2",
                name="HSBC Savings Two",
                currency="HKD",
            ),
        ),
    )

    assert result.match_kind == "new_account"
    assert result.account_id is None
    assert "ambiguous_match" in {item.code for item in result.evidence}


def test_resolve_category_matches_a_unicode_normalized_full_leaf_path() -> None:
    result = resolve_category(
        SourceCategoryPath(
            path=("Lifestyle", "Ｒｅｓｔａｕｒａｎｔｓ"),
            category_type="expense",
        ),
        (
            ExistingCategory(
                category_id="lifestyle",
                name="Lifestyle",
                category_type="expense",
            ),
            ExistingCategory(
                category_id="restaurants",
                name="restaurants",
                parent_id="lifestyle",
                category_type="expense",
            ),
            ExistingCategory(
                category_id="business",
                name="Business",
                category_type="expense",
            ),
            ExistingCategory(
                category_id="business-restaurants",
                name="Restaurants",
                parent_id="business",
                category_type="expense",
            ),
        ),
    )

    assert result.match_kind == "exact"
    assert result.category_id == "restaurants"
    assert result.confidence == 1.0
    assert "full_path" in {item.code for item in result.evidence}
    assert result.proposed_tree is None


def test_resolve_category_honors_a_user_alias_to_a_leaf() -> None:
    result = resolve_category(
        SourceCategoryPath(path=("Dining out",), category_type="expense"),
        (
            ExistingCategory(
                category_id="food",
                name="Food",
                category_type="expense",
            ),
            ExistingCategory(
                category_id="restaurants",
                name="Restaurants",
                parent_id="food",
                category_type="expense",
            ),
        ),
        aliases=(
            CategoryAlias(
                source_path=("dining out",),
                category_id="restaurants",
                category_type="expense",
            ),
        ),
    )

    assert result.match_kind == "alias"
    assert result.category_id == "restaurants"
    assert result.confidence == 1.0
    assert "user_alias" in {item.code for item in result.evidence}


def test_resolve_category_never_returns_a_non_leaf_alias_target() -> None:
    source = SourceCategoryPath(path=("Meals",), category_type="expense")
    result = resolve_category(
        source,
        (
            ExistingCategory(
                category_id="food",
                name="Food",
                category_type="expense",
            ),
            ExistingCategory(
                category_id="restaurants",
                name="Restaurants",
                parent_id="food",
                category_type="expense",
            ),
        ),
        aliases=(
            CategoryAlias(
                source_path=("Meals",),
                category_id="food",
                category_type="expense",
            ),
        ),
    )

    assert result.match_kind == "proposed"
    assert result.category_id is None
    assert result.proposed_tree is not None
    assert result.proposed_tree.path == ("Meals",)
    assert "alias_target_not_leaf" in {item.code for item in result.evidence}


def test_resolve_category_fuzzily_matches_a_unique_similar_leaf_path() -> None:
    result = resolve_category(
        SourceCategoryPath(
            path=("Food and Drink", "Resturants"),
            category_type="expense",
        ),
        (
            ExistingCategory(
                category_id="food",
                name="Food & Drink",
                category_type="expense",
            ),
            ExistingCategory(
                category_id="restaurants",
                name="Restaurants",
                parent_id="food",
                category_type="expense",
            ),
            ExistingCategory(
                category_id="transport",
                name="Transport",
                category_type="expense",
            ),
        ),
    )

    assert result.match_kind == "fuzzy"
    assert result.category_id == "restaurants"
    assert 0.8 <= result.confidence < 0.95
    similarity = next(
        item for item in result.evidence if item.code == "path_similarity"
    )
    assert similarity.score is not None
    assert similarity.score >= 0.85


def test_transaction_fingerprint_normalizes_equivalent_transaction_values() -> None:
    candidate = TransactionCandidate(
        account_id="account-1",
        booked_on=date(2026, 7, 1),
        amount=Decimal("42.00"),
        currency="hkd",
        description="ＣＯＦＦＥＥ　ＳＨＯＰ",
    )
    existing = ExistingTransaction(
        transaction_id="transaction-1",
        account_id="account-1",
        booked_on=date(2026, 7, 1),
        amount=Decimal("42.0"),
        currency="HKD",
        description="coffee shop",
    )

    candidate_hash = transaction_fingerprint(candidate)
    existing_hash = transaction_fingerprint(existing)

    assert candidate_hash == existing_hash
    assert len(candidate_hash) == 64


def test_detect_transaction_duplicates_finds_an_exact_external_id() -> None:
    candidate = TransactionCandidate(
        account_id="account-1",
        booked_on=date(2026, 7, 3),
        amount=Decimal("44.00"),
        currency="HKD",
        description="Updated merchant description",
        external_id="bank-transaction-42",
    )
    result = detect_transaction_duplicates(
        candidate,
        (
            ExistingTransaction(
                transaction_id="transaction-1",
                account_id="account-1",
                booked_on=date(2026, 7, 1),
                amount=Decimal("42.00"),
                currency="HKD",
                description="Original merchant description",
                external_id="bank-transaction-42",
            ),
        ),
    )

    assert len(result.exact_matches) == 1
    assert result.exact_matches[0].match_kind == "exact_external_id"
    assert result.exact_matches[0].transaction_id == "transaction-1"
    assert result.exact_matches[0].confidence == 1.0
    assert "external_id_equal" in {
        item.code for item in result.exact_matches[0].evidence
    }
    assert result.fuzzy_matches == ()


def test_detect_transaction_duplicates_finds_an_exact_stored_fingerprint() -> None:
    candidate = TransactionCandidate(
        account_id="account-1",
        booked_on=date(2026, 7, 3),
        amount=Decimal("44.00"),
        currency="HKD",
        description="Changed display text",
        fingerprint="ABCDEF1234",
    )
    result = detect_transaction_duplicates(
        candidate,
        (
            ExistingTransaction(
                transaction_id="transaction-1",
                account_id="account-1",
                booked_on=date(2026, 7, 1),
                amount=Decimal("42.00"),
                currency="HKD",
                description="Original display text",
                fingerprint="abcdef1234",
            ),
        ),
    )

    assert len(result.exact_matches) == 1
    assert result.exact_matches[0].match_kind == "exact_fingerprint"
    assert result.exact_matches[0].transaction_id == "transaction-1"
    assert result.exact_matches[0].confidence == 1.0
    assert "stored_fingerprint_equal" in {
        item.code for item in result.exact_matches[0].evidence
    }


def test_detect_transaction_duplicates_computes_a_canonical_fingerprint() -> None:
    candidate = TransactionCandidate(
        account_id="account-1",
        booked_on=date(2026, 7, 1),
        amount=Decimal("42.00"),
        currency="hkd",
        description="Ｃｏｆｆｅｅ  Shop",
    )
    result = detect_transaction_duplicates(
        candidate,
        (
            ExistingTransaction(
                transaction_id="transaction-1",
                account_id="account-1",
                booked_on=date(2026, 7, 1),
                amount=Decimal("42.0"),
                currency="HKD",
                description="coffee shop",
            ),
        ),
    )

    assert len(result.exact_matches) == 1
    assert result.exact_matches[0].match_kind == "exact_fingerprint"
    assert "canonical_fingerprint_equal" in {
        item.code for item in result.exact_matches[0].evidence
    }


def test_detect_transaction_duplicates_ranks_only_guarded_fuzzy_candidates() -> None:
    candidate = TransactionCandidate(
        account_id="account-1",
        booked_on=date(2026, 7, 3),
        amount=Decimal("42.00"),
        currency="HKD",
        description="STARBUCKS CENTRAL #1234",
    )
    result = detect_transaction_duplicates(
        candidate,
        (
            ExistingTransaction(
                transaction_id="matching",
                account_id="account-1",
                booked_on=date(2026, 7, 1),
                amount=Decimal("42"),
                currency="hkd",
                description="Starbucks Central",
            ),
            ExistingTransaction(
                transaction_id="wrong-account",
                account_id="account-2",
                booked_on=date(2026, 7, 2),
                amount=Decimal("42"),
                currency="HKD",
                description="Starbucks Central",
            ),
            ExistingTransaction(
                transaction_id="wrong-amount",
                account_id="account-1",
                booked_on=date(2026, 7, 2),
                amount=Decimal("43"),
                currency="HKD",
                description="Starbucks Central",
            ),
            ExistingTransaction(
                transaction_id="outside-window",
                account_id="account-1",
                booked_on=date(2026, 6, 20),
                amount=Decimal("42"),
                currency="HKD",
                description="Starbucks Central",
            ),
        ),
    )

    assert result.exact_matches == ()
    assert [item.transaction_id for item in result.fuzzy_matches] == ["matching"]
    match = result.fuzzy_matches[0]
    assert match.match_kind == "fuzzy"
    assert 0.8 <= match.confidence < 1.0
    assert {item.code for item in match.evidence} >= {
        "account_equal",
        "currency_equal",
        "amount_equal",
        "date_window",
        "description_similarity",
    }
