from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    PiggyBankModel,
    TransactionModel,
)
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository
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
    service = TransactionWriteService()

    with pytest.raises(ValueError, match="Account not found"):
        await service._load_account_rows(
            session=session,
            ledger_id=ledger_id,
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
        await LedgerSubscriptionRepository()._resolve_account_id_for_ledger(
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
                TransactionModel,
                transaction_id,
            ): SimpleNamespace(id=transaction_id, ledger_id=foreign_ledger_id),
        }
    )
    repo = LedgerInstallmentRepository()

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
        )


@pytest.mark.asyncio
async def test_goal_rejects_foreign_linked_piggy_bank() -> None:
    ledger_id = uuid4()
    foreign_ledger_id = uuid4()
    piggy_bank_id = uuid4()
    session = _GetSession(
        {
            (
                PiggyBankModel,
                piggy_bank_id,
            ): SimpleNamespace(id=piggy_bank_id, ledger_id=foreign_ledger_id)
        }
    )

    with pytest.raises(ValueError, match="Piggy bank not found in ledger"):
        await LedgerGoalRepository()._resolve_linked_piggy_bank_id(
            session=session,
            ledger_id=ledger_id,
            piggy_bank_id=str(piggy_bank_id),
        )


@pytest.mark.asyncio
async def test_piggy_bank_events_stop_before_history_query_for_foreign_ledger(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    foreign_ledger_id = uuid4()
    piggy_bank_id = uuid4()
    session = _GetSession(
        {
            (
                PiggyBankModel,
                piggy_bank_id,
            ): SimpleNamespace(id=piggy_bank_id, ledger_id=foreign_ledger_id)
        }
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.session_scope",
        _fake_session_scope,
    )
    async def _resolve_ledger_id(_session):
        return ledger_id

    monkeypatch.setattr(repo, "_resolve_ledger_id", _resolve_ledger_id)

    assert await repo.get_events(str(piggy_bank_id)) == []
    assert session.execute_called is False
