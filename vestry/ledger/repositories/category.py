"""
Category repository for self-hosted ledger.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from vestry.ledger.db import session_scope
from vestry.ledger.models import CategoryModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerCategoryRepository(LedgerRepositoryBase):
    """Category CRUD and lookup operations."""

    async def list_categories(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(CategoryModel)
                    .where(CategoryModel.ledger_id == ledger_id)
                    .order_by(CategoryModel.name.asc())
                )
            ).scalars().all()
            return [self._to_category_dict(row) for row in rows]

    async def get_by_id(self, category_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            return self._to_category_dict(row)

    async def create(
        self,
        name: str,
        category_type: str = "expense",
        parent_id: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            parent_uuid = self._coerce_uuid(parent_id)
            if parent_uuid is not None:
                parent = await session.get(CategoryModel, parent_uuid)
                if parent is None or parent.ledger_id != ledger_id:
                    msg = "Parent category not found in ledger"
                    raise ValueError(msg)
            row = CategoryModel(
                ledger_id=ledger_id,
                parent_id=parent_uuid,
                name=name,
                type=category_type,
                notes=notes,
            )
            session.add(row)
            await session.flush()
            return self._to_category_dict(row)

    async def update(
        self,
        category_id: str,
        name: str | None = None,
        parent_id: str | None = None,
        notes: str | None = None,
        category_type: str | None = None,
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
            if category_type is not None:
                row.type = category_type
            await session.flush()
            return self._to_category_dict(row)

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
            )
            session.add(row)
            await session.flush()
            return row

    def _to_category_dict(self, row: CategoryModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "notes": row.notes,
            "type": row.type,
            "parent_id": self._uuid_str(row.parent_id),
        }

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
