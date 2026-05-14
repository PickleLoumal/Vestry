from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import CategoryModel, LedgerModel
from vestry.ledger.repositories.category import LedgerCategoryRepository


@pytest.mark.asyncio
async def test_category_list_excludes_internal_fx_fee(monkeypatch) -> None:
    ledger_id = uuid4()
    food = CategoryModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="餐饮",
        type="expense",
        is_budgetable=True,
    )
    fx_fee = CategoryModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="fx_fee",
        type="expense",
        is_budgetable=False,
    )

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return [food, fx_fee]

    class _Session:
        async def get(self, model, _key):
            if model is LedgerModel:
                return LedgerModel(id=ledger_id, name="Primary", reporting_currency="HKD")
            return None

        async def execute(self, _stmt):
            return _Result()

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.list_categories()

    assert [item["name"] for item in result] == ["餐饮"]
