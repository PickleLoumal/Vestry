"""Add tags to subscription schedules.

Revision ID: 20260503_0025
Revises: 20260430_0024
Create Date: 2026-05-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260503_0025"
down_revision = "20260430_0024"
branch_labels = None
depends_on = None


def _column_names(inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "tags" in _column_names(inspector, "subscriptions"):
        return
    op.add_column(
        "subscriptions",
        sa.Column(
            "tags",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "tags" in _column_names(inspector, "subscriptions"):
        op.drop_column("subscriptions", "tags")
