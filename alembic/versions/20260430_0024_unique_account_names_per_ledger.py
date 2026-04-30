"""Enforce unique account names per ledger.

Revision ID: 20260430_0024
Revises: 20260428_0023
Create Date: 2026-04-30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260430_0024"
down_revision = "20260428_0023"
branch_labels = None
depends_on = None


INDEX_NAME = "ux_accounts_ledger_normalized_name"


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            """
            SELECT ledger_id, lower(btrim(name)) AS normalized_name, count(*) AS count
            FROM accounts
            WHERE is_system = false
            GROUP BY ledger_id, lower(btrim(name))
            HAVING count(*) > 1
            ORDER BY ledger_id, normalized_name
            """
        )
    ).fetchall()
    if duplicates:
        details = ", ".join(
            f"ledger={row.ledger_id} name={row.normalized_name!r} count={row.count}"
            for row in duplicates
        )
        raise RuntimeError(
            "Cannot add unique account-name index; duplicate account names exist: "
            f"{details}"
        )

    op.create_index(
        INDEX_NAME,
        "accounts",
        ["ledger_id", sa.text("lower(btrim(name))")],
        unique=True,
        postgresql_where=sa.text("is_system = false"),
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="accounts")
