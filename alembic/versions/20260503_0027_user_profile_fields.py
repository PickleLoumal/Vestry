"""Add editable user profile fields.

Revision ID: 20260503_0027
Revises: 20260503_0026
Create Date: 2026-05-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260503_0027"
down_revision = "20260503_0026"
branch_labels = None
depends_on = None


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "app_users")

    if "display_name" not in columns:
        op.add_column("app_users", sa.Column("display_name", sa.String(length=120), nullable=True))
    if "avatar_url" not in columns:
        op.add_column("app_users", sa.Column("avatar_url", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = _column_names(inspector, "app_users")

    if "avatar_url" in columns:
        op.drop_column("app_users", "avatar_url")
    if "display_name" in columns:
        op.drop_column("app_users", "display_name")
