from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import AccountModel, PiggyBankEventModel, PiggyBankModel
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository


class _DummySession:
    def __init__(self, *, account: AccountModel, piggy_bank: PiggyBankModel) -> None:
        self.account = account
        self.piggy_bank = piggy_bank
        self.added: list[object] = []

    async def get(self, model, key):
        if model is PiggyBankModel and key == self.piggy_bank.id:
            return self.piggy_bank
        if model is AccountModel and key == self.account.id:
            return self.account
        return None

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None


@pytest.mark.asyncio
async def test_add_money_stays_virtual_and_records_event(monkeypatch) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    piggy_bank_id = uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=ledger_id,
        name="HSBC One",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        account_id=account_id,
        name="Japan Trip",
        current_amount=Decimal("100"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(account=account, piggy_bank=piggy_bank)

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.add_money(str(piggy_bank_id), Decimal("25"))

    assert result is not None
    assert result.current_amount == Decimal("125")
    assert len(session.added) == 1
    event = session.added[0]
    assert isinstance(event, PiggyBankEventModel)
    assert event.amount == Decimal("25")
    assert event.currency == "HKD"
    assert event.transaction_journal_id is None


@pytest.mark.asyncio
async def test_remove_money_stays_virtual_and_clamps_at_zero(monkeypatch) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    piggy_bank_id = uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=ledger_id,
        name="HSBC One",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        account_id=account_id,
        name="Japan Trip",
        current_amount=Decimal("10"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(account=account, piggy_bank=piggy_bank)

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.remove_money(str(piggy_bank_id), Decimal("25"))

    assert result is not None
    assert result.current_amount == Decimal("0")
    assert len(session.added) == 1
    event = session.added[0]
    assert isinstance(event, PiggyBankEventModel)
    assert event.amount == Decimal("-25")
    assert event.currency == "HKD"
    assert event.transaction_journal_id is None
