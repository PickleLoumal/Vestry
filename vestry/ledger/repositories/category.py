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

from sqlalchemy import DateTime, Integer, String, cast, exists, func, or_, select
from sqlalchemy import delete as sql_delete
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.exc import IntegrityError

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.category_icons import (
    LEGACY_CATEGORY_ICON_KEYS,
    VESTRY_CATEGORY_ICON_IDS,
)
from vestry.ledger.category_visibility import (
    INTERNAL_CATEGORY_NAMES,
    is_internal_category_name,
)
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
from vestry.ledger.set_operations import insert_records, update_records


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
    icon_id = key.removeprefix("vestry:")
    icon_id = LEGACY_CATEGORY_ICON_KEYS.get(icon_id, icon_id)
    if icon_id not in VESTRY_CATEGORY_ICON_IDS:
        raise ValueError(
            "icon_key must identify an available Vestry icon (e.g. vestry:shopping)"
        )
    return f"vestry:{icon_id}"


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

    async def get_identities(
        self, category_ids: list[str]
    ) -> dict[str, dict[str, str]]:
        """Resolve leaf names and ancestor paths without transaction statistics."""
        if not category_ids:
            return {}
        requested = set(category_ids)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            rows = list(
                (
                    await session.scalars(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id
                        )
                    )
                ).all()
            )
            by_id = {row.id: row for row in rows}
            return {
                str(row.id): {
                    "name": row.name,
                    "full_path": self._category_path_from_map(row, by_id),
                }
                for row in rows
                if str(row.id) in requested
            }

    async def list_categories(
        self, *, include_archived: bool = False, selection=None
    ) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            statement = self.category_relation(
                ledger_id, include_archived=include_archived
            )
            if selection is not None:
                statement = selection.project(statement)
            return [dict(row) for row in (await session.execute(statement)).mappings()]

    @staticmethod
    def category_relation(ledger_id, *, include_archived=False):
        """Category hierarchy and transaction statistics as one composable SELECT."""
        visible = select(CategoryModel).where(
            CategoryModel.ledger_id == ledger_id,
            func.lower(func.btrim(CategoryModel.name)).not_in(INTERNAL_CATEGORY_NAMES),
        )
        if not include_archived:
            visible = visible.where(CategoryModel.archived_at.is_(None))
        visible = visible.cte("visible_categories")
        ancestry = select(
            visible.c.id.label("leaf_id"),
            visible.c.parent_id,
            cast(visible.c.name, String).label("full_path"),
            array([visible.c.id]).label("ancestors"),
        ).cte("category_ancestry", recursive=True)
        ancestry = ancestry.union_all(
            select(
                ancestry.c.leaf_id,
                visible.c.parent_id,
                visible.c.name + " / " + ancestry.c.full_path,
                ancestry.c.ancestors + array([visible.c.id]),
            )
            .join(visible, visible.c.id == ancestry.c.parent_id)
            .where(~(visible.c.id == ancestry.c.ancestors.any_()))
        )
        paths = (
            select(ancestry.c.leaf_id, ancestry.c.full_path)
            .distinct(ancestry.c.leaf_id)
            .order_by(ancestry.c.leaf_id, func.cardinality(ancestry.c.ancestors).desc())
            .subquery()
        )
        statistics = (
            select(
                CurrentTransactionModel.category_id,
                func.count().label("transaction_count"),
                func.timezone(
                    "UTC",
                    cast(func.max(CurrentTransactionModel.date), DateTime()),
                    type_=DateTime(timezone=True),
                ).label("last_applied_at"),
            )
            .where(CurrentTransactionModel.ledger_id == ledger_id)
            .group_by(CurrentTransactionModel.category_id)
            .subquery()
        )
        children = visible.alias("category_children")
        return (
            select(
                cast(visible.c.id, String).label("id"),
                *[
                    visible.c[field]
                    for field in (
                        "name",
                        "archived_at",
                        "notes",
                        "icon_key",
                        "color",
                        "sort_order",
                        "type",
                        "is_budgetable",
                        "created_at",
                    )
                ],
                cast(visible.c.parent_id, String).label("parent_id"),
                paths.c.full_path,
                cast(
                    (
                        func.length(paths.c.full_path)
                        - func.length(func.replace(paths.c.full_path, " / ", ""))
                    )
                    / 3,
                    Integer,
                ).label("depth"),
                (
                    ~exists(
                        select(children.c.id).where(
                            children.c.parent_id == visible.c.id,
                            children.c.archived_at.is_(None),
                        )
                    )
                ).label("is_leaf"),
                func.coalesce(statistics.c.transaction_count, 0).label(
                    "transaction_count"
                ),
                statistics.c.last_applied_at,
            )
            .join(paths, paths.c.leaf_id == visible.c.id)
            .outerjoin(statistics, statistics.c.category_id == visible.c.id)
            .order_by(
                visible.c.type,
                visible.c.parent_id.is_not(None),
                visible.c.sort_order,
                visible.c.name,
            )
        )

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
        return (
            await self.create_many(
                [
                    {
                        "name": name,
                        "category_type": category_type,
                        "parent_id": parent_id,
                        "notes": notes,
                        "icon_key": icon_key,
                        "color": color,
                        "sort_order": sort_order,
                    }
                ]
            )
        )[0]

    async def create_many(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Create a category set with one shared ancestry and sibling ordering read."""
        if not items:
            return []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            groups = {}
            for item in items:
                key = item.get("category_type", "expense")
                groups.setdefault(key, set()).add(
                    self._coerce_uuid(item.get("parent_id"))
                )
            parents = {
                parent
                for group in groups.values()
                for parent in group
                if parent is not None
            }
            existing = (
                list(
                    await session.scalars(
                        select(CategoryModel).where(
                            CategoryModel.ledger_id == ledger_id,
                            CategoryModel.id.in_(parents),
                        )
                    )
                )
                if parents
                else []
            )
            by_id = {row.id: row for row in existing}
            scope = or_(
                *(
                    (CategoryModel.type == kind)
                    & or_(
                        CategoryModel.parent_id.in_(
                            [p for p in values if p is not None]
                        ),
                        *(
                            [CategoryModel.parent_id.is_(None)]
                            if None in values
                            else []
                        ),
                    )
                    for kind, values in groups.items()
                )
            )
            order, names = {}, set()
            for kind, parent, maximum, active_names in await session.execute(
                select(
                    CategoryModel.type,
                    CategoryModel.parent_id,
                    func.max(CategoryModel.sort_order),
                    func.array_agg(CategoryModel.name).filter(
                        CategoryModel.archived_at.is_(None)
                    ),
                )
                .where(CategoryModel.ledger_id == ledger_id, scope)
                .group_by(CategoryModel.type, CategoryModel.parent_id)
            ):
                order[kind, parent] = maximum
                # Unicode casefold is the domain's name identity; PG16 lower()
                # does not cover expansions such as Straße -> strasse. The
                # existing ledger write lock serializes this one sibling read.
                names.update(
                    (kind, parent, name.strip().casefold())
                    for name in active_names or ()
                )
            created = []
            for item in items:
                name = _normalize_category_name(item["name"])
                category_type = item.get("category_type", "expense")
                parent_id = self._coerce_uuid(item.get("parent_id"))
                if parent_id is not None:
                    parent = by_id.get(parent_id)
                    if parent is None or parent.archived_at is not None:
                        raise ValueError("Parent category not found in ledger")
                    if parent.type != category_type:
                        raise ValueError("Parent category type must match child type")
                    if parent.parent_id is not None:
                        raise ValueError("Categories support at most one parent level")
                key = (category_type, parent_id)
                identity = (*key, name.casefold())
                if identity in names:
                    raise ValueError(
                        "Category name must be unique within the same parent"
                    )
                names.add(identity)
                resolved_sort = item.get("sort_order")
                if resolved_sort is None:
                    resolved_sort = order.get(key, -1) + 1
                order[key] = max(order.get(key, -1), resolved_sort)
                row = CategoryModel(
                    id=uuid4(),
                    ledger_id=ledger_id,
                    parent_id=parent_id,
                    name=name,
                    type=category_type,
                    notes=item.get("notes"),
                    icon_key=_coerce_category_icon_key(item.get("icon_key")),
                    color=_coerce_category_color(item.get("color")),
                    sort_order=resolved_sort,
                    is_budgetable=category_type == "expense",
                )
                created.append(row)
            fields = (
                "id",
                "ledger_id",
                "parent_id",
                "name",
                "type",
                "notes",
                "icon_key",
                "color",
                "sort_order",
                "is_budgetable",
            )
            try:
                inserted = await insert_records(
                    session,
                    CategoryModel,
                    [
                        {field: getattr(row, field) for field in fields}
                        for row in created
                    ],
                )
            except IntegrityError as exc:
                raise ValueError(
                    "Category name must be unique within the same parent"
                ) from exc
            returned = {row["id"]: CategoryModel(**row) for row in inserted}
            created = [returned[row.id] for row in created]
            row_by_id, child_ids = self._category_context([*existing, *created])
            return [
                self._to_category_dict(row, row_by_id, child_ids) for row in created
            ]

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
        fields = {
            key: value
            for key, value in {
                "name": name,
                "category_type": category_type,
                "sort_order": sort_order,
            }.items()
            if value is not None
        }
        for key, value, supplied in (
            ("parent_id", parent_id, patch_parent_id),
            ("notes", notes, patch_notes),
            ("icon_key", icon_key, patch_icon_key),
            ("color", color, patch_color),
        ):
            if supplied:
                fields[key] = value
        return (
            await self.apply_changes(
                [{"action": "update", "category_id": category_id, **fields}]
            )
        )[0]

    async def apply_changes(self, changes: list[dict]) -> list:
        """Mutate a category set against one locked tree, with set DML."""
        if not changes:
            return []
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            await session.get(LedgerModel, ledger_id, with_for_update=True)
            records = (
                await session.execute(
                    select(CategoryModel.__table__).where(
                        CategoryModel.ledger_id == ledger_id
                    )
                )
            ).mappings()
            tree = {row["id"]: CategoryModel(**row) for row in records}
            changed, removed, output, affected, retyped = [], [], [], set(), set()
            for change in changes:
                row = tree.get(self._coerce_uuid(change["category_id"]))
                if row is None or row.archived_at is not None:
                    output.append(
                        {"id": change["category_id"], "removed": False}
                        if change["action"] == "delete"
                        else None
                    )
                    continue
                if change["action"] == "delete":
                    removed.append(row)
                    output.append({"id": str(row.id), "removed": True})
                    continue
                old_parent, old_type = row.parent_id, row.type
                if "name" in change and change["name"] is not None:
                    row.name = _normalize_category_name(change["name"])
                for key in ("notes", "sort_order"):
                    if key in change:
                        setattr(row, key, change[key])
                if "parent_id" in change:
                    row.parent_id = self._coerce_uuid(change["parent_id"])
                if "icon_key" in change:
                    row.icon_key = _coerce_category_icon_key(change["icon_key"])
                if "color" in change:
                    row.color = _coerce_category_color(change["color"])
                if change.get("category_type") is not None:
                    row.type = change["category_type"]
                    row.is_budgetable = row.type == "expense"
                if old_type != row.type:
                    retyped.add(row.id)
                if old_type != row.type or old_parent != row.parent_id:
                    affected.update({row.id, old_parent, row.parent_id} - {None})
                changed.append(row)
                output.append(row)
            removed_ids = {row.id for row in removed}
            if any(
                row.parent_id in removed_ids and row.archived_at is None
                for row in tree.values()
            ):
                raise CategoryHasChildrenError(
                    "Move or delete child categories before deleting their parent"
                )
            names = set()
            for row in tree.values():
                if row.archived_at is not None or row.id in removed_ids:
                    continue
                identity = row.type, row.parent_id, row.name.strip().casefold()
                if identity in names:
                    raise ValueError(
                        "Category name must be unique within the same parent"
                    )
                names.add(identity)
                if row.parent_id is not None:
                    parent = tree.get(row.parent_id)
                    if (
                        parent is None
                        or parent.archived_at is not None
                        or parent.id in removed_ids
                    ):
                        raise ValueError("Parent category not found in ledger")
                    if parent.id == row.id or parent.parent_id is not None:
                        raise ValueError("Categories support at most one parent level")
                    if parent.type != row.type:
                        raise ValueError("Parent category type must match child type")
            if retyped and await self._financial_dependency_ids(
                session, ledger_id, retyped, include_budgets=False
            ):
                raise ValueError(
                    "Cannot change the type of a category with financial "
                    "history or active dependencies"
                )
            await LedgerBudgetRepository.clear_category_allocations(
                session=session,
                ledger_id=ledger_id,
                category_ids=affected,
                month=ledger_business_date().strftime("%Y-%m"),
            )
            fields = (
                "id",
                "name",
                "parent_id",
                "type",
                "notes",
                "icon_key",
                "color",
                "sort_order",
                "is_budgetable",
            )
            await update_records(
                session,
                CategoryModel,
                [{field: getattr(row, field) for field in fields} for row in changed],
                where=(CategoryModel.ledger_id == ledger_id,),
            )
            await self._delete_category_set(session, ledger_id, removed)
            stats = (
                await self._transaction_stats(session, [row.id for row in changed])
                if changed
                else {}
            )
            row_by_id, child_ids = self._category_context(
                [row for row in tree.values() if row.id not in removed_ids]
            )
            return [
                self._to_category_dict(row, row_by_id, child_ids, stats.get(row.id))
                if isinstance(row, CategoryModel)
                else row
                for row in output
            ]

    async def _financial_dependency_ids(
        self, session, ledger_id, category_ids, *, include_budgets=True
    ):
        """Find referenced identities once for the entire set."""
        if not category_ids:
            return set()
        category = CategoryModel
        child = CategoryModel.__table__.alias("children")
        dependencies = [
            exists(select(child.c.id).where(child.c.parent_id == category.id)),
            exists(
                select(JournalEntryModel.id).where(
                    JournalEntryModel.primary_category_id == category.id
                )
            ),
            exists(
                select(PostingModel.id).where(
                    or_(
                        PostingModel.category_id == category.id,
                        PostingModel.category_snapshot["root_id"].astext
                        == cast(category.id, String),
                    )
                )
            ),
            exists(
                select(SubscriptionModel.id).where(
                    SubscriptionModel.category_id == category.id
                )
            ),
            exists(
                select(InstallmentModel.id).where(
                    InstallmentModel.category_id == category.id
                )
            ),
        ]
        if include_budgets:
            dependencies.append(
                exists(
                    select(BudgetModel.id).where(
                        or_(
                            BudgetModel.category_id == category.id,
                            BudgetModel.scope_ref_id == category.id,
                            BudgetModel.category_snapshot["root_id"].astext
                            == cast(category.id, String),
                        )
                    )
                )
            )
        return set(
            await session.scalars(
                select(category.id).where(
                    category.ledger_id == ledger_id,
                    category.id.in_(category_ids),
                    or_(*dependencies),
                )
            )
        )

    async def _delete_category_set(self, session, ledger_id, rows):
        if not rows:
            return
        ids = {row.id for row in rows}
        as_of = ledger_business_date()
        active_subscription = exists(
            select(SubscriptionModel.id).where(
                SubscriptionModel.category_id == CategoryModel.id,
                ~exists(
                    select(SubscriptionPauseModel.id).where(
                        SubscriptionPauseModel.subscription_id == SubscriptionModel.id,
                        SubscriptionPauseModel.paused_from <= as_of,
                        or_(
                            SubscriptionPauseModel.resumed_on.is_(None),
                            SubscriptionPauseModel.resumed_on > as_of,
                        ),
                    )
                ),
            )
        )
        active_installment = exists(
            select(InstallmentModel.id).where(
                InstallmentModel.category_id == CategoryModel.id,
                InstallmentModel.status.in_(("active", "needs_repair")),
            )
        )
        if await session.scalar(
            select(CategoryModel.id)
            .where(
                CategoryModel.id.in_(ids), or_(active_subscription, active_installment)
            )
            .limit(1)
        ):
            raise ValueError(
                "Reassign active subscriptions or installments before deleting"
            )
        await LedgerBudgetRepository.clear_category_allocations(
            session=session,
            ledger_id=ledger_id,
            category_ids=ids | {row.parent_id for row in rows if row.parent_id},
            month=as_of.strftime("%Y-%m"),
        )
        retained = await self._financial_dependency_ids(session, ledger_id, ids)
        await update_records(
            session,
            CategoryModel,
            [
                {"id": category_id, "archived_at": datetime.now(UTC)}
                for category_id in retained
            ],
            where=(CategoryModel.ledger_id == ledger_id,),
        )
        if ids - retained:
            await session.execute(
                sql_delete(CategoryModel).where(CategoryModel.id.in_(ids - retained))
            )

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
        result = (
            await self.apply_changes([{"action": "delete", "category_id": category_id}])
        )[0]
        return result["removed"]

    async def delete_many(self, category_ids: list[str]) -> int:
        if not category_ids:
            raise ValueError("At least one category is required")
        async with session_scope() as session:
            with ledger_unit_of_work_scope(session):
                results = await self.apply_changes(
                    [
                        {"action": "delete", "category_id": category_id}
                        for category_id in dict.fromkeys(category_ids)
                    ]
                )
                if not all(row["removed"] for row in results):
                    raise ValueError("Category not found in ledger")
                return len(results)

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
        await self._delete_category_set(session, ledger_id, [row])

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
