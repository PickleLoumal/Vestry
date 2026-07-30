from datetime import UTC, date, datetime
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
async def test_account_balance_uses_date_and_recorded_time_after_snapshot() -> None:
    class _Session:
        def __init__(self) -> None:
            self.statements = []

        async def execute(self, statement):
            self.statements.append(statement)
            return _EmptyResult()

    ledger_id = uuid4()
    opening_date = date(2026, 7, 15)
    opening_recorded_at = datetime(2026, 7, 15, 11, 30, tzinfo=UTC)
    account = SimpleNamespace(
        id=uuid4(),
        opening_balance=Decimal("100"),
        opening_balance_as_of=opening_date,
        opening_balance_recorded_at=opening_recorded_at,
    )
    session = _Session()

    await compute_account_balances(
        session=session,
        ledger_id=ledger_id,
        accounts=[account],
    )

    for statement in session.statements:
        compiled = statement.compile()
        assert opening_date in compiled.params.values()
        assert opening_recorded_at in compiled.params.values()
        assert "created_at" in str(statement)
