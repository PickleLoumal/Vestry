"""Category repository tree / stats / reorder behavior."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import CategoryModel, LedgerModel
from vestry.ledger.repositories.category import (
    CategoryHasChildrenError,
    CategoryReorderError,
    LedgerCategoryRepository,
)


def _category(**kwargs) -> CategoryModel:
    defaults = {
        "id": uuid4(),
        "ledger_id": kwargs.get("ledger_id", uuid4()),
        "name": "Cat",
        "type": "expense",
        "is_budgetable": True,
        "sort_order": 0,
        "color": None,
        "notes": None,
        "icon_key": None,
        "parent_id": None,
        "created_at": None,
    }
    defaults.update(kwargs)
    return CategoryModel(**defaults)


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalars(self):
        return self

    def all(self):
        return self._value


class _Session:
    def __init__(self, *, ledger_id, categories, execute_handler=None):
        self.ledger_id = ledger_id
        self.categories = {row.id: row for row in categories}
        self._execute_handler = execute_handler
        self.deleted: list[CategoryModel] = []

    async def get(self, model, key):
        if model is LedgerModel:
            return LedgerModel(
                id=self.ledger_id,
                name="Primary",
                reporting_currency="HKD",
            )
        if model is CategoryModel:
            return self.categories.get(key)
        return None

    async def execute(self, stmt):
        if self._execute_handler is not None:
            handled = self._execute_handler(stmt)
            if handled is not None:
                return handled
        return _ScalarResult(list(self.categories.values()))

    async def scalar(self, stmt):
        handled = None
        if self._execute_handler is not None:
            handled = self._execute_handler(stmt)
        if handled is not None:
            if hasattr(handled, "all"):
                rows = handled.all()
                return rows[0] if rows else 0
            return handled
        # Fallback: child count queries
        return 0

    def add(self, row):
        self.categories[row.id] = row

    async def delete(self, row):
        self.deleted.append(row)
        self.categories.pop(row.id, None)

    async def flush(self):
        return None


@pytest.mark.asyncio
async def test_category_list_excludes_internal_fx_fee(monkeypatch) -> None:
    ledger_id = uuid4()
    food = _category(ledger_id=ledger_id, name="餐饮")
    fx_fee = _category(ledger_id=ledger_id, name="fx_fee", is_budgetable=False)

    session = _Session(ledger_id=ledger_id, categories=[food, fx_fee])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_transaction_stats", AsyncMock(return_value={}))

    result = await repo.list_categories()

    assert [item["name"] for item in result] == ["餐饮"]


@pytest.mark.asyncio
async def test_category_list_includes_stats_and_sort_order(monkeypatch) -> None:
    ledger_id = uuid4()
    a = _category(ledger_id=ledger_id, name="A", sort_order=1, color="#112233")
    b = _category(ledger_id=ledger_id, name="B", sort_order=0)
    session = _Session(ledger_id=ledger_id, categories=[a, b])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_transaction_stats",
        AsyncMock(
            return_value={
                a.id: {"transaction_count": 3, "last_applied_at": date(2026, 7, 1)},
            }
        ),
    )

    result = await repo.list_categories()

    assert [item["name"] for item in result] == ["B", "A"]
    a_item = next(item for item in result if item["name"] == "A")
    assert a_item["color"] == "#112233"
    assert a_item["sort_order"] == 1
    assert a_item["transaction_count"] == 3
    assert a_item["last_applied_at"] is not None


@pytest.mark.asyncio
async def test_delete_blocks_when_category_has_children(monkeypatch) -> None:
    ledger_id = uuid4()
    parent = _category(ledger_id=ledger_id, name="Group")
    child = _category(ledger_id=ledger_id, name="Label", parent_id=parent.id)
    session = _Session(ledger_id=ledger_id, categories=[parent, child])

    async def _scalar(_stmt):
        return 1

    session.scalar = _scalar  # type: ignore[method-assign]

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(CategoryHasChildrenError):
        await repo.delete(str(parent.id))


@pytest.mark.asyncio
async def test_reorder_rejects_cross_type(monkeypatch) -> None:
    ledger_id = uuid4()
    expense_root = _category(ledger_id=ledger_id, name="Food", type="expense")
    income_root = _category(ledger_id=ledger_id, name="Salary", type="income")
    label = _category(
        ledger_id=ledger_id, name="Groceries", type="expense", parent_id=expense_root.id
    )
    session = _Session(
        ledger_id=ledger_id, categories=[expense_root, income_root, label]
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_transaction_stats", AsyncMock(return_value={}))

    with pytest.raises(CategoryReorderError, match="across income/expense"):
        await repo.reorder(
            [
                {
                    "id": str(label.id),
                    "parent_id": str(income_root.id),
                    "sort_order": 0,
                }
            ]
        )


@pytest.mark.asyncio
async def test_reorder_rejects_depth_greater_than_one(monkeypatch) -> None:
    ledger_id = uuid4()
    root = _category(ledger_id=ledger_id, name="Root")
    mid = _category(ledger_id=ledger_id, name="Mid", parent_id=root.id)
    leaf = _category(ledger_id=ledger_id, name="Leaf")
    session = _Session(ledger_id=ledger_id, categories=[root, mid, leaf])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_transaction_stats", AsyncMock(return_value={}))

    with pytest.raises(CategoryReorderError, match="one parent level"):
        await repo.reorder(
            [
                {
                    "id": str(leaf.id),
                    "parent_id": str(mid.id),
                    "sort_order": 0,
                }
            ]
        )


@pytest.mark.asyncio
async def test_create_rejects_nesting_under_label(monkeypatch) -> None:
    ledger_id = uuid4()
    root = _category(ledger_id=ledger_id, name="Root")
    mid = _category(ledger_id=ledger_id, name="Mid", parent_id=root.id)
    session = _Session(ledger_id=ledger_id, categories=[root, mid])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="one parent level"):
        await repo.create(name="TooDeep", parent_id=str(mid.id))
