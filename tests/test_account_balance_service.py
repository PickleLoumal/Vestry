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
async def test_account_balance_reconstructs_revision_embedded_by_snapshot() -> None:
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

    assert len(session.statements) == 2
    current_query, embedded_query = session.statements
    assert "journal_entries.status" in str(current_query)
    embedded_compiled = embedded_query.compile()
    assert opening_date in embedded_compiled.params.values()
    assert opening_recorded_at in embedded_compiled.params.values()
    assert "journal_entries.created_at" in str(embedded_query)
    assert "journal_entries.status_changed_at" in str(embedded_query)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("current_effects", "embedded_effects", "expected"),
    [
        ([Decimal("-15")], [Decimal("-10")], Decimal("95")),
        ([], [Decimal("-10")], Decimal("110")),
    ],
    ids=("pre-snapshot-revision-applies-only-delta", "pre-snapshot-void-reverses"),
)
async def test_precise_opening_snapshot_applies_revision_or_void_delta(
    current_effects: list[Decimal],
    embedded_effects: list[Decimal],
    expected: Decimal,
) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    account = SimpleNamespace(
        id=account_id,
        opening_balance=Decimal("100"),
        opening_balance_as_of=date(2026, 7, 15),
        opening_balance_recorded_at=datetime(
            2026, 7, 15, 11, 30, tzinfo=UTC
        ),
    )

    class _Rows:
        def __init__(self, effects: list[Decimal]) -> None:
            self._effects = effects

        def all(self):
            return [(account_id, effect) for effect in self._effects]

    class _Session:
        def __init__(self) -> None:
            self.results = iter((_Rows(current_effects), _Rows(embedded_effects)))

        async def execute(self, _statement):
            return next(self.results)

    balances = await compute_account_balances(
        session=_Session(),
        ledger_id=ledger_id,
        accounts=[account],
    )

    assert balances[account_id] == expected
