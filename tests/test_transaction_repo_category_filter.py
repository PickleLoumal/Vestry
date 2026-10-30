"""Canonical read-projection tests for LedgerTransactionRepository."""

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import (
    AccountModel,
    CurrentTransactionModel,
    InstallmentModel,
    LedgerModel,
    SubscriptionModel,
)
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.transaction_query import LedgerTransactionQueryRequest


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["charge", "fee", "adjustment"])
@pytest.mark.parametrize("legacy", [False, True])
async def test_installment_identity_survives_description_prefix_ablation(kind, legacy):
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    ledger_id, plan_id = uuid4(), uuid4()
    source_type = "installment_fee" if kind == "fee" else "installment"
    occurrence = (
        f"installment_adjustment:{plan_id}:2026-09-28"
        if kind == "adjustment"
        else f"{source_type}:{plan_id}:3"
    )
    prefix = {
        "charge": "Installment",
        "fee": "Installment fee",
        "adjustment": "Installment adjustment",
    }[kind]
    description = "Kyoto/2026"
    if legacy:
        description = f"{prefix}: {description}"
        if kind != "adjustment":
            description += " (3/12)"
    row = CurrentTransactionModel(
        id=uuid4(),
        ledger_id=ledger_id,
        account_id=uuid4(),
        journal_entry_id=uuid4(),
        amount=Decimal("500"),
        currency="HKD",
        type="transfer" if kind == "adjustment" else "expense",
        date=date(2026, 9, 28),
        description=description,
        tags=["Fixed Expenses"],
        external_ref=occurrence,
        entry_kind={
            "charge": "installment_charge",
            "fee": "adjustment",
            "adjustment": "transfer",
        }[kind],
        source_type=source_type,
        source_id=str(plan_id),
        exclude_from_budget=False,
        exclude_from_ei=False,
    )
    plan = InstallmentModel(
        id=plan_id, ledger_id=ledger_id, name="Kyoto/2026", installments_total=12
    )
    session = _SourceSession({(InstallmentModel, plan_id): plan})

    mapped = (await repo._map_many(session, [row]))[0]

    assert mapped.description == "Kyoto/2026"
    assert mapped.installment_kind == kind
    assert mapped.installment_payment_number == (None if kind == "adjustment" else 3)
    assert mapped.installment_payments_total == (None if kind == "adjustment" else 12)
    assert mapped.amount == Decimal("500")
    assert mapped.tags == ["Fixed Expenses"]
    assert mapped.external_id == occurrence
    assert mapped.entry_kind == row.entry_kind
    assert row.description == description  # immutable journal source is untouched

    # Ablating source identity removes the business inference, even with matching text.
    row.source_type = "manual"
    without_source = (await repo._map_many(session, [row]))[0]
    assert without_source.installment_kind is None
    assert without_source.installment_payment_number is None
    assert without_source.description == description
    row.source_type = source_type
    row.external_ref = None
    without_occurrence = (await repo._map_many(session, [row]))[0]
    assert without_occurrence.installment_kind is None
    assert without_occurrence.installment_payment_number is None
    assert without_occurrence.description == description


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

    async def scalars(self, _stmt):
        return []

    async def get(self, _model, _key):
        return None

    async def scalar(self, _stmt):
        return None


