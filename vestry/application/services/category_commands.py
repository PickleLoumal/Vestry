"""Category read and command contracts shared by VQL and the application."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pydantic_core import to_jsonable_python
from sqlalchemy import select

from vestry.application.services.ledger_commands.context import (
    require_command_execution,
)
from vestry.application.services.proposals import (
    ProposalRevisionContent,
)
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
from vestry.ledger.models import BudgetModel, LedgerModel
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.presentation.schemas.categories import (
    CategoryCreateRequest,
    CategoryUpdateRequest,
)


class CategoryCreate(CategoryCreateRequest):
    model_config = ConfigDict(extra="forbid")
    action: Literal["create"]


class CategoryUpdate(CategoryUpdateRequest):
    model_config = ConfigDict(extra="forbid")
    action: Literal["update"]
    category_id: str


class CategoryDelete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["delete"]
    category_id: str


CategoryChange = Annotated[
    CategoryCreate | CategoryUpdate | CategoryDelete, Field(discriminator="action")
]
_CATEGORY_CHANGE = TypeAdapter(CategoryChange)


class CategoryChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: list[CategoryChange] = Field(min_length=1)


class CategoryMutations(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: list[
        Annotated[CategoryUpdate | CategoryDelete, Field(discriminator="action")]
    ] = Field(min_length=1)


class CategoryRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str
    name: str
    type: Literal["expense", "income"]
    parent_id: str | None
    full_path: str
    depth: int
    is_leaf: bool
    is_budgetable: bool
    notes: str | None
    icon_key: str | None
    color: str | None
    sort_order: int
    archived_at: str | None
    created_at: str | None
    transaction_count: int
    last_applied_at: str | None


class CategoryTreeResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    items: list[CategoryRecord]
    total: int
    ledger_id: str
    include_archived: bool
    source_revision: str
    availability: Literal["available"] = "available"


def _revision(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            to_jsonable_python(value), sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


async def read_categories(arguments: dict[str, Any]) -> dict[str, Any]:
    repo = LedgerCategoryRepository()
    async with session_scope() as session:
        ledger_id = await repo._resolve_ledger_id(session)
        with ledger_unit_of_work_scope(session):
            items = to_jsonable_python(
                await repo.list_categories(
                    include_archived=bool(arguments.get("include_archived", False))
                )
            )
        return CategoryTreeResponse.model_validate(
            {
                "items": items,
                "total": len(items),
                "ledger_id": str(ledger_id),
                "include_archived": bool(arguments.get("include_archived", False)),
                "source_revision": _revision(
                    {"ledger_id": str(ledger_id), "items": items}
                ),
            }
        ).model_dump(mode="json")


async def _state(repo, session, ledger_id):
    with ledger_unit_of_work_scope(session):
        categories = sorted(
            to_jsonable_python(await repo.list_categories(include_archived=True)),
            key=lambda row: row["id"],
        )
    rows = (
        (
            await session.execute(
                select(BudgetModel)
                .where(BudgetModel.ledger_id == ledger_id)
                .order_by(BudgetModel.id)
            )
        )
        .scalars()
        .all()
    )
    budgets = [
        {
            column.name: to_jsonable_python(getattr(row, column.name))
            for column in BudgetModel.__table__.columns
        }
        for row in rows
    ]
    state = {"ledger_id": str(ledger_id), "categories": categories, "budgets": budgets}
    return state


def category_state_revision(state: dict[str, Any], change: dict[str, Any]) -> str:
    """Fence only the reviewed categories and their budget allocations."""
    before = next(
        (row for row in state["categories"] if row["id"] == change.get("category_id")),
        {},
    )
    ids = {
        change.get("category_id"),
        before.get("parent_id"),
        change.get("parent_id"),
    } - {None}
    structural = bool(before) and (
        change["action"] == "delete"
        or change.get("parent_id", before.get("parent_id")) != before.get("parent_id")
        or (change.get("category_type") or before.get("type")) != before.get("type")
    )
    categories = [
        {
            key: value
            for key, value in row.items()
            # Activity and child-derived presentation fields change when an
            # independent sibling is added. They are not edits to the reviewed
            # category; structural constraints are checked by the writer.
            if key not in {"transaction_count", "last_applied_at", "is_leaf"}
        }
        for row in state["categories"]
        if row["id"] in ids
    ]
    budgets = [
        row
        for row in state["budgets"]
        if structural
        and (
            (
                row["scope_type"] == "category"
                and (
                    (row["scope_ref_id"] or row["category_id"]) in ids
                    or (row["category_snapshot"] or {}).get("root_id") in ids
                )
            )
            or row["scope_type"] == "total"
        )
    ]
    # Another category's deletion can copy unchanged allocations into a new
    # monthly template. Fence changes in meaning, not new row IDs or redundant
    # template boundaries; retain real effective dates and monthly overrides.
    templates: dict[str, list[dict[str, Any]]] = {}
    other = []
    for row in budgets:
        content = {
            key: value for key, value in row.items() if key not in {"id", "created_at"}
        }
        if row["period_type"] == "template":
            month = content.pop("period_value")
            templates.setdefault(month, []).append(content)
        else:
            other.append(content)
    timeline = []
    previous = None
    for month, allocations in sorted(templates.items()):
        allocations = sorted(allocations, key=_revision)
        if allocations != previous:
            timeline.append({"from_month": month, "allocations": allocations})
            previous = allocations
    return _revision(
        {
            "ledger_id": state["ledger_id"],
            "categories": categories,
            "budgets": {"templates": timeline, "other": sorted(other, key=_revision)},
        }
    )


async def prepare_category_change(
    change: dict[str, Any], *, previous: dict[str, Any] | None = None
) -> dict[str, Any]:
    normalized = _CATEGORY_CHANGE.validate_python(change).model_dump(
        mode="json", exclude_unset=True
    )
    repo = LedgerCategoryRepository()
    async with session_scope() as session:
        ledger_id = await repo._resolve_ledger_id(session)
        state = await _state(repo, session, ledger_id)
        revision = category_state_revision(state, normalized)
        if (
            previous is not None
            and category_state_revision(state, previous["change"])
            != previous["_state_revision"]
        ):
            raise ValueError(
                "Category or budget state changed; "
                "read categories and create a fresh proposal"
            )
        by_id = {
            row["id"]: row for row in state["categories"] if row["archived_at"] is None
        }
        action = normalized["action"]
        before = None if action == "create" else by_id.get(normalized["category_id"])
        if action != "create" and before is None:
            raise ValueError("Category not found in active ledger")
        if action == "update" and len(normalized) == 2:
            raise ValueError("Category update must change at least one field")
        after = (
            None
            if action == "delete"
            else {**(before or {"type": "expense", "parent_id": None}), **normalized}
        )
        if after is not None:
            after["type"] = normalized.get("category_type") or after["type"]
            if after.get("name") is None:
                raise ValueError("Category name cannot be null")
            parent = by_id.get(after.get("parent_id"))
            if after.get("parent_id") and parent is None:
                raise ValueError("Parent category not found in active ledger")
            if parent and (
                parent["parent_id"] is not None
                or parent["type"] != after["type"]
                or parent["id"] == normalized.get("category_id")
            ):
                raise ValueError(
                    "Parent must be a different root category "
                    "with the same income/expense type"
                )
            after["full_path"] = (
                f"{parent['name']} / {after['name']}" if parent else after["name"]
            )
            if (
                before
                and parent
                and any(row["parent_id"] == before["id"] for row in by_id.values())
            ):
                raise ValueError(
                    "Move or delete child categories before nesting this group"
                )
            if any(
                row["id"] != (before or {}).get("id")
                and row["parent_id"] == after.get("parent_id")
                and row["type"] == after["type"]
                and row["name"].strip().casefold() == after["name"].strip().casefold()
                for row in by_id.values()
            ):
                raise ValueError("Category name must be unique within the same parent")
            if before and after["type"] != before["type"]:
                await repo._assert_no_financial_dependencies(
                    session=session,
                    ledger_id=ledger_id,
                    category_id=repo._coerce_uuid(before["id"]),
                    action="change the type of",
                    include_budgets=False,
                )
        if action == "delete":
            if any(row["parent_id"] == before["id"] for row in by_id.values()):
                raise ValueError(
                    "Move or delete child categories before deleting this parent"
                )
            blockers = await repo.active_dependencies(
                session=session,
                ledger_id=ledger_id,
                category_id=repo._coerce_uuid(before["id"]),
            )
            if blockers:
                raise ValueError(
                    "Reassign active subscriptions or installments first: "
                    + ", ".join(f"{item['name']} ({item['id']})" for item in blockers)
                )
        structural = before is not None and (
            after is None
            or after["parent_id"] != before["parent_id"]
            or after["type"] != before["type"]
        )
        affected = sorted(
            (
                {
                    before["id"],
                    before["parent_id"],
                    after["parent_id"] if after else None,
                }
                - {None}
            )
            if structural
            else []
        )
        month = ledger_business_date().strftime("%Y-%m")
        return {
            "change": normalized,
            "_state_revision": revision,
            "_budget_month": month,
            "_details": {
                "before": before,
                "after": after,
                "affected_categories": [by_id[key]["full_path"] for key in affected],
                "budget_reset_from": month if structural else None,
            },
        }


async def normalize_category_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if set(payload) != {"change", "_state_revision", "_budget_month", "_details"}:
        raise ValueError(
            "Category proposal lacks its reviewed state; create a fresh proposal"
        )
    _CATEGORY_CHANGE.validate_python(payload["change"])
    return payload


async def patch_category_payload(payload, previous, _patch):
    return await prepare_category_change(
        {**previous["change"], **payload["change"]}, previous=previous
    )


async def category_revision_content(payload, _previous=None) -> ProposalRevisionContent:
    change = payload["change"]
    details = payload["_details"]
    name = (
        change.get("name")
        or (details.get("before") or {}).get("full_path")
        or "Category"
    )
    return ProposalRevisionContent(
        summary=f"{change['action'].capitalize()} category: {name}",
        details=details,
        impact_snapshot={
            "budget_reset_from": details["budget_reset_from"],
            "affected_categories": details["affected_categories"],
        },
    )


async def execute_category_change(payload: dict[str, Any]) -> dict[str, Any]:
    execution = require_command_execution()
    if execution.session is None:
        raise RuntimeError("Category command requires a PostgreSQL unit of work")
    repo = LedgerCategoryRepository()
    session = execution.session
    ledger_id = await repo._resolve_ledger_id(session)
    await session.get(LedgerModel, ledger_id, with_for_update=True)
    if (
        payload["_details"]["budget_reset_from"] is not None
        and ledger_business_date().strftime("%Y-%m") != payload["_budget_month"]
    ):
        raise ValueError("Budget month changed; create a fresh category proposal")
    state = await _state(repo, session, ledger_id)
    revision = category_state_revision(state, payload["change"])
    if revision != payload["_state_revision"]:
        raise ValueError(
            "Category or budget state changed after proposal preparation; "
            "create a fresh proposal"
        )
    change = dict(payload["change"])
    action = change.pop("action")
    if action == "create":
        return {"category": await repo.create(**change)}
    category_id = change.pop("category_id")
    if action == "delete":
        await repo.delete(category_id)
        retained = next(
            (
                row
                for row in await repo.list_categories(include_archived=True)
                if row["id"] == category_id
            ),
            None,
        )
        return {
            "category_id": category_id,
            "archived": retained is not None,
            "deleted": retained is None,
        }
    return {
        "category": await repo.update(
            category_id,
            **change,
            **{
                f"patch_{key}": key in change
                for key in ("parent_id", "notes", "icon_key", "color")
            },
        )
    }
