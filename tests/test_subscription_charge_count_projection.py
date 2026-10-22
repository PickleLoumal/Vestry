from contextlib import asynccontextmanager
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from vestry.ledger.repositories import transaction as module


async def test_count_projection_keeps_the_same_page_and_link_identity(monkeypatch):
    ledger, linked, foreign, missing = [uuid4() for _ in range(4)]

    def row(source_type, source_id, day):
        return SimpleNamespace(
            source_type=source_type, source_id=str(source_id), date=day
        )

    rows = [
        row("subscription", linked, date(2026, 1, 1)),
        row("subscription", linked, date(2027, 1, 1)),
        row("subscription", linked, date(2025, 12, 31)),
        row("manual", linked, date(2026, 3, 1)),
        row("subscription", missing, date(2026, 3, 1)),
        row("subscription", foreign, date(2026, 3, 1)),
    ]
    session = SimpleNamespace(
        scalars=AsyncMock(
            side_effect=[SimpleNamespace(all=lambda: rows), iter([linked])]
        )
    )

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr(module, "session_scope", scope)
    repo = module.LedgerTransactionRepository(market_data_provider=object())
    repo._resolve_ledger_id = AsyncMock(return_value=ledger)
    counts = await repo.subscription_charge_counts(start_date=date(2026, 1, 1))
    assert counts == {str(linked): 2}
    first, second = [call.args[0] for call in session.scalars.call_args_list]
    compiled = first.compile()
    assert 500 in compiled.params.values()
    assert ledger in compiled.params.values()
    sql = str(compiled)
    assert "date >=" not in sql  # Filter after the original global page boundary.
    assert "date DESC" in sql and "created_at DESC" in sql and "id DESC" in sql
    assert "amount" not in sql and "currency" not in sql
    assert ledger in second.compile().params.values()


async def test_empty_count_projection_does_not_load_subscriptions(monkeypatch):
    session = SimpleNamespace(
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: []))
    )

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr(module, "session_scope", scope)
    repo = module.LedgerTransactionRepository(market_data_provider=object())
    repo._resolve_ledger_id = AsyncMock(return_value=uuid4())
    assert await repo.subscription_charge_counts(start_date=date(2026, 1, 1)) == {}
    session.scalars.assert_awaited_once()
