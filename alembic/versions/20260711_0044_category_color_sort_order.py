"""Add category color and sort_order for labels tree UI.

Revision ID: 20260711_0044
Revises: 20260711_0043
Create Date: 2026-07-11
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260711_0044"
down_revision = "20260711_0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column("color", sa.String(length=7), nullable=True),
    )
    op.add_column(
        "categories",
        sa.Column(
            "sort_order",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )

    # Backfill sibling sort_order from (type, parent_id, name) order.
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT
                    id,
                    ROW_NUMBER() OVER (
                        PARTITION BY ledger_id, type, parent_id
                        ORDER BY name ASC
                    ) - 1 AS rn
                FROM categories
            )
            UPDATE categories AS c
            SET sort_order = ranked.rn
            FROM ranked
            WHERE c.id = ranked.id
            """
        )
    )


def downgrade() -> None:
    op.drop_column("categories", "sort_order")
    op.drop_column("categories", "color")
