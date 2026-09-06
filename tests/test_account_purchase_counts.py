from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from vestry.ledger.repositories.account import LedgerAccountRepository


@pytest.mark.asyncio
async def test_purchase_counts_are_batched_owner_scoped_and_date_bounded():
    ledger_id = uuid4()
    account_id = uuid4()
    session = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(account_id, 7)]))
    )
    repo = LedgerAccountRepository(ledger_id=str(ledger_id))
    counts = await repo._purchase_counts_for_accounts_batch(
        session,
        [SimpleNamespace(id=account_id, ledger_id=ledger_id)],
        as_of=date(2026, 9, 5),
    )
    assert counts == {account_id: 7}
    session.execute.assert_awaited_once()
    compiled = session.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    assert "current_transactions" in str(compiled)
    assert "GROUP BY current_transactions.account_id" in str(compiled)
    assert compiled.params["date_1"] == date(2026, 6, 8)
    assert compiled.params["date_2"] == date(2026, 9, 5)
    assert compiled.params["type_1"] == "expense"
    assert compiled.params["account_id_1"] == [account_id]
    assert compiled.params["ledger_id_1"] == [ledger_id]


@pytest.mark.asyncio
async def test_empty_purchase_query_does_not_touch_database():
    session = SimpleNamespace(execute=AsyncMock())
    assert (
        await LedgerAccountRepository()._purchase_counts_for_accounts_batch(
            session, [], as_of=date(2026, 9, 5)
        )
        == {}
    )
    session.execute.assert_not_awaited()
