"""Delete orphaned opposite-type root categories left by legacy repairs.

Revision ID: 20260408_0022
Revises: 20260408_0021
Create Date: 2026-04-08
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "20260408_0022"
down_revision = "20260408_0021"
branch_labels = None
depends_on = None

_USAGE_FLAGS = (
    "has_tx",
    "has_journal",
    "has_posting",
    "has_budget",
    "has_subscription",
    "has_installment",
    "has_child",
)


def _has_live_usage(row: dict[str, Any]) -> bool:
    return any(bool(row.get(flag)) for flag in _USAGE_FLAGS)


def _as_datetime(value: Any) -> datetime | None:
    return value if isinstance(value, datetime) else None


def _build_cleanup_plan(rows: list[dict[str, Any]]) -> list[str]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("parent_id") is not None:
            continue
        key = (str(row.get("ledger_id") or ""), str(row.get("name") or ""))
        grouped.setdefault(key, []).append(row)

    deletions: list[str] = []
    for group_rows in grouped.values():
        by_type = {str(row.get("type") or ""): row for row in group_rows}
        income = by_type.get("income")
        expense = by_type.get("expense")
        if income is None or expense is None:
            continue

        income_live = _has_live_usage(income)
        expense_live = _has_live_usage(expense)
        if income_live == expense_live:
            continue

        candidate = income if not income_live else expense
        keeper = expense if candidate is income else income

        candidate_created = _as_datetime(candidate.get("created_at"))
        keeper_created = _as_datetime(keeper.get("created_at"))
        if (
            candidate_created is not None
            and keeper_created is not None
            and candidate_created > keeper_created
        ):
            # If the unused duplicate is newer than the live row, keep it: this can be an
            # intentional future category rather than a stale legacy ghost.
            continue

        candidate_id = str(candidate.get("id") or "").strip()
        if candidate_id:
            deletions.append(candidate_id)

    return sorted(set(deletions))


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            """
            SELECT
                c.id,
                c.ledger_id,
                c.parent_id,
                c.name,
                c.type,
                c.created_at,
                EXISTS(
                    SELECT 1 FROM transactions t WHERE t.category_id = c.id
                ) AS has_tx,
                EXISTS(
                    SELECT 1 FROM journal_entries j WHERE j.primary_category_id = c.id
                ) AS has_journal,
                EXISTS(
                    SELECT 1 FROM postings p WHERE p.category_id = c.id
                ) AS has_posting,
                EXISTS(
                    SELECT 1
                    FROM budgets b
                    WHERE b.category_id = c.id OR b.scope_ref_id = c.id
                ) AS has_budget,
                EXISTS(
                    SELECT 1 FROM subscriptions s WHERE s.category_id = c.id
                ) AS has_subscription,
                EXISTS(
                    SELECT 1 FROM installments i WHERE i.category_id = c.id
                ) AS has_installment,
                EXISTS(
                    SELECT 1 FROM categories child WHERE child.parent_id = c.id
                ) AS has_child
            FROM categories c
            WHERE c.parent_id IS NULL
              AND EXISTS(
                    SELECT 1
                    FROM categories opposite
                    WHERE opposite.ledger_id = c.ledger_id
                      AND opposite.parent_id IS NULL
                      AND opposite.name = c.name
                      AND opposite.type <> c.type
                )
            ORDER BY c.ledger_id, c.name, c.type, c.created_at, c.id
            """
        )
    ).mappings().all()

    for category_id in _build_cleanup_plan([dict(row) for row in rows]):
        conn.execute(
            sa.text("DELETE FROM categories WHERE id = :category_id"),
            {"category_id": category_id},
        )


def downgrade() -> None:
    # Irreversible data cleanup.
    pass
