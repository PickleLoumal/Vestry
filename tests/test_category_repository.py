"""Category repository tree / stats / reorder behavior."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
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

card_case = _card_case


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
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_category_repository_normalizes_name_before_persisting():
    repo = LedgerCategoryRepository()
    row = await repo.create(name="  Food normalized  ")
    assert row["name"] == "Food normalized"
    assert (await repo.get_by_id(row["id"]))["name"] == row["name"]


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_category_repository_rejects_malformed_hex_color() -> None:
    repo = LedgerCategoryRepository()

    with pytest.raises(ValueError, match="#RRGGBB"):
        await repo.create(name="Food", color="#12#456")

    assert not any(row["name"] == "Food" for row in await repo.list_categories())


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_create_rejects_casefold_duplicate_within_same_parent() -> None:
    repo = LedgerCategoryRepository()
    existing = await repo.create(name="Straße")
    with pytest.raises(ValueError, match="unique within the same parent"):
        await repo.create(name="STRASSE")
    assert (await repo.get_by_id(existing["id"]))["name"] == "Straße"


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_update_rejects_type_change_that_would_split_the_tree():
    repo = LedgerCategoryRepository()
    parent = await repo.create(name="Tree parent")
    await repo.create(name="Child", parent_id=parent["id"])
    with pytest.raises(ValueError, match="type"):
        await repo.update(parent["id"], category_type="income")
    assert (await repo.get_by_id(parent["id"]))["type"] == "expense"


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
async def test_delete_preserves_category_with_financial_history(card_case):
    from tests.vql.test_transaction_batch_postgres import payload, write

    repo = LedgerCategoryRepository()
    row = await repo.create(name="History category")
    await write(card_case, [payload(card_case, 1, category_id=row["id"])])
    assert await repo.delete(row["id"])
    archived = next(
        r
        for r in await repo.list_categories(include_archived=True)
        if r["id"] == row["id"]
    )
    assert archived["archived_at"] is not None and archived["transaction_count"] == 1


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_bulk_delete_removes_selection_in_one_repository_operation():
    repo = LedgerCategoryRepository()
    rows = await repo.create_many([{"name": "First set"}, {"name": "Second set"}])
    assert await repo.delete_many([r["id"] for r in rows]) == 2
    assert not {r["id"] for r in rows} & {r["id"] for r in await repo.list_categories()}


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

    async def scalars(self, stmt):
        return (await self.execute(stmt)).scalars().all()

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

    def add_all(self, rows):
        for row in rows:
            self.add(row)

    async def delete(self, row):
        self.deleted.append(row)
        self.categories.pop(row.id, None)

    async def flush(self):
        return None


@pytest.mark.asyncio
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_delete_blocks_when_category_has_children():
    repo = LedgerCategoryRepository()
    parent = await repo.create(name="Delete parent")
    await repo.create(name="Kept child", parent_id=parent["id"])
    with pytest.raises(CategoryHasChildrenError):
        await repo.delete(parent["id"])
    assert await repo.get_by_id(parent["id"])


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
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_create_rejects_nesting_under_label() -> None:
    repo = LedgerCategoryRepository()
    root = await repo.create(name="Root")
    mid = await repo.create(name="Mid", parent_id=root["id"])
    with pytest.raises(ValueError, match="one parent level"):
        await repo.create(name="TooDeep", parent_id=mid["id"])


def test_category_icon_catalog_matches_shipped_library() -> None:
    import json
    from pathlib import Path

    from vestry.ledger.category_icons import VESTRY_CATEGORY_ICON_IDS
    from vestry.ledger.repositories.category import _coerce_category_icon_key

    shipped_ids = set()
    for edition in ("edition59", "edition62", "interface-controls", "plugins"):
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
@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Isolated PostgreSQL required"
)
@pytest.mark.usefixtures("card_case")
async def test_category_icon_create_update_and_reset_persist():
    repo = LedgerCategoryRepository()
    row = await repo.create(
        name="Icon category", color="#123456", icon_key="ShoppingBag"
    )
    key = "vestry:coffee-starbucks-aligned-c02--mist_blue"
    result = await update_category(
        CategoryUpdateRequest(icon_key=key), repo=repo, category_id=row["id"]
    )
    assert result.icon_key == key
    assert (await repo.get_by_id(row["id"]))["color"] == "#123456"
    await repo.update(row["id"], icon_key=None, patch_icon_key=True)
    assert (await repo.get_by_id(row["id"]))["icon_key"] is None
    result = await repo.create(name="Golf", icon_key="vestry:sport_golf")
    assert result["icon_key"] == "vestry:sport_golf"