class _SourceSession:
    def __init__(self, rows):
        self._rows = rows

    async def scalars(self, stmt):
        model = stmt.column_descriptions[0]["entity"]
        return [row for (kind, _), row in self._rows.items() if kind is model]

    async def get(self, _model, _key):
        raise AssertionError("transaction hydration must batch related records")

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
        return (
            self._ledger.reporting_currency
            if _stmt.column_descriptions[0].get("entity") is LedgerModel
            else None
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("matching_ledger", [True, False])
async def test_get_page_explicit_user_preserves_provider_and_ledger_scope(
    monkeypatch, matching_ledger
):
    ledger_id, account_id = uuid4(), uuid4()
    requested_ledger_id = ledger_id if matching_ledger else uuid4()
    statements = []
    ledger = LedgerModel(id=ledger_id, owner_user_id="page-owner")

    class Session:
        async def execute(self, statement):
            if statement.column_descriptions[0]["entity"] is LedgerModel:
                assert "page-owner" in statement.compile().params.values()
                return _Result([ledger])
            statements.append(statement)
            return _Result([])

        async def scalar(self, statement):
            statements.append(statement)
            return 0

    @asynccontextmanager
    async def scope():
        yield Session()

    async def map_many(scoped_repo, _session, rows):
        assert (
            scoped_repo._market_data_provider is CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )
        assert scoped_repo._owner_user_id == "page-owner"
        return rows

    monkeypatch.setattr("vestry.ledger.repositories.transaction.session_scope", scope)
    monkeypatch.setattr(LedgerTransactionRepository, "_map_many", map_many)
    repo = LedgerTransactionRepository(
        ledger_id=str(requested_ledger_id),
        owner_user_id="original-owner",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    request = {
        "page": 2,
        "limit": 10,
        "user_id": "page-owner",
        "account_id": str(account_id),
    }
    if matching_ledger:
        assert await repo.get_page(**request) == ([], 0)
        assert len(statements) == 2
        for statement in statements:
            params = statement.compile().params
            assert ledger_id in params.values()
            assert account_id in params.values()
        page_sql = str(
            statements[1].compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        assert "LIMIT 10 OFFSET 10" in page_sql
    else:
        with pytest.raises(ValueError, match="Ledger not found"):
            await repo.get_page(**request)
        assert not statements
    assert repo._owner_user_id == "original-owner"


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
    assert "NOT (" in category_condition
    assert "category_snapshot" in category_condition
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

    mapped = (await repo._map_many(session, [row]))[0]

    assert mapped.entry_kind == "subscription_charge"
    assert mapped.subscription_id == str(subscription_id)
    assert mapped.subscription_name == "Claude Pro"
    assert mapped.subscription_source_url == subscription.source_url
    assert mapped.subscription_icon_key == "claude"
    assert mapped.subscription_icon_url == "https://cdn.example.test/claude.png"


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("remove_guard", [False, True])
async def test_query_snapshot_guard_compares_source_not_display(
    monkeypatch, changed, remove_guard
):
    from vestry.ledger.repositories import transaction as module

    ledger_id, plan_id = uuid4(), uuid4()
    row = CurrentTransactionModel(
        id=uuid4(),
        ledger_id=ledger_id,
        account_id=uuid4(),
        journal_entry_id=uuid4(),
        entry_kind="installment_charge",
        amount=Decimal("42.00"),
        currency="HKD",
        type="expense",
        date=date(2026, 9, 1),
        description="Installment: Kyoto (3/12)",
        tags=[],
        source_type="installment",
        source_id=str(plan_id),
        external_ref=f"installment:{plan_id}:3",
        exclude_from_budget=False,
        exclude_from_ei=False,
    )
    frontier = SimpleNamespace(
        **{
            key: getattr(row, key)
            for key in (
                "id",
                "amount",
                "currency",
                "type",
                "date",
                "description",
                "journal_entry_id",
                "entry_kind",
                "exclude_from_ei",
                "exclude_from_budget",
                "account_id",
                "counter_account_id",
                "category_id",
                "tags",
            )
        }
    )
    if changed:
        row.amount = Decimal("99.00")

    class Session(_SourceSession):
        def __init__(self):
            super().__init__({})
            self.calls = 0

        async def execute(self, _stmt):
            self.calls += 1
            return _Result([frontier] if self.calls == 1 else [row])

        async def scalar(self, _stmt):
            return (
                "HKD"
                if _stmt.column_descriptions[0].get("entity") is LedgerModel
                else None
            )

    @asynccontextmanager
    async def scope():
        yield Session()

    monkeypatch.setattr(module, "session_scope", scope)
    if remove_guard:
        monkeypatch.setattr(
            module, "validate_selected_transaction_snapshot", lambda **_: None
        )
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    repo._resolve_ledger_id = AsyncMock(return_value=ledger_id)
    request = LedgerTransactionQueryRequest(
        start_date=None,
        end_date=date(2026, 9, 29),
        transaction_types=("expense",),
        text_query=None,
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
    if changed and not remove_guard:
        with pytest.raises(ValueError, match="source snapshot changed"):
            await repo.query_transactions(request)
    else:
        page = await repo.query_transactions(request)
        assert page.rows[0].description == "Kyoto"
        assert page.rows[0].amount == (
            Decimal("99.00") if changed else Decimal("42.00")
        )
        # Guard ablation admits a real change; correct placement only admits
        # harmless display normalization, with journal identity unchanged.
        assert page.rows[0].journal_entry_id == str(frontier.journal_entry_id)


@pytest.mark.asyncio
async def test_imported_source_links_are_batched_without_inventing_a_payment_number():
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    ledger_id = uuid4()
    rows = [
        CurrentTransactionModel(
            id=uuid4(),
            ledger_id=ledger_id,
            account_id=uuid4(),
            journal_entry_id=uuid4(),
            amount=Decimal("1184.57"),
            currency="HKD",
            type="expense",
            date=date(2026, 3, 16),
            description="Same merchant",
            tags=[],
            external_ref="imported-row",
            entry_kind="expense",
            source_type="cookie_csv",
            source_id="imported-row",
            exclude_from_budget=False,
            exclude_from_ei=False,
        )
        for _ in range(2)
    ]
    plan_ids = sorted([str(uuid4()), str(uuid4())])

    class Session(_SourceSession):
        link_reads = 0

        async def scalar(self, statement):
            if "jsonb_agg" in str(statement):
                self.link_reads += 1
                params = statement.compile().params
                assert ledger_id in params.values()
                assert [r.id for r in rows] in params.values()
                return [
                    {"transaction_id": str(rows[0].id), "plan_id": p}
                    for p in reversed(plan_ids)
                ]
            return None

    session = Session({})
    linked, unrelated = await repo._map_many(session, rows)
    assert session.link_reads == 1
    assert linked.installment_source_plan_ids == plan_ids
    assert linked.installment_kind is None
    assert linked.installment_payment_number is None
    assert unrelated.installment_source_plan_ids == []
    assert rows[0].description == "Same merchant"


@pytest.mark.asyncio
async def test_transaction_page_batches_accounts_and_skips_unused_fx_context():
    from vestry.ledger.models import FxExecutionContextModel

    ledger_id, account_id = uuid4(), uuid4()
    account = AccountModel(
        id=account_id, ledger_id=ledger_id, name="Card", type="credit_card"
    )
    rows = [
        CurrentTransactionModel(
            id=uuid4(),
            ledger_id=ledger_id,
            account_id=account_id,
            journal_entry_id=uuid4(),
            amount=Decimal("42.50"),
            currency="HKD",
            type="expense",
            date=date(2026, 9, 1),
            description="Imported",
            tags=[],
            entry_kind="expense",
            source_type="cookie_csv",
            source_id="csv-row",
            exclude_from_ei=False,
            exclude_from_budget=False,
        )
        for _ in range(3)
    ]

    class Session(_SourceSession):
        def __init__(self):
            super().__init__({(AccountModel, account_id): account})
            self.read_models = []

        async def scalars(self, statement):
            model = statement.column_descriptions[0]["entity"]
            self.read_models.append(model)
            if model is AccountModel:
                assert {account_id} == set(statement.compile().params["id_1"])
            return await super().scalars(statement)

    session = Session()
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    mapped = await repo._map_many(session, rows, include_fx=False)
    assert len(mapped) == 3
    assert {row.source_account for row in mapped} == {"Card"}
    assert session.read_models == [AccountModel]
    session.read_models.clear()
    await repo._map_many(session, rows)
    assert session.read_models == [AccountModel, FxExecutionContextModel]
