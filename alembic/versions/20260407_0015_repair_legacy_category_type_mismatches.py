"""Repair legacy transaction/category type mismatches.

Revision ID: 20260407_0015
Revises: 20260407_0014
Create Date: 2026-04-07
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import op

revision = "20260407_0015"
down_revision = "20260407_0014"
branch_labels = None
depends_on = None


def _ensure_root_category(
    conn: sa.Connection,
    *,
    ledger_id: str,
    name: str,
    category_type: str,
) -> str:
    existing = conn.execute(
        sa.text(
            """
            SELECT id
            FROM categories
            WHERE ledger_id = :ledger_id
              AND name = :name
              AND type = :category_type
              AND parent_id IS NULL
            ORDER BY created_at ASC
            LIMIT 1
            """
        ),
        {
            "ledger_id": ledger_id,
            "name": name,
            "category_type": category_type,
        },
    ).scalar()
    if existing is not None:
        return str(existing)

    new_id = str(uuid.uuid4())
    conn.execute(
        sa.text(
            """
            INSERT INTO categories (
                id, ledger_id, parent_id, name, type, is_budgetable, notes
            ) VALUES (
                :id, :ledger_id, NULL, :name, :category_type, :is_budgetable, NULL
            )
            """
        ),
        {
            "id": new_id,
            "ledger_id": ledger_id,
            "name": name,
            "category_type": category_type,
            "is_budgetable": category_type == "expense",
        },
    )
    return new_id


def upgrade() -> None:
    conn = op.get_bind()

    mismatches = conn.execute(
        sa.text(
            """
            SELECT
                t.id AS tx_id,
                t.ledger_id AS ledger_id,
                t.type AS tx_type,
                c.id AS current_category_id,
                c.name AS category_name
            FROM transactions t
            JOIN categories c ON c.id = t.category_id
            WHERE t.category_id IS NOT NULL
              AND t.journal_entry_id IS NULL
              AND t.type IN ('income', 'expense')
              AND c.type <> t.type
            ORDER BY t.ledger_id, c.name, t.type, t.date, t.id
            """
        )
    ).mappings()

    target_cache: dict[tuple[str, str, str], str] = {}
    touched_source_ids: set[str] = set()

    for row in mismatches:
        ledger_id = str(row["ledger_id"])
        tx_type = str(row["tx_type"])
        category_name = str(row["category_name"])
        source_category_id = str(row["current_category_id"])
        tx_id = str(row["tx_id"])

        key = (ledger_id, category_name, tx_type)
        target_category_id = target_cache.get(key)
        if target_category_id is None:
            target_category_id = _ensure_root_category(
                conn,
                ledger_id=ledger_id,
                name=category_name,
                category_type=tx_type,
            )
            target_cache[key] = target_category_id

        conn.execute(
            sa.text(
                """
                UPDATE transactions
                SET category_id = :target_category_id
                WHERE id = :tx_id
                """
            ),
            {
                "target_category_id": target_category_id,
                "tx_id": tx_id,
            },
        )
        touched_source_ids.add(source_category_id)

    for source_id in touched_source_ids:
        row = conn.execute(
            sa.text(
                """
                SELECT
                    c.id,
                    c.ledger_id,
                    c.name,
                    c.type,
                    c.parent_id,
                    EXISTS(
                        SELECT 1
                        FROM categories c2
                        WHERE c2.ledger_id = c.ledger_id
                          AND c2.name = c.name
                          AND c2.type <> c.type
                          AND c2.parent_id IS NULL
                    ) AS has_opposite_root,
                    EXISTS(
                        SELECT 1
                        FROM transactions t
                        WHERE t.category_id = c.id
                    ) AS has_any_tx,
                    EXISTS(
                        SELECT 1
                        FROM budgets b
                        WHERE b.category_id = c.id
                           OR b.scope_ref_id = c.id
                    ) AS has_budget
                FROM categories c
                WHERE c.id = :source_id
                """
            ),
            {"source_id": source_id},
        ).mappings().first()

        if row is None:
            continue
        if str(row["type"]) != "expense":
            continue
        if row["parent_id"] is not None:
            continue
        if not bool(row["has_opposite_root"]):
            continue
        if bool(row["has_any_tx"]) or bool(row["has_budget"]):
            continue

        conn.execute(
            sa.text(
                """
                UPDATE categories
                SET is_budgetable = false
                WHERE id = :source_id
                """
            ),
            {"source_id": source_id},
        )


def downgrade() -> None:
    # Irreversible data repair: leave corrected categories/transactions as-is.
    pass
