from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import AccountModel, PiggyBankEventModel, PiggyBankModel
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository


class _DummySession:
    def __init__(
        self,
        *,
        piggy_bank: PiggyBankModel,
        account: AccountModel | None = None,
        accounts: dict | None = None,
    ) -> None:
        self.piggy_bank = piggy_bank
        if accounts is not None:
            self._accounts = accounts
        elif account is not None:
            self._accounts = {account.id: account}
        else:
            self._accounts = {}
        self.added: list[object] = []
        self.piggy_count_for_account = 1

    async def get(self, model, key):
        if model is PiggyBankModel and key == self.piggy_bank.id:
            return self.piggy_bank
        if model is AccountModel:
            return self._accounts.get(key)
        return None

    async def scalar(self, _statement):
        """Return distinct goal count for account (sole-account merge)."""
        return self.piggy_count_for_account

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None

    async def execute(self, _statement):
        class _R:
            def scalars(self_inner):
                return self_inner

            def all(self_inner):
                return []

        return _R()

    async def delete(self, _obj):
        return None


async def _zero_account_balance(**_kwargs) -> Decimal:
    return Decimal("0")


@pytest.mark.asyncio
async def test_add_money_posts_transfer_and_records_event(monkeypatch) -> None:
    ledger_id = uuid4()
    linked_id = uuid4()
    funding_id = uuid4()
    piggy_bank_id = uuid4()
    linked_acc = AccountModel(
        id=linked_id,
        ledger_id=ledger_id,
        name="Goal savings",
        type="asset",
        currency="HKD",
    )
    funding_acc = AccountModel(
        id=funding_id,
        ledger_id=ledger_id,
        name="Checking",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Japan Trip",
        current_amount=Decimal("100"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(
        piggy_bank=piggy_bank,
        accounts={linked_id: linked_acc, funding_id: funding_acc},
    )

    journal_id = str(uuid4())

    async def _fake_tx(*_a, **_k):
        return {
            "success": True,
            "transaction": {"journal_entry_id": journal_id},
        }

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.compute_single_account_balance",
        _zero_account_balance,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, False, linked_acc)]),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.TransactionWriteService.create_transaction",
        AsyncMock(side_effect=_fake_tx),
    )

    result = await repo.add_money(
        str(piggy_bank_id),
        Decimal("25"),
        from_account_id=str(funding_id),
        to_account_id=str(linked_id),
    )

    assert result is not None
    assert result.current_amount == Decimal("125")
    assert len(session.added) == 1
    event = session.added[0]
    assert isinstance(event, PiggyBankEventModel)
    assert event.amount == Decimal("25")
    assert event.currency == "HKD"
    assert event.transaction_journal_id == journal_id


@pytest.mark.asyncio
async def test_remove_money_posts_transfer_and_records_negative_event(monkeypatch) -> None:
    ledger_id = uuid4()
    linked_id = uuid4()
    external_id = uuid4()
    piggy_bank_id = uuid4()
    linked_acc = AccountModel(
        id=linked_id,
        ledger_id=ledger_id,
        name="Goal savings",
        type="asset",
        currency="HKD",
    )
    external_acc = AccountModel(
        id=external_id,
        ledger_id=ledger_id,
        name="Checking",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Japan Trip",
        current_amount=Decimal("10"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(
        piggy_bank=piggy_bank,
        accounts={linked_id: linked_acc, external_id: external_acc},
    )

    journal_id = str(uuid4())

    async def _fake_tx(*_a, **_k):
        return {
            "success": True,
            "transaction": {"journal_entry_id": journal_id},
        }

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.compute_single_account_balance",
        _zero_account_balance,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, False, linked_acc)]),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.TransactionWriteService.create_transaction",
        AsyncMock(side_effect=_fake_tx),
    )

    result = await repo.remove_money(
        str(piggy_bank_id),
        Decimal("8"),
        from_account_id=str(linked_id),
        to_account_id=str(external_id),
    )

    assert result is not None
    assert result.current_amount == Decimal("2")
    assert len(session.added) == 1
    event = session.added[0]
    assert isinstance(event, PiggyBankEventModel)
    assert event.amount == Decimal("-8")
    assert event.currency == "HKD"
    assert event.transaction_journal_id == journal_id


@pytest.mark.asyncio
async def test_remove_money_raises_when_exceeds_virtual_balance(monkeypatch) -> None:
    ledger_id = uuid4()
    linked_id = uuid4()
    external_id = uuid4()
    piggy_bank_id = uuid4()
    linked_acc = AccountModel(
        id=linked_id,
        ledger_id=ledger_id,
        name="Goal savings",
        type="asset",
        currency="HKD",
    )
    external_acc = AccountModel(
        id=external_id,
        ledger_id=ledger_id,
        name="Checking",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Japan Trip",
        current_amount=Decimal("10"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(
        piggy_bank=piggy_bank,
        accounts={linked_id: linked_acc, external_id: external_acc},
    )

    create_tx = AsyncMock()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, False, linked_acc)]),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.TransactionWriteService.create_transaction",
        create_tx,
    )

    with pytest.raises(ValueError, match="exceeds"):
        await repo.remove_money(
            str(piggy_bank_id),
            Decimal("25"),
            from_account_id=str(linked_id),
            to_account_id=str(external_id),
        )

    create_tx.assert_not_called()


