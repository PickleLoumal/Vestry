"""Add scoped budget fields.

Revision ID: 20260406_0012
Revises: 20260406_0011
Create Date: 2026-04-06
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260406_0012"
down_revision = "20260406_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("budgets", sa.Column("scope_type", sa.String(length=32), nullable=True))
    op.add_column("budgets", sa.Column("scope_value", sa.String(length=255), nullable=True))
    op.add_column(
        "budgets",
        sa.Column("scope_ref_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_budgets_scope_ref_id_categories",
        "budgets",
        "categories",
        ["scope_ref_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.execute(
        sa.text(
            """
            UPDATE budgets
            SET
                scope_type = 'category',
                scope_ref_id = category_id
            WHERE category_id IS NOT NULL
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE budgets
            SET scope_type = 'total'
            WHERE category_id IS NULL
            """
        )
    )

    op.alter_column(
        "budgets",
        "scope_type",
        existing_type=sa.String(length=32),
        nullable=False,
    )
    op.create_check_constraint(
        "ck_budgets_scope_type_valid",
        "budgets",
        "scope_type IN ('total', 'category', 'tag')",
    )
    op.create_check_constraint(
        "ck_budgets_scope_shape_valid",
        "budgets",
        """
        (
            scope_type = 'total'
            AND scope_value IS NULL
            AND scope_ref_id IS NULL
            AND category_id IS NULL
        ) OR (
            scope_type = 'category'
            AND scope_ref_id IS NOT NULL
            AND scope_value IS NULL
            AND (category_id IS NULL OR category_id = scope_ref_id)
        ) OR (
            scope_type = 'tag'
            AND scope_value IS NOT NULL
            AND btrim(scope_value) <> ''
            AND scope_ref_id IS NULL
            AND category_id IS NULL
        )
        """,
    )

    bind = op.get_bind()
    duplicate_rows = bind.execute(
        sa.text(
            """
            SELECT
                ledger_id::text AS ledger_id,
                period_type,
                period_value,
                scope_type,
                scope_value,
                scope_ref_id::text AS scope_ref_id,
                COUNT(*) AS row_count
            FROM budgets
            GROUP BY
                ledger_id,
                period_type,
                period_value,
                scope_type,
                scope_value,
                scope_ref_id
            HAVING COUNT(*) > 1
            ORDER BY row_count DESC, ledger_id, period_type, period_value
            LIMIT 5
            """
        )
    ).mappings().all()
    if duplicate_rows:
        details = "; ".join(
            (
                f"ledger_id={row['ledger_id']}, "
                f"period_type={row['period_type']}, "
                f"period_value={row['period_value']}, "
                f"scope_type={row['scope_type']}, "
                f"scope_value={row['scope_value']!r}, "
                f"scope_ref_id={row['scope_ref_id']!r}, "
                f"count={row['row_count']}"
            )
            for row in duplicate_rows
        )
        raise RuntimeError(
            "Cannot create ux_budgets_scope_identity because duplicate scoped budget "
            f"rows exist after backfill: {details}"
        )

    op.create_index(
        "ux_budgets_scope_identity",
        "budgets",
        [
            "ledger_id",
            "period_type",
            "period_value",
            "scope_type",
            "scope_value",
            "scope_ref_id",
        ],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    op.drop_index("ux_budgets_scope_identity", table_name="budgets")
    op.drop_constraint("ck_budgets_scope_shape_valid", "budgets", type_="check")
    op.drop_constraint("ck_budgets_scope_type_valid", "budgets", type_="check")
    op.drop_constraint(
        "fk_budgets_scope_ref_id_categories",
        "budgets",
        type_="foreignkey",
    )
    op.drop_column("budgets", "scope_ref_id")
    op.drop_column("budgets", "scope_value")
    op.drop_column("budgets", "scope_type")
