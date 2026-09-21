"""Canonical read-projection tests for LedgerTransactionRepository."""

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import (
    CurrentTransactionModel,
    LedgerModel,
    SubscriptionModel,
)
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.transaction_query import LedgerTransactionQueryRequest


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def scalars(self):
        return self


class _DummySession:
    def __init__(self, rows):
        self._rows = rows

    async def execute(self, _stmt):
        return _Result(self._rows)

    async def get(self, _model, _key):
        return None

    async def scalar(self, _stmt):
        return None


class _SourceSession:
    def __init__(self, rows):
        self._rows = rows

    async def get(self, model, key):
        return self._rows.get((model, key))

    async def scalar(self, _stmt):
        return None


class _TransactionQuerySession:
    def __init__(self, *, ledger: LedgerModel, rows: list[CurrentTransactionModel]):
        self._ledger = ledger
        self._rows = rows
        self._execute_count = 0

    async def execute(self, _stmt):
        self._execute_count += 1
        if self._execute_count == 1:
            return _Result([self._ledger])
        if self._execute_count == 2:
            return _Result(self._rows)
        raise AssertionError("an empty match page must not hydrate transaction rows")

    async def scalar(self, _stmt):
        return None


@pytest.mark.asyncio
async def test_query_transactions_reads_nonmatching_canonical_projection_rows(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    owner_user_id = "transaction-query-owner"
    ledger = LedgerModel(
        id=ledger_id,
        owner_user_id=owner_user_id,
        name="Primary Ledger",
        reporting_currency="HKD",
    )
    row = CurrentTransactionModel(
        id=uuid4(),
        ledger_id=ledger_id,
        account_id=uuid4(),
        journal_entry_id=uuid4(),
        entry_kind="expense",
        amount=Decimal("42.00"),
        currency="HKD",
        type="expense",
        date=date(2026, 8, 1),
        description="Coffee",
        tags=[],
        source_type="manual",
        source_id="manual:test",
        exclude_from_budget=False,
        exclude_from_ei=False,
    )
    session = _TransactionQuerySession(ledger=ledger, rows=[row])

    @asynccontextmanager
    async def _session_scope():
        yield session

    monkeypatch.setattr(
        "vestry.ledger.repositories.transaction.session_scope",
        _session_scope,
    )
    page = await LedgerTransactionRepository(
        owner_user_id=owner_user_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    ).query_transactions(
        LedgerTransactionQueryRequest(
            start_date=None,
            end_date=date(2026, 8, 11),
            transaction_types=("expense",),
            text_query="Kyoto",
            text_match="contains",
            account_ids_any=(),
            category_ids_any=(),
            tags_any=(),
            currencies_any=(),
            amount_min=None,
            amount_max=None,
            sort_by="transaction_date",
            sort_direction="desc",
            after_transaction_id=None,
            expected_source_revision=None,
            limit=50,
        )
    )

    assert page.rows == ()
    assert page.record_keys == ()


@pytest.mark.asyncio
async def test_resolve_category_filter_ids_includes_descendants():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    root = uuid4()
    child = uuid4()
    grandchild = uuid4()
    other = uuid4()
    session = _DummySession(
        [(root, None), (child, root), (grandchild, child), (other, None)]
    )

    ids = await repo._resolve_category_filter_ids(
        session=session,
        ledger_id="ledger-1",
        category_id=str(root),
        include_descendants=True,
    )

    assert ids == {root, child, grandchild}


@pytest.mark.asyncio
async def test_resolve_category_filter_ids_single_when_not_recursive():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    root = uuid4()
    child = uuid4()
    session = _DummySession([(root, None), (child, root)])

    ids = await repo._resolve_category_filter_ids(
        session=session,
        ledger_id="ledger-1",
        category_id=str(root),
        include_descendants=False,
    )

    assert ids == {root}


@pytest.mark.asyncio
async def test_resolve_category_filter_ids_none_when_no_category():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    session = _DummySession([])

    ids = await repo._resolve_category_filter_ids(
        session=session,
        ledger_id="ledger-1",
        category_id=None,
        include_descendants=True,
    )

    assert ids is None


@pytest.mark.asyncio
async def test_resolve_multiple_category_roots_unions_descendant_subtrees():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    first_root = uuid4()
    first_child = uuid4()
    second_root = uuid4()
    second_child = uuid4()
    session = _DummySession(
        [
            (first_root, None),
            (first_child, first_root),
            (second_root, None),
            (second_child, second_root),
        ]
    )

    ids = await repo._resolve_category_filters_ids(
        session=session,
        ledger_id="ledger-1",
        category_id=[str(first_root), str(second_root)],
        include_descendants=True,
    )

    assert ids == {first_root, first_child, second_root, second_child}


def test_build_conditions_adds_category_in_clause():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    cat_id = uuid4()
    conditions = repo._build_conditions(ledger_id="ledger-1", category_ids={cat_id})
    # ledger filter + category IN filter (no date/tag filters requested).
    rendered = [str(c) for c in conditions]
    assert any("category_id" in r for r in rendered)


def test_build_conditions_ors_multiple_tags_with_date_and_category_filters():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    conditions = repo._build_conditions(
        ledger_id="ledger-1",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        tag=["Fixed Expenses", "Daily Expenses"],
        category_ids={uuid4(), uuid4()},
    )

    rendered = [str(condition) for condition in conditions]
    assert len(conditions) == 5
    assert any("current_transactions.date >=" in condition for condition in rendered)
    assert any("current_transactions.date <=" in condition for condition in rendered)
    assert any(
        "current_transactions.category_id IN" in condition for condition in rendered
    )
    tag_condition = rendered[-1]
    assert "current_transactions.tags" in tag_condition
    assert " OR " in tag_condition


def test_build_conditions_negates_selected_tags_and_category_subtrees():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    conditions = repo._build_conditions(
        ledger_id="ledger-1",
        tag=["Fixed Expenses", "Daily Expenses"],
        category_ids={uuid4(), uuid4()},
        tag_operator="not",
        category_operator="not",
    )

    rendered = [str(condition) for condition in conditions]
    category_condition = next(
        condition for condition in rendered if "category_id" in condition
    )
    tag_condition = rendered[-1]
    assert "category_id IS NULL" in category_condition
    assert "NOT IN" in category_condition
    assert "NOT" in tag_condition
    assert "current_transactions.tags" in tag_condition


@pytest.mark.asyncio
async def test_map_one_exposes_subscription_source_icon_metadata():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    ledger_id = uuid4()
    transaction_id = uuid4()
    account_id = uuid4()
    journal_id = uuid4()
    subscription_id = uuid4()
    row = CurrentTransactionModel(
        id=transaction_id,
        ledger_id=ledger_id,
        account_id=account_id,
        journal_entry_id=journal_id,
        amount=Decimal("88.00"),
        currency="HKD",
        type="expense",
        date=date(2026, 6, 20),
        description="Claude",
        tags=[],
        external_ref=f"subscription:{subscription_id}:2026-06-20",
        entry_kind="subscription_charge",
        source_type="subscription",
        source_id=str(subscription_id),
        exclude_from_budget=False,
        exclude_from_ei=False,
    )
    subscription = SubscriptionModel(
        id=subscription_id,
        ledger_id=ledger_id,
        name="Claude Pro",
        source_url="https://apps.apple.com/us/app/claude-by-anthropic/id6473753684",
        icon_source="app_store",
        icon_key="claude",
        icon_url="https://cdn.example.test/claude.png",
        amount=Decimal("20.00"),
        currency="USD",
        account_id=account_id,
    )
    session = _SourceSession(
        {
            (SubscriptionModel, subscription_id): subscription,
        }
    )

    mapped = await repo._map_one(session, row)

    assert mapped.entry_kind == "subscription_charge"
    assert mapped.subscription_id == str(subscription_id)
    assert mapped.subscription_name == "Claude Pro"
    assert mapped.subscription_source_url == subscription.source_url
    assert mapped.subscription_icon_key == "claude"
    assert mapped.subscription_icon_url == "https://cdn.example.test/claude.png"
