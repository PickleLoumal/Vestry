"""Subscription payment history uses the canonical transaction pagination path."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.presentation.routers import transactions


@pytest.mark.asyncio
async def test_subscription_filter_applies_to_count_and_page_before_limit(monkeypatch):
    subscription_id, ledger_id = uuid4(), uuid4()
    statements = []

    class Result:
        def scalars(self):
            return self

        def all(self):
            return []

    class Session:
        async def scalar(self, statement):
            statements.append(statement)
            return 12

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
    monkeypatch.setattr(repo, "_map_many", AsyncMock(return_value=[]))
    _, total = await repo.get_page(
        page=1, limit=10, subscription_id=str(subscription_id)
    )
    assert total == 12
    for statement in statements:
        sql = str(
            statement.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        assert f"ledger_id = '{ledger_id}'" in sql
        assert "source_type = 'subscription'" in sql
        assert f"source_id = '{subscription_id}'" in sql
    page_sql = str(
        statements[1].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert (
        "ORDER BY current_transactions.date DESC, current_transactions.created_at DESC"
        in page_sql
    )
    assert "LIMIT 10 OFFSET 0" in page_sql


@pytest.mark.parametrize("date_filtered", [False, True])
def test_list_route_passes_subscription_scope_and_rejects_invalid_id(
    monkeypatch, date_filtered
):
    subscription_id = str(uuid4())
    repo = AsyncMock()
    repo.get_page.return_value = ([], 0)
    repo.get_by_date_range.return_value = []
    monkeypatch.setattr(transactions, "_get_repo", lambda: repo)
    ledger = AsyncMock()
    ledger.get_reporting_currency.return_value = "HKD"
    monkeypatch.setattr(transactions, "_get_ledger_repo", lambda: ledger)
    monkeypatch.setattr(
        transactions.LedgerAnalyticsRepository,
        "convert_projection_amounts_to_base",
        AsyncMock(return_value=[]),
    )
    app = FastAPI()
    app.include_router(transactions.router, prefix="/transactions")
    app.dependency_overrides[transactions.get_current_user] = lambda: "test-user"
    client = TestClient(app)
    params = {"subscription_id": subscription_id, "limit": 10}
    if date_filtered:
        params.update(start_date="2026-09-01", end_date="2026-09-05")
    response = client.get("/transactions/list", params=params)
    assert response.status_code == 200
    method = repo.get_by_date_range if date_filtered else repo.get_page
    assert method.call_args.kwargs["subscription_id"] == subscription_id
    if not date_filtered:
        assert method.call_args.kwargs["limit"] == 10
    assert (
        client.get(
            "/transactions/list", params={"subscription_id": "invalid"}
        ).status_code
        == 422
    )
