"""Rename ledger base currency to reporting currency.

Revision ID: 20260514_0028
Revises: 20260503_0027
Create Date: 2026-05-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260514_0028"
down_revision = "20260503_0027"
branch_labels = None
depends_on = None


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "ledgers")

    if "base_currency" in columns and "reporting_currency" not in columns:
        op.alter_column(
            "ledgers",
            "base_currency",
            new_column_name="reporting_currency",
            existing_type=sa.String(length=3),
            existing_nullable=False,
        )
        return

    if "reporting_currency" not in columns:
        op.add_column(
            "ledgers",
            sa.Column("reporting_currency", sa.String(length=3), nullable=False, server_default="HKD"),
        )
        op.alter_column("ledgers", "reporting_currency", server_default=None)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "ledgers")

    if "reporting_currency" in columns and "base_currency" not in columns:
        op.alter_column(
            "ledgers",
            "reporting_currency",
            new_column_name="base_currency",
            existing_type=sa.String(length=3),
            existing_nullable=False,
        )
