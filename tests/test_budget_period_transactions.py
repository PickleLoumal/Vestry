"""Budget drill-downs filter and page before transaction hydration."""

from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.repositories.transaction import LedgerTransactionRepository


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bounds",
    [
        (date(2026, 10, 1), date(2026, 10, 16)),
        (date(2026, 10, 1), None),
        (None, date(2026, 10, 16)),
    ],
)
async def test_root_and_dates_apply_to_count_and_page_before_hydration(
    monkeypatch, bounds
):
    ledger_id, root_id = uuid4(), uuid4()
    statements = []
    rows = [object(), object()]

    class Result:
        def scalars(self):
            return self

        def all(self):
            return rows

    class Session:
        async def scalar(self, statement):
            statements.append(statement)
            return 22

        async def execute(self, statement):
            statements.append(statement)
            return Result()

    @asynccontextmanager
    async def session_scope():
        yield Session()

    monkeypatch.setattr(
        "vestry.ledger.repositories.transaction.session_scope", session_scope
    )
    repo = LedgerTransactionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    hydrate = AsyncMock(return_value=["row-21", "row-22"])
    monkeypatch.setattr(repo, "_map_many", hydrate)
    result, total = await repo.get_page(
        page=2,
        limit=20,
        root_category_id=str(root_id),
        start_date=bounds[0],
        end_date=bounds[1],
    )
    assert (result, total) == (["row-21", "row-22"], 22)
    assert hydrate.await_args.args[1] is rows
    sql = [
        str(
            s.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        for s in statements
    ]
    for query in sql:
        assert f"ledger_id = '{ledger_id}'" in query
        assert "category_snapshot ->> 'root_id'" in query
        assert str(root_id) in query
        if bounds[0]:
            assert "date >= '2026-10-01'" in query
        if bounds[1]:
            assert "date <= '2026-10-16'" in query
    assert "LIMIT 20 OFFSET 20" in sql[1]
    assert "current_transactions.id DESC" in sql[1]