@pytest.mark.asyncio
async def test_add_money_rejects_destination_not_linked(monkeypatch) -> None:
    ledger_id = uuid4()
    linked_id = uuid4()
    stray_id = uuid4()
    piggy_bank_id = uuid4()
    linked_acc = AccountModel(
        id=linked_id,
        ledger_id=ledger_id,
        name="Linked",
        type="asset",
        currency="HKD",
    )
    stray_acc = AccountModel(
        id=stray_id,
        ledger_id=ledger_id,
        name="Not linked",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Trip",
        current_amount=Decimal("0"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(
        piggy_bank=piggy_bank,
        accounts={linked_id: linked_acc, stray_id: stray_acc},
    )
    create_tx = AsyncMock()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, False, linked_acc)]),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.TransactionWriteService.create_transaction",
        create_tx,
    )

    with pytest.raises(ValueError, match="linked"):
        await repo.add_money(
            str(piggy_bank_id),
            Decimal("10"),
            from_account_id=str(linked_id),
            to_account_id=str(stray_id),
        )

    create_tx.assert_not_called()


@pytest.mark.asyncio
async def test_map_piggy_single_unflagged_uses_stored_only(monkeypatch) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    piggy_bank_id = uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=ledger_id,
        name="HSBC Time Deposit",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Europe 2026",
        current_amount=Decimal("0"),
        target_amount=Decimal("25000"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(account=account, piggy_bank=piggy_bank)

    async def _balance(**_kwargs) -> Decimal:
        return Decimal("5000")

    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.compute_single_account_balance",
        _balance,
    )

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, False, account)]),
    )
    mapped = await repo._map_piggy_bank(session, piggy_bank)
    assert mapped.current_amount == Decimal("0")


@pytest.mark.asyncio
async def test_map_piggy_single_flagged_merges_ledger_balance(monkeypatch) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    piggy_bank_id = uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=ledger_id,
        name="HSBC Time Deposit",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Europe 2026",
        current_amount=Decimal("0"),
        target_amount=Decimal("25000"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(account=account, piggy_bank=piggy_bank)

    async def _balance(**_kwargs) -> Decimal:
        return Decimal("5000")

    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.compute_single_account_balance",
        _balance,
    )

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, True, account)]),
    )
    mapped = await repo._map_piggy_bank(session, piggy_bank)
    assert mapped.current_amount == Decimal("5000")
    assert mapped.percentage is not None and abs(mapped.percentage - 20.0) < 0.01


@pytest.mark.asyncio
async def test_map_piggy_skips_merge_when_shared_account(monkeypatch) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    piggy_bank_id = uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=ledger_id,
        name="HSBC",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Goal A",
        current_amount=Decimal("100"),
        target_amount=Decimal("10000"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(account=account, piggy_bank=piggy_bank)
    session.piggy_count_for_account = 2

    async def _balance(**_kwargs) -> Decimal:
        return Decimal("99999")

    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.compute_single_account_balance",
        _balance,
    )

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, False, account)]),
    )
    mapped = await repo._map_piggy_bank(session, piggy_bank)
    assert mapped.current_amount == Decimal("100")


@pytest.mark.asyncio
async def test_map_piggy_skips_merge_when_multiple_funding_accounts(monkeypatch) -> None:
    ledger_id = uuid4()
    a1 = uuid4()
    a2 = uuid4()
    piggy_bank_id = uuid4()
    acc1 = AccountModel(
        id=a1,
        ledger_id=ledger_id,
        name="CHK",
        type="asset",
        currency="HKD",
    )
    acc2 = AccountModel(
        id=a2,
        ledger_id=ledger_id,
        name="SAV",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Combo Goal",
        current_amount=Decimal("200"),
        target_amount=Decimal("10000"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(account=acc1, piggy_bank=piggy_bank)
    session.piggy_count_for_account = 1

    async def _balance(**_kwargs) -> Decimal:
        return Decimal("99999")

    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.compute_single_account_balance",
        _balance,
    )

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, False, acc1), (1, False, acc2)]),
    )
    mapped = await repo._map_piggy_bank(session, piggy_bank)
    assert mapped.current_amount == Decimal("200")


@pytest.mark.asyncio
async def test_map_piggy_multi_includes_requested_ledger_balances(monkeypatch) -> None:
    ledger_id = uuid4()
    a1 = uuid4()
    a2 = uuid4()
    piggy_bank_id = uuid4()
    acc1 = AccountModel(
        id=a1,
        ledger_id=ledger_id,
        name="CHK",
        type="asset",
        currency="HKD",
    )
    acc2 = AccountModel(
        id=a2,
        ledger_id=ledger_id,
        name="SAV",
        type="asset",
        currency="HKD",
    )
    piggy_bank = PiggyBankModel(
        id=piggy_bank_id,
        ledger_id=ledger_id,
        name="Combo Goal",
        current_amount=Decimal("0"),
        target_amount=Decimal("10000"),
        currency="HKD",
        target_currency="HKD",
        active=True,
    )
    session = _DummySession(account=acc1, piggy_bank=piggy_bank)

    calls: list[str] = []

    async def _balance(*, account, **_kwargs):
        calls.append(str(account.id))
        if account.id == a1:
            return Decimal("100")
        return Decimal("50")

    monkeypatch.setattr(
        "vestry.ledger.repositories.piggy_bank.compute_single_account_balance",
        _balance,
    )

    repo = LedgerPiggyBankRepository()
    monkeypatch.setattr(
        repo,
        "_load_linked_accounts",
        AsyncMock(return_value=[(0, True, acc1), (1, True, acc2)]),
    )
    mapped = await repo._map_piggy_bank(session, piggy_bank)
    assert mapped.current_amount == Decimal("150")
    assert len(calls) == 2
