"""Add icon identity fields to subscriptions.

Revision ID: 20260527_0031
Revises: 20260527_0030
Create Date: 2026-05-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260527_0031"
down_revision = "20260527_0030"
branch_labels = None
depends_on = None


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "subscriptions")

    if "icon_source" not in columns:
        op.add_column(
            "subscriptions",
            sa.Column("icon_source", sa.String(length=32), nullable=True),
        )
    if "icon_key" not in columns:
        op.add_column(
            "subscriptions",
            sa.Column("icon_key", sa.String(length=96), nullable=True),
        )
    if "icon_url" not in columns:
        op.add_column(
            "subscriptions",
            sa.Column("icon_url", sa.String(length=2000), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "subscriptions")
    for column_name in ("icon_url", "icon_key", "icon_source"):
        if column_name in columns:
            op.drop_column("subscriptions", column_name)
