"""Add card_last4 for safe payment-card display.

Revision ID: 20260614_0037
Revises: 20260614_0036
Create Date: 2026-06-14
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260614_0037"
down_revision = "20260614_0036"
branch_labels = None
depends_on = None


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "card_last4" in _column_names(inspector, "accounts"):
        return

    op.add_column("accounts", sa.Column("card_last4", sa.String(length=4), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "card_last4" not in _column_names(inspector, "accounts"):
        return

    op.drop_column("accounts", "card_last4")
