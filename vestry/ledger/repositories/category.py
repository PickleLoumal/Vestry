"""
Category repository for self-hosted ledger.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.db import session_scope
from vestry.ledger.models import CategoryModel, TransactionModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class CategoryHasChildrenError(ValueError):
    """Raised when deleting a category that still has children."""


class CategoryReorderError(ValueError):
    """Raised when a reorder/reparent batch is invalid."""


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


def _coerce_category_color(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        return None
    if not value.startswith("#"):
        value = f"#{value}"
    if len(value) != 7 or any(ch not in "0123456789abcdefABCDEF#" for ch in value):
        msg = "color must be a #RRGGBB hex value"
        raise ValueError(msg)
    return value.upper()


class LedgerCategoryRepository(LedgerRepositoryBase):
    """Category CRUD and lookup operations."""

    async def list_categories(self) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            ).scalars().all()
            rows = [row for row in rows if not is_internal_category_name(row.name)]
            stats = await self._transaction_stats(session, [row.id for row in rows])
            row_by_id, child_ids = self._category_context(rows)
            items = [
                self._to_category_dict(row, row_by_id, child_ids, stats.get(row.id))
                for row in rows
            ]
            items.sort(
                key=lambda item: (
                    item["type"],
                    item["parent_id"] is not None,
                    item["sort_order"],
                    item["name"],
                )
            )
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
            stats = await self._transaction_stats(session, [row.id])
            row_by_id, child_ids = self._category_context(rows)
            return self._to_category_dict(row, row_by_id, child_ids, stats.get(row.id))

    async def create(
        self,
        name: str,
        category_type: str = "expense",
        parent_id: str | None = None,
        notes: str | None = None,
        icon_key: str | None = None,
        color: str | None = None,
        sort_order: int | None = None,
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
                if parent.parent_id is not None:
                    msg = "Categories support at most one parent level"
                    raise ValueError(msg)
            await self._assert_unique_name_within_parent(
                session=session,
                ledger_id=ledger_id,
                category_type=category_type,
                name=name,
                parent_id=parent_uuid,
            )
            resolved_sort = sort_order
            if resolved_sort is None:
                resolved_sort = await self._next_sort_order(
                    session=session,
                    ledger_id=ledger_id,
                    category_type=category_type,
                    parent_id=parent_uuid,
                )
            row = CategoryModel(
                ledger_id=ledger_id,
                parent_id=parent_uuid,
                name=name,
                type=category_type,
                notes=notes,
                icon_key=_coerce_category_icon_key(icon_key),
                color=_coerce_category_color(color),
                sort_order=resolved_sort,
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
        color: str | None = None,
        sort_order: int | None = None,
        *,
        patch_icon_key: bool = False,
        patch_parent_id: bool = False,
        patch_color: bool = False,
        patch_notes: bool = False,
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            if name is not None:
                row.name = name
            if patch_parent_id:
                parent_uuid = self._coerce_uuid(parent_id)
                if parent_uuid is not None:
                    if parent_uuid == row.id:
                        msg = "Category cannot be its own parent"
                        raise ValueError(msg)
                    parent = await session.get(CategoryModel, parent_uuid)
                    if parent is None or parent.ledger_id != ledger_id:
                        msg = "Parent category not found in ledger"
                        raise ValueError(msg)
                    effective_type = (
                        category_type if category_type is not None else row.type
                    )
                    if parent.type != effective_type:
                        msg = "Parent category type must match child type"
                        raise ValueError(msg)
                    if parent.parent_id is not None:
                        msg = "Categories support at most one parent level"
                        raise ValueError(msg)
                    # A root that already has children cannot become a label.
                    has_children = await session.scalar(
                        select(func.count())
                        .select_from(CategoryModel)
                        .where(CategoryModel.parent_id == row.id)
                    )
                    if has_children:
                        msg = (
                            "Move or delete child categories before nesting this group"
                        )
                        raise ValueError(msg)
                    if await self._would_create_cycle(
                        session=session,
                        category_id=row.id,
                        proposed_parent_id=parent_uuid,
                    ):
                        msg = "Category parent cycle detected"
                        raise ValueError(msg)
                row.parent_id = parent_uuid
            if patch_notes:
                row.notes = notes
            if patch_icon_key:
                row.icon_key = _coerce_category_icon_key(icon_key)
            if patch_color:
                row.color = _coerce_category_color(color)
            if sort_order is not None:
                row.sort_order = sort_order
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
            stats = await self._transaction_stats(session, [row.id])
            row_by_id, child_ids = self._category_context(rows)
            return self._to_category_dict(row, row_by_id, child_ids, stats.get(row.id))

    async def delete(self, category_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id:
                return False
            child_count = await session.scalar(
                select(func.count())
                .select_from(CategoryModel)
                .where(CategoryModel.parent_id == row.id)
            )
            if child_count:
                raise CategoryHasChildrenError(
                    "Move or delete child categories before deleting this group"
                )
            try:
                await session.delete(row)
                await session.flush()
            except IntegrityError as exc:
                msg = "Category is still referenced and cannot be deleted"
                raise ValueError(msg) from exc
            return True

    async def reorder(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                await session.execute(
                    select(CategoryModel).where(CategoryModel.ledger_id == ledger_id)
                )
            ).scalars().all()
            row_by_id = {row.id: row for row in rows}

            for item in items:
                category_uuid = self._coerce_uuid(item["id"])
                if category_uuid is None or category_uuid not in row_by_id:
                    raise CategoryReorderError(f"Category not found: {item['id']}")
                row = row_by_id[category_uuid]
                parent_raw = item.get("parent_id")
                parent_uuid = (
                    self._coerce_uuid(parent_raw)
                    if "parent_id" in item
                    else row.parent_id
                )

                if parent_uuid is not None:
                    if parent_uuid == row.id:
                        raise CategoryReorderError("Category cannot be its own parent")
                    parent = row_by_id.get(parent_uuid)
                    if parent is None:
                        raise CategoryReorderError(
                            "Parent category not found in ledger"
                        )
                    if parent.type != row.type:
                        raise CategoryReorderError(
                            "Cannot move category across income/expense types"
                        )
                    if parent.parent_id is not None:
                        raise CategoryReorderError(
                            "Categories support at most one parent level"
                        )
                    # Don't nest a group that still has children.
                    if any(child.parent_id == row.id for child in rows):
                        raise CategoryReorderError(
                            "Move or delete child categories before nesting this group"
                        )
                row.parent_id = parent_uuid
                row.sort_order = int(item["sort_order"])

            await session.flush()
            visible = [row for row in rows if not is_internal_category_name(row.name)]
            stats = await self._transaction_stats(session, [row.id for row in visible])
            ctx_by_id, child_ids = self._category_context(visible)
            result = [
                self._to_category_dict(row, ctx_by_id, child_ids, stats.get(row.id))
                for row in visible
            ]
            result.sort(
                key=lambda item: (
                    item["type"],
                    item["parent_id"] is not None,
                    item["sort_order"],
                    item["name"],
                )
            )
            return result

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
                sort_order=0,
            )
            session.add(row)
            await session.flush()
            return row

    async def _next_sort_order(
        self,
        *,
        session,
        ledger_id,
        category_type: str,
        parent_id,
    ) -> int:
        current_max = await session.scalar(
            select(func.max(CategoryModel.sort_order)).where(
                CategoryModel.ledger_id == ledger_id,
                CategoryModel.type == category_type,
                CategoryModel.parent_id == parent_id,
            )
        )
        return int(current_max) + 1 if current_max is not None else 0

    async def _transaction_stats(
        self,
        session,
        category_ids: list[Any],
    ) -> dict[Any, dict[str, Any]]:
        if not category_ids:
            return {}
        rows = (
            await session.execute(
                select(
                    TransactionModel.category_id,
                    func.count(TransactionModel.id),
                    func.max(TransactionModel.date),
                )
                .where(TransactionModel.category_id.in_(category_ids))
                .group_by(TransactionModel.category_id)
            )
        ).all()
        return {
            category_id: {
                "transaction_count": int(count or 0),
                "last_applied_at": last_date,
            }
            for category_id, count, last_date in rows
            if category_id is not None
        }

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
        stats: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        full_path = self._category_path_from_map(row, row_by_id)
        stats = stats or {}
        last_applied = stats.get("last_applied_at")
        # Transaction.date is a date; expose as datetime midnight for API consistency.
        if last_applied is not None and not hasattr(last_applied, "hour"):
            from datetime import datetime, timezone

            last_applied = datetime(
                last_applied.year,
                last_applied.month,
                last_applied.day,
                tzinfo=timezone.utc,
            )
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "notes": row.notes,
            "icon_key": row.icon_key,
            "color": row.color,
            "sort_order": int(getattr(row, "sort_order", 0) or 0),
            "type": row.type,
            "parent_id": self._uuid_str(row.parent_id),
            "full_path": full_path,
            "depth": max(0, full_path.count(" / ")),
            "is_leaf": row.id not in child_ids,
            "is_budgetable": bool(row.is_budgetable),
            "created_at": row.created_at,
            "transaction_count": int(stats.get("transaction_count") or 0),
            "last_applied_at": last_applied,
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
