"""Normalize flat category labels into hierarchical parent/leaf categories.

Revision ID: 20260402_0007
Revises: 20260320_0006
Create Date: 2026-04-02
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from alembic import op
import sqlalchemy as sa

revision = "20260402_0007"
down_revision = "20260320_0006"
branch_labels = None
depends_on = None


def _split_hierarchical_category_label(label: str) -> tuple[str, str] | None:
    normalized = str(label or "").strip()
    if not normalized:
        return None

    delimiters = (" / ", "/", " - ", "-", " – ", " — ")
    for delimiter in delimiters:
        if delimiter not in normalized:
            continue
        parent_name, leaf_name = (part.strip() for part in normalized.split(delimiter, 1))
        if parent_name and leaf_name:
            return parent_name, leaf_name
    return None


def _build_category_hierarchy_plan(
    rows: Iterable[dict[str, object]],
) -> dict[str, list[dict[str, object]]]:
    items = [dict(row) for row in rows]
    row_by_id = {item["id"]: item for item in items}
    existing_root_parents = {
        (item["ledger_id"], item["type"], item["name"])
        for item in items
        if item.get("parent_id") is None
    }
    existing_child_keys = set()
    for item in items:
        parent_id = item.get("parent_id")
        if parent_id is None:
            continue
        parent_row = row_by_id.get(parent_id)
        if parent_row is None:
            continue
        existing_child_keys.add(
            (
                item["ledger_id"],
                item["type"],
                parent_row["name"],
                item["name"],
            )
        )

    parents_to_create: list[dict[str, object]] = []
    planned_parent_keys: set[tuple[object, object, object]] = set()
    leaf_updates: list[dict[str, object]] = []
    planned_child_keys: set[tuple[object, object, object, object]] = set(existing_child_keys)

    for item in items:
        if item.get("parent_id") is not None:
            continue

        split = _split_hierarchical_category_label(str(item.get("name") or ""))
        if split is None:
            continue

        parent_name, leaf_name = split
        parent_key = (item["ledger_id"], item["type"], parent_name)
        child_key = (item["ledger_id"], item["type"], parent_name, leaf_name)

        if child_key in planned_child_keys:
            raise ValueError(
                f"Duplicate leaf category detected for parent '{parent_name}' and child '{leaf_name}'"
            )
        planned_child_keys.add(child_key)

        if parent_key not in existing_root_parents and parent_key not in planned_parent_keys:
            parents_to_create.append(
                {
                    "ledger_id": item["ledger_id"],
                    "type": item["type"],
                    "name": parent_name,
                }
            )
            planned_parent_keys.add(parent_key)

        leaf_updates.append(
            {
                "category_id": item["id"],
                "ledger_id": item["ledger_id"],
                "type": item["type"],
                "old_name": item["name"],
                "new_name": leaf_name,
                "parent_name": parent_name,
            }
        )

    return {
        "parents_to_create": parents_to_create,
        "leaf_updates": leaf_updates,
    }


def upgrade() -> None:
    bind = op.get_bind()

    rows = (
        bind.execute(
            sa.text(
                """
                SELECT id, ledger_id, parent_id, name, type
                FROM categories
                ORDER BY created_at ASC, name ASC
                """
            )
        )
        .mappings()
        .all()
    )
    plan = _build_category_hierarchy_plan(rows)

    parent_ids = {
        (row["ledger_id"], row["type"], row["name"]): row["id"]
        for row in rows
        if row.get("parent_id") is None
    }

    for parent in plan["parents_to_create"]:
        parent_id = uuid.uuid4()
        bind.execute(
            sa.text(
                """
                INSERT INTO categories (id, ledger_id, parent_id, name, type, notes, created_at)
                VALUES (:id, :ledger_id, NULL, :name, :type, NULL, now())
                """
            ),
            {
                "id": parent_id,
                "ledger_id": parent["ledger_id"],
                "name": parent["name"],
                "type": parent["type"],
            },
        )
        parent_ids[(parent["ledger_id"], parent["type"], parent["name"])] = parent_id

    for update in plan["leaf_updates"]:
        parent_id = parent_ids[(update["ledger_id"], update["type"], update["parent_name"])]
        bind.execute(
            sa.text(
                """
                UPDATE categories
                SET name = :new_name,
                    parent_id = :parent_id
                WHERE id = :category_id
                """
            ),
            {
                "category_id": update["category_id"],
                "new_name": update["new_name"],
                "parent_id": parent_id,
            },
        )

    bind.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_categories_root_name_per_type
            ON categories (ledger_id, type, name)
            WHERE parent_id IS NULL
            """
        )
    )
    bind.execute(
        sa.text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_categories_child_name_per_parent
            ON categories (ledger_id, type, parent_id, name)
            WHERE parent_id IS NOT NULL
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("DROP INDEX IF EXISTS ux_categories_root_name_per_type"))
    bind.execute(sa.text("DROP INDEX IF EXISTS ux_categories_child_name_per_parent"))
