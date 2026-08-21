from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write


@pytest.mark.asyncio
async def test_account_write_lock_orders_ids_and_refreshes_locked_rows() -> None:
    ledger_id = uuid4()
    first_id, second_id = sorted((uuid4(), uuid4()), key=str)
    rows = [SimpleNamespace(id=first_id), SimpleNamespace(id=second_id)]

    class _Scalars:
        def all(self):
            return rows

    class _Result:
        def scalars(self):
            return _Scalars()

    class _Session:
        statement = None

        async def execute(self, statement):
            self.statement = statement
            return _Result()

    session = _Session()
    locked = await lock_ledger_accounts_for_write(
        session,
        ledger_id=ledger_id,
        account_ids=[second_id, first_id, second_id],
    )

    assert list(locked) == [first_id, second_id]
    assert session.statement is not None
    assert "FOR UPDATE" in str(session.statement)
    assert "ORDER BY accounts.id" in str(session.statement)
    assert session.statement.get_execution_options()["populate_existing"] is True
    assert any(
        "AccountModel.credit_card_profile" in str(option.path)
        for option in session.statement._with_options
    )
