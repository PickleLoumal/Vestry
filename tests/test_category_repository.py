"""Category repository tree / stats / reorder behavior."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from vestry.ledger.models import CategoryModel, LedgerModel
from vestry.ledger.repositories.category import (
    CategoryHasChildrenError,
    CategoryReorderError,
    LedgerCategoryRepository,
)
from vestry.presentation.routers.categories import (
    bulk_delete_categories,
    update_category,
)
from vestry.presentation.schemas.categories import (
    CategoryBulkDeleteRequest,
    CategoryCreateRequest,
    CategoryUpdateRequest,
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


def test_category_request_trims_names_and_rejects_blank_names() -> None:
    assert CategoryCreateRequest(name="  Food  ").name == "Food"
    assert CategoryUpdateRequest(name="  Groceries  ").name == "Groceries"

    with pytest.raises(ValidationError):
        CategoryCreateRequest(name="   ")
    with pytest.raises(ValidationError):
        CategoryUpdateRequest(name="\t")


@pytest.mark.asyncio
async def test_category_repository_normalizes_name_before_persisting(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    session = _Session(ledger_id=ledger_id, categories=[])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.create(name="  Food  ")

    assert result["name"] == "Food"
    assert next(iter(session.categories.values())).name == "Food"


@pytest.mark.asyncio
async def test_category_repository_rejects_malformed_hex_color(monkeypatch) -> None:
    ledger_id = uuid4()
    session = _Session(ledger_id=ledger_id, categories=[])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="#RRGGBB"):
        await repo.create(name="Food", color="#12#456")

    assert session.categories == {}


@pytest.mark.asyncio
async def test_create_rejects_casefold_duplicate_within_same_parent(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    existing = _category(ledger_id=ledger_id, name="Straße")
    session = _Session(ledger_id=ledger_id, categories=[existing])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="unique within the same parent"):
        await repo.create(name="STRASSE")


@pytest.mark.asyncio
async def test_update_rejects_type_change_that_would_split_the_tree(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    parent = _category(ledger_id=ledger_id, name="Food", type="expense")
    child = _category(
        ledger_id=ledger_id,
        name="Groceries",
        type="expense",
        parent_id=parent.id,
    )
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

    with pytest.raises(ValueError, match="child categories"):
        await repo.update(str(parent.id), category_type="income")


@pytest.mark.asyncio
async def test_delete_preserves_category_with_financial_history(monkeypatch) -> None:
    ledger_id = uuid4()
    category = _category(ledger_id=ledger_id, name="Food")
    session = _Session(ledger_id=ledger_id, categories=[category])
    session.scalar = AsyncMock(side_effect=[0, uuid4()])  # type: ignore[method-assign]

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    assert await repo.delete(str(category.id)) is True
    assert category.archived_at is not None
    assert session.deleted == []


@pytest.mark.asyncio
async def test_bulk_delete_removes_selection_in_one_repository_operation(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    first = _category(ledger_id=ledger_id, name="First")
    second = _category(ledger_id=ledger_id, name="Second")
    session = _Session(ledger_id=ledger_id, categories=[first, second])

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerCategoryRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.category.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    deleted_count = await repo.delete_many([str(first.id), str(second.id)])

    assert deleted_count == 2
    assert {row.id for row in session.deleted} == {first.id, second.id}


@pytest.mark.asyncio
async def test_bulk_delete_router_uses_atomic_repository_operation() -> None:
    first_id = str(uuid4())
    second_id = str(uuid4())
    repo = type("Repo", (), {})()
    repo.delete_many = AsyncMock(return_value=2)

    response = await bulk_delete_categories(
        CategoryBulkDeleteRequest(category_ids=[first_id, second_id]),
        repo=repo,
    )

    assert response.success is True
    assert response.deleted_count == 2
    repo.delete_many.assert_awaited_once_with([first_id, second_id])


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

    async def get(self, model, key, **_kwargs):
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
        entities = [
            description.get("entity") for description in stmt.column_descriptions
        ]
        if CategoryModel not in entities:
            return _ScalarResult([])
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


def test_category_icon_catalog_matches_shipped_library() -> None:
    import json
    from pathlib import Path

    from vestry.ledger.category_icons import VESTRY_CATEGORY_ICON_IDS
    from vestry.ledger.repositories.category import _coerce_category_icon_key

    shipped_ids = set()
    for edition in ("edition59", "edition62", "interface-controls"):
        manifest = json.loads(
            (
                Path(__file__).parents[1]
                / f"frontend/public/icons/vestry/{edition}/manifest.json"
            ).read_text()
        )
        shipped_ids.update(entry["id"] for entry in manifest["files"])
    assert shipped_ids == VESTRY_CATEGORY_ICON_IDS
    for icon_id in VESTRY_CATEGORY_ICON_IDS:
        key = f"vestry:{icon_id}"
        assert _coerce_category_icon_key(key) == key
    assert _coerce_category_icon_key("ShoppingBag") == "vestry:shopping"
    assert _coerce_category_icon_key(None) is None
    for key in ["vestry:missing", "../../food", "vestry:food.svg", "<script>"]:
        with pytest.raises(ValueError, match="available Vestry icon"):
            _coerce_category_icon_key(key)


@pytest.mark.asyncio
async def test_category_icon_create_update_and_reset_persist(monkeypatch) -> None:
    ledger_id = uuid4()
    category = _category(
        ledger_id=ledger_id, name="Food", color="#123456", icon_key="ShoppingBag"
    )
    session = _Session(ledger_id=ledger_id, categories=[category])

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr("vestry.ledger.repositories.category.session_scope", scope)
    repo = LedgerCategoryRepository()
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    key = "vestry:coffee-starbucks-aligned-c02--mist_blue"
    result = await update_category(
        CategoryUpdateRequest(icon_key=key), repo=repo, category_id=str(category.id)
    )
    assert result.icon_key == key
    assert category.icon_key == key
    assert category.color == "#123456"
    result = await repo.get_by_id(str(category.id))
    assert result["icon_key"] == key
    await repo.update(str(category.id), icon_key=None, patch_icon_key=True)
    assert category.icon_key is None
    result = await repo.create(name="Golf", icon_key="vestry:sport_golf")
    assert result["icon_key"] == "vestry:sport_golf"
