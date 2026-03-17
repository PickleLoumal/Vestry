from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import LedgerModel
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
