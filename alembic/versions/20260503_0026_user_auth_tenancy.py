"""Add application users and ledger ownership.

Revision ID: 20260503_0026
Revises: 20260503_0025
Create Date: 2026-05-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260503_0026"
down_revision = "20260503_0025"
branch_labels = None
depends_on = None


def _table_names(inspector: sa.Inspector) -> set[str]:
    return set(inspector.get_table_names())


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = _table_names(inspector)

    if "app_users" not in tables:
        op.create_table("app_users",
            sa.Column("id", sa.UUID(), nullable=False, server_default=sa.text("gen_random_uuid()")),
            sa.Column("username", sa.Text(), nullable=False),
            sa.Column("password_hash", sa.Text(), nullable=False),
            sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("username", name="uq_app_users_username"),
        )

    if "ledgers" in tables and "owner_user_id" not in _column_names(inspector, "ledgers"):
        op.add_column("ledgers",
            sa.Column("owner_user_id", sa.String(length=64), nullable=True),
        )
        op.create_index("ix_ledgers_owner_user_id", "ledgers", ["owner_user_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = _table_names(inspector)

    if "ledgers" in tables and "owner_user_id" in _column_names(inspector, "ledgers"):
        op.drop_index("ix_ledgers_owner_user_id", table_name="ledgers")
        op.drop_column("ledgers", "owner_user_id")

    if "app_users" in tables:
        op.drop_table("app_users")
