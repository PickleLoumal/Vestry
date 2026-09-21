from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CurrentTransactionModel,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository


class _GetSession:
    def __init__(self, rows: dict[tuple[object, object], object]) -> None:
        self._rows = rows
        self.execute_called = False

    async def get(self, model, key):
        return self._rows.get((model, key))

    async def execute(self, _statement):
        self.execute_called = True
        raise AssertionError("foreign ledger guard should stop before executing query")


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _ExecuteSession:
    def __init__(self) -> None:
        self.statement = None

    async def execute(self, statement):
        self.statement = statement
        return _ScalarRows([])


@pytest.mark.asyncio
async def test_transaction_account_lookup_is_scoped_to_current_ledger() -> None:
    ledger_id = uuid4()
    foreign_account_id = uuid4()
    session = _ExecuteSession()
    service = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    with pytest.raises(ValueError, match="Account not found"):
        await service._load_account_rows(
            session=session,
            ledger_id=ledger_id,
            transaction_type="transfer",
            account_ids=[foreign_account_id],
        )

    compiled = str(session.statement.compile(compile_kwargs={"literal_binds": True}))
    assert "accounts.ledger_id" in compiled
    assert ledger_id.hex in compiled


@pytest.mark.asyncio
async def test_subscription_rejects_foreign_ledger_account_id() -> None:
    ledger_id = uuid4()
    foreign_ledger_id = uuid4()
    account_id = uuid4()
    session = _GetSession(
        {
            (
                AccountModel,
                account_id,
            ): SimpleNamespace(id=account_id, ledger_id=foreign_ledger_id)
        }
    )

    with pytest.raises(ValueError, match="Account not found in ledger"):
        await LedgerSubscriptionRepository(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )._resolve_account_id_for_ledger(
            session=session,
            ledger_id=ledger_id,
            account_id=str(account_id),
        )


@pytest.mark.asyncio
async def test_installment_rejects_foreign_related_object_ids() -> None:
    ledger_id = uuid4()
    foreign_ledger_id = uuid4()
    account_id = uuid4()
    category_id = uuid4()
    transaction_id = uuid4()
    session = _GetSession(
        {
            (
                AccountModel,
                account_id,
            ): SimpleNamespace(id=account_id, ledger_id=foreign_ledger_id),
            (
                CategoryModel,
                category_id,
            ): SimpleNamespace(id=category_id, ledger_id=foreign_ledger_id),
            (
                CurrentTransactionModel,
                transaction_id,
            ): SimpleNamespace(id=transaction_id, ledger_id=foreign_ledger_id),
        }
    )
    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    with pytest.raises(ValueError, match="Account not found in ledger"):
        await repo._resolve_account_id_for_ledger(
            session=session,
            ledger_id=ledger_id,
            account_id=str(account_id),
        )

    with pytest.raises(ValueError, match="Category not found in ledger"):
        await repo._resolve_category_id_for_ledger(
            session=session,
            ledger_id=ledger_id,
            category_id=str(category_id),
        )

    with pytest.raises(ValueError, match="Source transaction not found in ledger"):
        await repo._resolve_source_transaction_id_for_ledger(
            session=session,
            ledger_id=ledger_id,
            source_transaction_id=str(transaction_id),
            account_id=account_id,
            currency="HKD",
            original_amount=None,
        )


@pytest.mark.asyncio
async def test_installment_accepts_parent_expense_category() -> None:
    ledger_id = uuid4()
    category_id = uuid4()
    session = _GetSession(
        {
            (
                CategoryModel,
                category_id,
            ): SimpleNamespace(id=category_id, ledger_id=ledger_id, type="expense")
        }
    )

    resolved = await LedgerInstallmentRepository()._resolve_category_id_for_ledger(
        session=session,
        ledger_id=ledger_id,
        category_id=str(category_id),
    )

    assert resolved == category_id
