"""Consolidate multi-ledger data into a single canonical ledger.

Revision ID: 20260316_0003
Revises: 20260316_0002
Create Date: 2026-03-16
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from datetime import datetime

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260316_0003"
down_revision = "20260316_0002"
branch_labels = None
depends_on = None


class _CategoryRow:
    __slots__ = ("id", "parent_id", "name", "category_type", "created_at")

    def __init__(
        self,
        *,
        id: uuid.UUID,
        parent_id: uuid.UUID | None,
        name: str,
        category_type: str,
        created_at: datetime | None,
    ) -> None:
        self.id = id
        self.parent_id = parent_id
        self.name = name
        self.category_type = category_type
        self.created_at = created_at


def _semantic_tag_for_ledger(name: str) -> str | None:
    normalized = (name or "").strip()
    return normalized or None


def _append_unique_tags(existing: object, new_items: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()

    if isinstance(existing, list):
        for item in existing:
            value = str(item).strip()
            if not value or value in seen:
                continue
            seen.add(value)
            out.append(value)

    for item in new_items:
        value = str(item).strip()
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)

    return out


def _normalize_category_name(name: str) -> str:
    return (name or "").strip().casefold()


def _resolve_category_mapping(
    categories: dict[uuid.UUID, _CategoryRow],
) -> dict[uuid.UUID, uuid.UUID]:
    keep_by_key: dict[tuple[str, str, uuid.UUID | None], uuid.UUID] = {}
    resolved: dict[uuid.UUID, uuid.UUID] = {}
    visiting: set[uuid.UUID] = set()

    def resolve(category_id: uuid.UUID | None) -> uuid.UUID | None:
        if category_id is None:
            return None
        if category_id in resolved:
            return resolved[category_id]
        if category_id in visiting:
            # Defensive fallback for malformed parent cycles.
            resolved[category_id] = category_id
            return category_id

        row = categories.get(category_id)
        if row is None:
            return None

        visiting.add(category_id)
        parent_keep_id = resolve(row.parent_id)
        visiting.discard(category_id)

        key = (
            _normalize_category_name(row.name),
            (row.category_type or "expense").strip().casefold(),
            parent_keep_id,
        )
        existing_keep = keep_by_key.get(key)
        if existing_keep is None:
            keep_by_key[key] = category_id
            resolved[category_id] = category_id
        else:
            resolved[category_id] = existing_keep
        return resolved[category_id]

    for cid in categories:
        resolve(cid)

    return resolved


def _upsert_primary_ledger(bind) -> tuple[uuid.UUID, str]:
    ledgers = sa.table(
        "ledgers",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("name", sa.String(length=255)),
        sa.column("base_currency", sa.String(length=3)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rows = (
        bind.execute(
            sa.select(
                ledgers.c.id,
                ledgers.c.name,
                ledgers.c.base_currency,
                ledgers.c.created_at,
            ).order_by(ledgers.c.created_at.asc(), ledgers.c.name.asc())
        )
        .mappings()
        .all()
    )
    if rows:
        row = rows[0]
        return row["id"], str(row["name"] or "Primary Ledger")

    ledger_id = uuid.uuid4()
    bind.execute(
        sa.text(
            """
            INSERT INTO ledgers (id, name, base_currency, created_at)
            VALUES (:id, :name, :base_currency, NOW())
            """
        ),
        {
            "id": ledger_id,
            "name": "Primary Ledger",
            "base_currency": "HKD",
        },
    )
    return ledger_id, "Primary Ledger"


def _backfill_transaction_tags(bind) -> None:
    rows = bind.execute(
        sa.text(
            """
            SELECT t.id, t.tags, l.name AS ledger_name
            FROM transactions t
            JOIN ledgers l ON l.id = t.ledger_id
            """
        )
    ).mappings()

    for row in rows:
        ledger_name = str(row["ledger_name"] or "").strip()
        semantic = _semantic_tag_for_ledger(ledger_name)
        additions = [tag for tag in (semantic,) if tag]
        if not additions:
            continue

        new_tags = _append_unique_tags(row["tags"], additions)
        if isinstance(row["tags"], list) and new_tags == row["tags"]:
            continue

        bind.execute(
            sa.text(
                """
                UPDATE transactions
                SET tags = CAST(:tags AS JSONB)
                WHERE id = :tx_id
                """
            ),
            {
                "tx_id": row["id"],
                "tags": json.dumps(new_tags, ensure_ascii=False),
            },
        )


def _dedupe_categories(bind) -> None:
    rows = (
        bind.execute(
            sa.text(
                """
                SELECT id, parent_id, name, type, created_at
                FROM categories
                ORDER BY created_at ASC, id ASC
                """
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        return

    categories = {
        row["id"]: _CategoryRow(
            id=row["id"],
            parent_id=row["parent_id"],
            name=str(row["name"] or ""),
            category_type=str(row["type"] or "expense"),
            created_at=row["created_at"],
        )
        for row in rows
    }
    mapping = _resolve_category_mapping(categories)
    duplicates = [(old_id, keep_id) for old_id, keep_id in mapping.items() if old_id != keep_id]

    # Update parent pointers on categories that are retained.
    for category_id, row in categories.items():
        keep_id = mapping[category_id]
        if keep_id != category_id:
            continue
        new_parent_id = mapping.get(row.parent_id, row.parent_id)
        if new_parent_id == row.parent_id:
            continue
        bind.execute(
            sa.text("UPDATE categories SET parent_id = :parent_id WHERE id = :id"),
            {"id": category_id, "parent_id": new_parent_id},
        )

    reference_tables = [
        ("transactions", "category_id"),
        ("budgets", "category_id"),
        ("subscriptions", "category_id"),
        ("installments", "category_id"),
        ("categories", "parent_id"),
    ]
    for old_id, keep_id in duplicates:
        for table_name, column_name in reference_tables:
            bind.execute(
                sa.text(
                    f"UPDATE {table_name} SET {column_name} = :keep_id WHERE {column_name} = :old_id"
                ),
                {"old_id": old_id, "keep_id": keep_id},
            )

    for old_id, _ in duplicates:
        bind.execute(
            sa.text("DELETE FROM categories WHERE id = :old_id"),
            {"old_id": old_id},
        )


def _repoint_ledger_foreign_keys(bind, canonical_ledger_id: uuid.UUID) -> None:
    ledger_tables = [
        "accounts",
        "categories",
        "transactions",
        "budgets",
        "subscriptions",
        "installments",
        "piggy_banks",
    ]
    for table_name in ledger_tables:
        bind.execute(
            sa.text(
                f"""
                UPDATE {table_name}
                SET ledger_id = :canonical_ledger_id
                WHERE ledger_id <> :canonical_ledger_id
                """
            ),
            {"canonical_ledger_id": canonical_ledger_id},
        )


def upgrade() -> None:
    bind = op.get_bind()

    canonical_ledger_id, _canonical_ledger_name = _upsert_primary_ledger(bind)
    _backfill_transaction_tags(bind)
    _dedupe_categories(bind)
    _repoint_ledger_foreign_keys(bind, canonical_ledger_id)

    bind.execute(
        sa.text("DELETE FROM ledgers WHERE id <> :canonical_ledger_id"),
        {"canonical_ledger_id": canonical_ledger_id},
    )


def downgrade() -> None:
    # Irreversible data migration:
    # multiple ledgers are merged and category identities are deduplicated.
    raise RuntimeError("Cannot downgrade 20260316_0003 single-ledger consolidation")
