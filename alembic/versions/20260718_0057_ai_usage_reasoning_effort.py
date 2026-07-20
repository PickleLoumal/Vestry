"""Add reasoning_effort to AI usage events.

Revision ID: 20260718_0057
Revises: 20260718_0056
Create Date: 2026-07-18
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260718_0057"
down_revision = "20260718_0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_usage_events",
        sa.Column("reasoning_effort", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_usage_events", "reasoning_effort")
