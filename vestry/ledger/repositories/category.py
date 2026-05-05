"""
Category repository for self-hosted ledger.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.db import session_scope
from vestry.ledger.models import CategoryModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


def _coerce_category_icon_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    key = str(raw).strip()
    if not key:
        return None
    if len(key) > 64:
        msg = "icon_key must be at most 64 characters"
        raise ValueError(msg)
    if not key.isascii():
        msg = "icon_key must be ASCII (Lucide component export name)"
        raise ValueError(msg)
    if not key.isidentifier() or not key[0].isupper():
        msg = "icon_key must be a PascalCase Lucide export name (e.g. ShoppingBag)"
        raise ValueError(msg)
    return key


class LedgerCategoryRepository(LedgerRepositoryBase):
    """Category CRUD and lookup operations."""

    async def list_categories(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(CategoryModel)
                    .where(CategoryModel.ledger_id == ledger_id)
                )
            ).scalars().all()
            rows = [row for row in rows if not is_internal_category_name(row.name)]
            row_by_id, child_ids = self._category_context(rows)
            items = [self._to_category_dict(row, row_by_id, child_ids) for row in rows]
            items.sort(key=lambda item: (item["type"], item["full_path"]))
            return items

    async def get_by_id(self, category_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if (
                row is None
                or row.ledger_id != ledger_id
                or is_internal_category_name(row.name)
            ):
                return None
            rows = (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            ).scalars().all()
            rows = [item for item in rows if not is_internal_category_name(item.name)]
            row_by_id, child_ids = self._category_context(rows)
            return self._to_category_dict(row, row_by_id, child_ids)

    async def create(
        self,
        name: str,
        category_type: str = "expense",
        parent_id: str | None = None,
        notes: str | None = None,
        icon_key: str | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            parent_uuid = self._coerce_uuid(parent_id)
            if parent_uuid is not None:
                parent = await session.get(CategoryModel, parent_uuid)
                if parent is None or parent.ledger_id != ledger_id:
                    msg = "Parent category not found in ledger"
                    raise ValueError(msg)
                if parent.type != category_type:
                    msg = "Parent category type must match child type"
                    raise ValueError(msg)
            await self._assert_unique_name_within_parent(
                session=session,
                ledger_id=ledger_id,
                category_type=category_type,
                name=name,
                parent_id=parent_uuid,
            )
            row = CategoryModel(
                ledger_id=ledger_id,
                parent_id=parent_uuid,
                name=name,
                type=category_type,
                notes=notes,
                icon_key=_coerce_category_icon_key(icon_key),
                is_budgetable=category_type == "expense",
            )
            session.add(row)
            await session.flush()
            rows = (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            ).scalars().all()
            row_by_id, child_ids = self._category_context(rows)
            return self._to_category_dict(row, row_by_id, child_ids)

    async def update(
        self,
        category_id: str,
        name: str | None = None,
        parent_id: str | None = None,
        notes: str | None = None,
        category_type: str | None = None,
        icon_key: str | None = None,
        *,
        patch_icon_key: bool = False,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            if name is not None:
                row.name = name
            if parent_id is not None:
                parent_uuid = self._coerce_uuid(parent_id)
                if parent_uuid is not None:
                    if parent_uuid == row.id:
                        msg = "Category cannot be its own parent"
                        raise ValueError(msg)
                    parent = await session.get(CategoryModel, parent_uuid)
                    if parent is None or parent.ledger_id != ledger_id:
                        msg = "Parent category not found in ledger"
                        raise ValueError(msg)
                    if category_type is not None and parent.type != category_type:
                        msg = "Parent category type must match child type"
                        raise ValueError(msg)
                    if category_type is None and parent.type != row.type:
                        msg = "Parent category type must match child type"
                        raise ValueError(msg)
                    if await self._would_create_cycle(
                        session=session,
                        category_id=row.id,
                        proposed_parent_id=parent_uuid,
                    ):
                        msg = "Category parent cycle detected"
                        raise ValueError(msg)
                row.parent_id = parent_uuid
            if notes is not None:
                row.notes = notes
            if patch_icon_key:
                row.icon_key = _coerce_category_icon_key(icon_key)
            if category_type is not None:
                row.type = category_type
                row.is_budgetable = category_type == "expense"
            await self._assert_unique_name_within_parent(
                session=session,
                ledger_id=ledger_id,
                category_type=row.type,
                name=row.name,
                parent_id=row.parent_id,
                exclude_category_id=row.id,
            )
            await session.flush()
            rows = (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            ).scalars().all()
            row_by_id, child_ids = self._category_context(rows)
            return self._to_category_dict(row, row_by_id, child_ids)

    async def delete(self, category_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            await session.delete(row)
            return True

    async def get_or_create(
        self,
        name: str,
        category_type: str = "expense",
    ) -> CategoryModel:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.scalar(
                select(CategoryModel).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.name == name,
                    CategoryModel.type == category_type,
                )
            )
            if row is not None:
                return row
            row = CategoryModel(
                ledger_id=ledger_id,
                name=name,
                type=category_type,
                is_budgetable=category_type == "expense",
            )
            session.add(row)
            await session.flush()
            return row

    async def _assert_unique_name_within_parent(
        self,
        *,
        session,
        ledger_id,
        category_type: str,
        name: str,
        parent_id,
        exclude_category_id=None,
    ) -> None:
        rows = (
            await session.execute(
                select(CategoryModel).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.type == category_type,
                    CategoryModel.parent_id == parent_id,
                    CategoryModel.name == name,
                )
            )
        ).scalars().all()
        for existing in rows:
            if exclude_category_id is not None and existing.id == exclude_category_id:
                continue
            msg = "Category name must be unique within the same parent"
            raise ValueError(msg)

    def _to_category_dict(
        self,
        row: CategoryModel,
        row_by_id: dict[Any, CategoryModel],
        child_ids: set[Any],
    ) -> dict[str, Any]:
        full_path = self._category_path_from_map(row, row_by_id)
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "notes": row.notes,
            "icon_key": row.icon_key,
            "type": row.type,
            "parent_id": self._uuid_str(row.parent_id),
            "full_path": full_path,
            "depth": max(0, full_path.count(" / ")),
            "is_leaf": row.id not in child_ids,
            "is_budgetable": bool(row.is_budgetable),
        }

    def _category_context(
        self,
        rows: list[CategoryModel],
    ) -> tuple[dict[Any, CategoryModel], set[Any]]:
        row_by_id = {row.id: row for row in rows}
        child_ids = {row.parent_id for row in rows if row.parent_id is not None}
        return row_by_id, child_ids

    def _category_path_from_map(
        self,
        row: CategoryModel,
        row_by_id: dict[Any, CategoryModel],
    ) -> str:
        names = [row.name]
        cursor = row.parent_id
        visited = {row.id}

        while cursor is not None and cursor not in visited:
            parent = row_by_id.get(cursor)
            if parent is None:
                break
            names.append(parent.name)
            visited.add(parent.id)
            cursor = parent.parent_id

        return " / ".join(reversed(names))

    async def _would_create_cycle(
        self,
        *,
        session,
        category_id,
        proposed_parent_id,
    ) -> bool:
        cursor = proposed_parent_id
        while cursor is not None:
            if cursor == category_id:
                return True
            parent = await session.get(CategoryModel, cursor)
            if parent is None:
                return False
            cursor = parent.parent_id
        return False
