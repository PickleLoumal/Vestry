"""
Category repository for self-hosted ledger.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete as sql_delete
from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.category_visibility import is_internal_category_name
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
from vestry.ledger.models import (
    BudgetModel,
    CategoryDeletionReceiptModel,
    CategoryModel,
    CurrentTransactionModel,
    InstallmentModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    SubscriptionModel,
    SubscriptionPauseModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.budget import LedgerBudgetRepository


class CategoryHasChildrenError(ValueError):
    """Raised when deleting a category that still has children."""


class CategoryReorderError(ValueError):
    """Raised when a reorder/reparent batch is invalid."""


def _normalize_category_name(raw: str) -> str:
    name = str(raw).strip()
    if not name:
        raise ValueError("Category name cannot be blank")
    if len(name) > 255:
        raise ValueError("Category name must be at most 255 characters")
    return name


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
    body = value[1:]
    if len(body) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in body):
        msg = "color must be a #RRGGBB hex value"
        raise ValueError(msg)
    return f"#{body.upper()}"


class LedgerCategoryRepository(LedgerRepositoryBase):
    """Category CRUD and lookup operations."""

    async def list_categories(
        self, *, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            rows = [
                row
                for row in rows
                if not is_internal_category_name(row.name)
                and (include_archived or row.archived_at is None)
            ]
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
                or row.archived_at is not None
            ):
                return None
            rows = (
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id
                        )
                    )
                )
                .scalars()
                .all()
            )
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
        normalized_name = _normalize_category_name(name)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            parent_uuid = self._coerce_uuid(parent_id)
            if parent_uuid is not None:
                parent = await session.get(CategoryModel, parent_uuid)
                if (
                    parent is None
                    or parent.ledger_id != ledger_id
                    or parent.archived_at is not None
                ):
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
                name=normalized_name,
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
                name=normalized_name,
                type=category_type,
                notes=notes,
                icon_key=_coerce_category_icon_key(icon_key),
                color=_coerce_category_color(color),
                sort_order=resolved_sort,
                is_budgetable=category_type == "expense",
            )
            session.add(row)
            try:
                await session.flush()
            except IntegrityError as exc:
                raise ValueError(
                    "Category name must be unique within the same parent"
                ) from exc
            rows = (
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id
                        )
                    )
                )
                .scalars()
                .all()
            )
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
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id or row.archived_at is not None:
                return None
            old_parent_id = row.parent_id
            old_type = row.type
            if name is not None:
                row.name = _normalize_category_name(name)
            if patch_parent_id:
                parent_uuid = self._coerce_uuid(parent_id)
                if parent_uuid is not None:
                    if parent_uuid == row.id:
                        msg = "Category cannot be its own parent"
                        raise ValueError(msg)
                    parent = await session.get(CategoryModel, parent_uuid)
                    if (
                        parent is None
                        or parent.ledger_id != ledger_id
                        or parent.archived_at is not None
                    ):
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
                        .where(
                            CategoryModel.parent_id == row.id,
                            CategoryModel.archived_at.is_(None),
                        )
                    )
                    if has_children:
                        msg = (
                            "Move or delete child categories before nesting this group"
                        )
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
            if category_type is not None and category_type != row.type:
                if row.parent_id is not None:
                    parent = await session.get(CategoryModel, row.parent_id)
                    if (
                        parent is None
                        or parent.ledger_id != ledger_id
                        or parent.type != category_type
                    ):
                        raise ValueError(
                            "Category type must match its parent category type"
                        )
                incompatible_children = await session.scalar(
                    select(func.count())
                    .select_from(CategoryModel)
                    .where(
                        CategoryModel.ledger_id == ledger_id,
                        CategoryModel.parent_id == row.id,
                        CategoryModel.type != category_type,
                    )
                )
                if incompatible_children:
                    raise ValueError(
                        "Change or move child categories before changing this "
                        "category type"
                    )
                await self._assert_no_financial_dependencies(
                    session=session,
                    ledger_id=ledger_id,
                    category_id=row.id,
                    action="change the type of",
                    include_budgets=False,
                )
                row.type = category_type
                row.is_budgetable = category_type == "expense"
            if old_parent_id != row.parent_id or old_type != row.type:
                await LedgerBudgetRepository.clear_category_allocations(
                    session=session,
                    ledger_id=ledger_id,
                    category_ids={row.id, old_parent_id, row.parent_id} - {None},
                    month=ledger_business_date().strftime("%Y-%m"),
                )
            await self._assert_unique_name_within_parent(
                session=session,
                ledger_id=ledger_id,
                category_type=row.type,
                name=row.name,
                parent_id=row.parent_id,
                exclude_category_id=row.id,
            )
            try:
                await session.flush()
            except IntegrityError as exc:
                raise ValueError(
                    "Category name must be unique within the same parent"
                ) from exc
            rows = (
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            stats = await self._transaction_stats(session, [row.id])
            row_by_id, child_ids = self._category_context(rows)
            return self._to_category_dict(row, row_by_id, child_ids, stats.get(row.id))

    @staticmethod
    def _undo_snapshot(row) -> dict:
        return json.loads(
            json.dumps(
                {
                    column.name: getattr(row, column.name)
                    for column in row.__table__.columns
                },
                default=str,
            )
        )

    @staticmethod
    def _undo_row_values(model, snapshot: dict) -> dict:
        values = dict(snapshot)
        for column in model.__table__.columns:
            value = values[column.name]
            if value is None:
                continue
            kind = column.type.python_type
            if kind is datetime:
                values[column.name] = datetime.fromisoformat(value)
            elif kind in (UUID, Decimal):
                values[column.name] = kind(value)
        return values

    async def _undo_budget_snapshot(self, session, ledger_id) -> dict[str, dict]:
        rows = (
            (
                await session.execute(
                    select(BudgetModel).where(BudgetModel.ledger_id == ledger_id)
                )
            )
            .scalars()
            .all()
        )
        return {str(row.id): self._undo_snapshot(row) for row in rows}

    @staticmethod
    def _undo_budget_fingerprint(snapshot: dict) -> str:
        return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()

    async def delete_with_undo(self, category_id: str) -> str | None:
        """Use the normal removal contract and retain its exact inverse."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id or row.archived_at is not None:
                return None
            await LedgerBudgetRepository._lock_budget_plan_write(
                session=session, ledger_id=ledger_id
            )
            before = self._undo_snapshot(row)
            budgets_before = await self._undo_budget_snapshot(session, ledger_id)
            with ledger_unit_of_work_scope(session):
                await self.delete(category_id)
            after = await session.get(CategoryModel, row.id)
            budgets_after = await self._undo_budget_snapshot(session, ledger_id)
            receipt = CategoryDeletionReceiptModel(
                id=uuid4(),
                ledger_id=ledger_id,
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
                payload={
                    "category_before": before,
                    "category_after": self._undo_snapshot(after) if after else None,
                    "budget_removed": [
                        v for k, v in budgets_before.items() if k not in budgets_after
                    ],
                    "budget_added": [
                        k for k in budgets_after if k not in budgets_before
                    ],
                    "budget_after": self._undo_budget_fingerprint(budgets_after),
                },
            )
            await session.execute(
                sql_delete(CategoryDeletionReceiptModel).where(
                    CategoryDeletionReceiptModel.ledger_id == ledger_id,
                    CategoryDeletionReceiptModel.expires_at < datetime.now(UTC),
                )
            )
            session.add(receipt)
            await session.flush()
            return str(receipt.id)

    async def undo_delete(self, receipt_id: str) -> None:
        """Restore category identity and budget effects, refusing intervening edits."""
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            receipt = await session.get(
                CategoryDeletionReceiptModel,
                self._coerce_uuid(receipt_id),
                with_for_update=True,
            )
            if receipt is None or receipt.ledger_id != ledger_id:
                raise ValueError("Category removal not found")
            if receipt.restored_at is not None:
                return
            if receipt.expires_at < datetime.now(UTC):
                raise ValueError("The undo window has expired")
            payload = receipt.payload
            before = payload["category_before"]
            row = await session.get(CategoryModel, UUID(before["id"]))
            if (self._undo_snapshot(row) if row else None) != payload["category_after"]:
                raise ValueError(
                    "The category changed after removal; undo is unavailable"
                )
            if before["parent_id"]:
                parent = await session.get(CategoryModel, UUID(before["parent_id"]))
                if (
                    parent is None
                    or parent.ledger_id != ledger_id
                    or parent.archived_at is not None
                    or parent.parent_id is not None
                    or parent.type != before["type"]
                ):
                    raise ValueError(
                        "The original category group is no longer available"
                    )
            siblings = (
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id,
                            CategoryModel.archived_at.is_(None),
                            CategoryModel.type == before["type"],
                            CategoryModel.parent_id
                            == self._coerce_uuid(before["parent_id"]),
                        )
                    )
                )
                .scalars()
                .all()
            )
            if any(
                item.name.strip().casefold() == before["name"].strip().casefold()
                for item in siblings
            ):
                raise ValueError(
                    "A category with this name already exists in the group"
                )
            await LedgerBudgetRepository._lock_budget_plan_write(
                session=session, ledger_id=ledger_id
            )
            if payload["budget_removed"] or payload["budget_added"]:
                current = await self._undo_budget_snapshot(session, ledger_id)
                if self._undo_budget_fingerprint(current) != payload["budget_after"]:
                    raise ValueError(
                        "Budgets changed after removal; "
                        "undo would overwrite newer edits"
                    )
            if row is None:
                session.add(
                    CategoryModel(**self._undo_row_values(CategoryModel, before))
                )
            else:
                row.archived_at = None
            await session.flush()
            for budget_id in payload["budget_added"]:
                budget = await session.get(BudgetModel, UUID(budget_id))
                await session.delete(budget)
            await session.flush()
            for budget in payload["budget_removed"]:
                session.add(BudgetModel(**self._undo_row_values(BudgetModel, budget)))
            receipt.restored_at = datetime.now(UTC)
            await session.flush()

    async def delete(self, category_id: str) -> bool:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            row = await session.get(CategoryModel, self._coerce_uuid(category_id))
            if row is None or row.ledger_id != ledger_id or row.archived_at is not None:
                return False
            child_count = await session.scalar(
                select(func.count())
                .select_from(CategoryModel)
                .where(
                    CategoryModel.parent_id == row.id,
                    CategoryModel.archived_at.is_(None),
                )
            )
            if child_count:
                raise CategoryHasChildrenError(
                    "Move or delete child categories before deleting this group"
                )
            await self._delete_or_archive(session=session, ledger_id=ledger_id, row=row)
            return True

    async def delete_many(self, category_ids: list[str]) -> int:
        category_uuids = list(
            dict.fromkeys(
                category_uuid
                for category_id in category_ids
                if (category_uuid := self._coerce_uuid(category_id)) is not None
            )
        )
        if not category_uuids:
            raise ValueError("At least one category is required")

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            rows: list[CategoryModel] = []
            for category_uuid in category_uuids:
                row = await session.get(CategoryModel, category_uuid)
                if (
                    row is None
                    or row.ledger_id != ledger_id
                    or row.archived_at is not None
                ):
                    raise ValueError("Category not found in ledger")
                rows.append(row)

            external_child_count = await session.scalar(
                select(func.count())
                .select_from(CategoryModel)
                .where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.parent_id.in_(category_uuids),
                    CategoryModel.id.notin_(category_uuids),
                    CategoryModel.archived_at.is_(None),
                )
            )
            if external_child_count:
                raise CategoryHasChildrenError(
                    "Move or delete child categories before deleting this selection"
                )

            # Require children to be handled explicitly before their parent.
            if any(row.parent_id in category_uuids for row in rows):
                raise CategoryHasChildrenError(
                    "Delete or move child categories before deleting their parent"
                )
            for row in rows:
                await self._delete_or_archive(
                    session=session, ledger_id=ledger_id, row=row
                )
            return len(rows)

    async def active_dependencies(
        self, *, session, ledger_id, category_id
    ) -> list[dict[str, str]]:
        as_of = ledger_business_date()
        subscriptions = (
            (
                await session.execute(
                    select(SubscriptionModel).where(
                        SubscriptionModel.ledger_id == ledger_id,
                        SubscriptionModel.category_id == category_id,
                        ~exists(
                            select(SubscriptionPauseModel.id).where(
                                SubscriptionPauseModel.subscription_id
                                == SubscriptionModel.id,
                                SubscriptionPauseModel.paused_from <= as_of,
                                (
                                    SubscriptionPauseModel.resumed_on.is_(None)
                                    | (SubscriptionPauseModel.resumed_on > as_of)
                                ),
                            )
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        installments = (
            (
                await session.execute(
                    select(InstallmentModel).where(
                        InstallmentModel.ledger_id == ledger_id,
                        InstallmentModel.category_id == category_id,
                        InstallmentModel.status.in_(("active", "needs_repair")),
                    )
                )
            )
            .scalars()
            .all()
        )
        return [
            {"type": "subscription", "id": str(row.id), "name": row.name}
            for row in subscriptions
        ] + [
            {"type": "installment", "id": str(row.id), "name": row.name}
            for row in installments
        ]

    async def _delete_or_archive(self, *, session, ledger_id, row) -> None:
        blockers = await self.active_dependencies(
            session=session, ledger_id=ledger_id, category_id=row.id
        )
        if blockers:
            names = ", ".join(
                f"{item['type']}: {item['name']} ({item['id']})" for item in blockers
            )
            raise ValueError(
                "Reassign active subscriptions or installments before deleting: "
                f"{names}"
            )
        await LedgerBudgetRepository.clear_category_allocations(
            session=session,
            ledger_id=ledger_id,
            category_ids={row.id, row.parent_id} - {None},
            month=ledger_business_date().strftime("%Y-%m"),
        )
        try:
            await self._assert_no_financial_dependencies(
                session=session,
                ledger_id=ledger_id,
                category_id=row.id,
                action="delete",
            )
        except ValueError:
            row.archived_at = datetime.now(UTC)
        else:
            await session.delete(row)
        await session.flush()

    async def _assert_no_financial_dependencies(
        self,
        *,
        session,
        ledger_id,
        category_id,
        action: str,
        include_budgets: bool = True,
    ) -> None:
        dependency_checks = (
            (
                "retained child categories",
                select(CategoryModel.id).where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.parent_id == category_id,
                ),
            ),
            (
                "journal entries",
                select(JournalEntryModel.id).where(
                    JournalEntryModel.ledger_id == ledger_id,
                    JournalEntryModel.primary_category_id == category_id,
                ),
            ),
            (
                "postings",
                select(PostingModel.id).where(
                    (PostingModel.category_id == category_id)
                    | (
                        PostingModel.category_snapshot["root_id"].astext
                        == str(category_id)
                    ),
                ),
            ),
            (
                "budgets",
                select(BudgetModel.id).where(
                    BudgetModel.ledger_id == ledger_id,
                    (BudgetModel.category_id == category_id)
                    | (BudgetModel.scope_ref_id == category_id)
                    | (
                        BudgetModel.category_snapshot["root_id"].astext
                        == str(category_id)
                    ),
                ),
            ),
            (
                "subscriptions",
                select(SubscriptionModel.id).where(
                    SubscriptionModel.ledger_id == ledger_id,
                    SubscriptionModel.category_id == category_id,
                ),
            ),
            (
                "installments",
                select(InstallmentModel.id).where(
                    InstallmentModel.ledger_id == ledger_id,
                    InstallmentModel.category_id == category_id,
                ),
            ),
        )
        for dependency_name, stmt in dependency_checks:
            if dependency_name == "budgets" and not include_budgets:
                continue
            if await session.scalar(stmt.limit(1)):
                raise ValueError(
                    f"Cannot {action} a category with financial history or active "
                    f"dependencies ({dependency_name})"
                )

    async def reorder(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            rows = (
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            row_by_id = {row.id: row for row in rows if row.archived_at is None}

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
                    if any(
                        child.parent_id == row.id and child.archived_at is None
                        for child in rows
                    ):
                        raise CategoryReorderError(
                            "Move or delete child categories before nesting this group"
                        )
                if parent_uuid != row.parent_id:
                    await LedgerBudgetRepository.clear_category_allocations(
                        session=session,
                        ledger_id=ledger_id,
                        category_ids={row.id, row.parent_id, parent_uuid} - {None},
                        month=ledger_business_date().strftime("%Y-%m"),
                    )
                row.parent_id = parent_uuid
                row.sort_order = int(item["sort_order"])

            names_by_parent: dict[tuple[str, Any, str], Any] = {}
            for row in rows:
                if row.archived_at is not None:
                    continue
                identity = (row.type, row.parent_id, row.name.strip().casefold())
                existing_id = names_by_parent.get(identity)
                if existing_id is not None and existing_id != row.id:
                    raise CategoryReorderError(
                        "Category name must be unique within the same parent"
                    )
                names_by_parent[identity] = row.id

            try:
                await session.flush()
            except IntegrityError as exc:
                raise CategoryReorderError(
                    "Category reorder conflicts with an existing sibling"
                ) from exc
            visible = [
                row
                for row in rows
                if not is_internal_category_name(row.name) and row.archived_at is None
            ]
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
        normalized_name = _normalize_category_name(name)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = (
                (
                    await session.execute(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id,
                            CategoryModel.type == category_type,
                            CategoryModel.parent_id.is_(None),
                            CategoryModel.archived_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for existing in rows:
                if existing.name.strip().casefold() == normalized_name.casefold():
                    return existing
            row = CategoryModel(
                ledger_id=ledger_id,
                name=normalized_name,
                type=category_type,
                is_budgetable=category_type == "expense",
                sort_order=0,
            )
            session.add(row)
            try:
                await session.flush()
            except IntegrityError as exc:
                raise ValueError(
                    "Category name must be unique within the same parent"
                ) from exc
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
                    CurrentTransactionModel.category_id,
                    func.count(CurrentTransactionModel.id),
                    func.max(CurrentTransactionModel.date),
                )
                .where(CurrentTransactionModel.category_id.in_(category_ids))
                .group_by(CurrentTransactionModel.category_id)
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
        normalized_name = _normalize_category_name(name)
        rows = (
            (
                await session.execute(
                    select(CategoryModel).where(
                        CategoryModel.ledger_id == ledger_id,
                        CategoryModel.archived_at.is_(None),
                        CategoryModel.type == category_type,
                        CategoryModel.parent_id == parent_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        for existing in rows:
            if exclude_category_id is not None and existing.id == exclude_category_id:
                continue
            if existing.name.strip().casefold() != normalized_name.casefold():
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
            last_applied = datetime(
                last_applied.year,
                last_applied.month,
                last_applied.day,
                tzinfo=UTC,
            )
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "archived_at": row.archived_at,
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
        child_ids = {
            row.parent_id
            for row in rows
            if row.parent_id is not None and row.archived_at is None
        }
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
