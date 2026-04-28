"""Add tags to installment schedules.

Revision ID: 20260428_0023
Revises: 20260408_0022
Create Date: 2026-04-28
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260428_0023"
down_revision = "20260408_0022"
branch_labels = None
depends_on = None


def _column_names(inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "tags" in _column_names(inspector, "installments"):
        return
    op.add_column(
        "installments",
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
    if "tags" in _column_names(inspector, "installments"):
        op.drop_column("installments", "tags")
