from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from vestry.ledger import reconcile


@pytest.mark.asyncio
async def test_explicit_empty_targets_do_not_use_cookie_defaults(monkeypatch) -> None:
    def fail_session_scope():
        raise AssertionError("empty reconciliation must not access the database")

    monkeypatch.setattr(reconcile, "session_scope", fail_session_scope)

    result = await reconcile.reconcile_opening_balances(
        {},
        owner_user_id="owner-1",
        ledger_id="00000000-0000-0000-0000-000000000001",
    )

    assert result == {"updated": [], "errors": []}


@pytest.mark.asyncio
async def test_reconcile_requires_explicit_targets(monkeypatch) -> None:
    def fail_session_scope():
        raise AssertionError("missing targets must not access the database")

    monkeypatch.setattr(reconcile, "session_scope", fail_session_scope)

    with pytest.raises(ValueError, match="target_balances is required"):
        await reconcile.reconcile_opening_balances(
            None,
            owner_user_id="owner-1",
            ledger_id="00000000-0000-0000-0000-000000000001",
        )


@pytest.mark.asyncio
async def test_reconcile_only_loads_explicit_accounts_from_owned_ledger(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    account_id = uuid4()

    class _Rows:
        def scalars(self):
            return self

        def all(self):
            return []

    class _Session:
        def __init__(self) -> None:
            self.scalar_statements = []
            self.execute_statements = []

        async def scalar(self, statement):
            self.scalar_statements.append(statement)
            return SimpleNamespace(id=ledger_id, owner_user_id="owner-1")

        async def execute(self, statement):
            self.execute_statements.append(statement)
            return _Rows()

        async def flush(self):
            raise AssertionError("unknown account must not mutate data")

    session = _Session()

    @asynccontextmanager
    async def _session_scope():
        yield session

    monkeypatch.setattr(reconcile, "session_scope", _session_scope)

    result = await reconcile.reconcile_opening_balances(
        {str(account_id): (Decimal("100.00"), "HKD")},
        owner_user_id="owner-1",
        ledger_id=str(ledger_id),
    )

    assert result == {
        "updated": [],
        "errors": [f"Account not found in owned ledger: {account_id}"],
    }
    ledger_query = str(
        session.scalar_statements[0].compile(compile_kwargs={"literal_binds": True})
    )
    account_query = str(
        session.execute_statements[0].compile(compile_kwargs={"literal_binds": True})
    )
    assert "ledgers.owner_user_id" in ledger_query
    assert ledger_id.hex in ledger_query
    assert "accounts.ledger_id" in account_query
    assert UUID(str(account_id)).hex in account_query


@pytest.mark.asyncio
async def test_reconcile_updates_only_the_explicit_account(monkeypatch) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    ledger = SimpleNamespace(id=ledger_id, owner_user_id="owner-1", name="Personal")
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        name="Cash",
        currency="HKD",
        opening_balance=Decimal("0"),
    )

    class _Rows:
        def scalars(self):
            return self

        def all(self):
            return [account]

    class _Session:
        def __init__(self) -> None:
            self.scalar_results = iter(
                [ledger, Decimal("50"), Decimal("20"), Decimal("10"), Decimal("5")]
            )
            self.scalar_statements = []
            self.flush_count = 0

        async def scalar(self, statement):
            self.scalar_statements.append(statement)
            return next(self.scalar_results)

        async def execute(self, _statement):
            return _Rows()

        async def flush(self):
            self.flush_count += 1

    session = _Session()

    @asynccontextmanager
    async def _session_scope():
        yield session

    monkeypatch.setattr(reconcile, "session_scope", _session_scope)

    result = await reconcile.reconcile_opening_balances(
        {str(account_id): (Decimal("200.00"), "hkd")},
        owner_user_id="owner-1",
        ledger_id=str(ledger_id),
    )

    assert account.opening_balance == Decimal("175.00")
    assert result["errors"] == []
    assert result["updated"] == [
        {
            "account_id": str(account_id),
            "name": "Cash",
            "ledger_id": str(ledger_id),
            "ledger": "Personal",
            "target": 200.0,
            "currency": "HKD",
            "total_net_from_tx": 25.0,
            "opening_balance_set": 175.0,
        }
    ]
    assert session.flush_count == 1
    for statement in session.scalar_statements[1:]:
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        assert "transactions.ledger_id" in compiled
        assert ledger_id.hex in compiled
