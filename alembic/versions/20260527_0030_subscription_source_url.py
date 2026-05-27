"""Add source URL to subscriptions.

Revision ID: 20260527_0030
Revises: 20260527_0029
Create Date: 2026-05-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260527_0030"
down_revision = "20260527_0029"
branch_labels = None
depends_on = None


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "source_url" in _column_names(inspector, "subscriptions"):
        return

    op.add_column(
        "subscriptions",
        sa.Column("source_url", sa.String(length=2000), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "source_url" in _column_names(inspector, "subscriptions"):
        op.drop_column("subscriptions", "source_url")
