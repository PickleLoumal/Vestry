from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import BudgetModel, LedgerModel
from vestry.ledger.repositories.budget import LedgerBudgetRepository


class _DummySession:
    def __init__(self, ledger: LedgerModel) -> None:
        self.ledger = ledger

    async def get(self, model, _key):
        if model is LedgerModel:
            return self.ledger
        return None


@pytest.mark.asyncio
async def test_budget_upsert_rejects_non_base_comparison_currency(monkeypatch) -> None:
    ledger_id = uuid4()
    session = _DummySession(
        LedgerModel(
            id=ledger_id,
            name="Primary",
            base_currency="USD",
        )
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerBudgetRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="comparison_currency must equal the ledger base currency"):
        await repo.upsert(
            period_type="month",
            period_value="2026-03",
            amount=Decimal("100"),
            currency="JPY",
            comparison_currency="HKD",
        )


@pytest.mark.asyncio
async def test_budget_vs_spending_respects_budget_exclusion_flag(monkeypatch) -> None:
    ledger_id = uuid4()
    budget_id = uuid4()
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "category_id": None,
                "amount_base": 10.0,
                "description": "Visible",
                "type": "expense",
                "transaction_date": None,
                "category": "Uncategorized",
            }
        ]
    )

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key):
            if model is LedgerModel:
                return LedgerModel(id=ledger_id, name="Primary", base_currency="HKD")
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=budget_id,
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                    )
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository._flow_rows",
        flow_rows_mock,
    )

    result = await repo.get_budget_vs_spending(period_type="month", period_value="2026-03")

    assert result["total_spent"] == 10.0
    assert flow_rows_mock.await_args.kwargs["respect_budget_exclusion"] is True
