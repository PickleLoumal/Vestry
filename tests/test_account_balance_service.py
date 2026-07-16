from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.ledger.services.account_balance import compute_account_balances


class _EmptyResult:
    def all(self):
        return []


@pytest.mark.asyncio
async def test_account_balance_counts_only_effective_journal_entries() -> None:
    class _Session:
        def __init__(self) -> None:
            self.statements = []

        async def execute(self, statement):
            self.statements.append(statement)
            return _EmptyResult()

    ledger_id = uuid4()
    account = SimpleNamespace(id=uuid4(), opening_balance=Decimal("100"))
    session = _Session()

    result = await compute_account_balances(
        session=session,
        ledger_id=ledger_id,
        accounts=[account],
    )

    assert result[account.id] == Decimal("100")
    journal_query = session.statements[-1]
    assert "journal_entries.status" in str(journal_query)
    assert "posted" in journal_query.compile().params.values()


@pytest.mark.asyncio
async def test_account_balance_counts_activity_after_opening_balance_date_only() -> None:
    class _Session:
        def __init__(self) -> None:
            self.statements = []

        async def execute(self, statement):
            self.statements.append(statement)
            return _EmptyResult()

    ledger_id = uuid4()
    opening_date = __import__("datetime").date(2026, 7, 15)
    account = SimpleNamespace(
        id=uuid4(),
        opening_balance=Decimal("100"),
        opening_balance_as_of=opening_date,
    )
    session = _Session()

    await compute_account_balances(
        session=session,
        ledger_id=ledger_id,
        accounts=[account],
    )

    for statement in session.statements:
        assert opening_date in statement.compile().params.values()
