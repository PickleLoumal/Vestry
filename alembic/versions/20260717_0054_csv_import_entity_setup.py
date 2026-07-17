"""Add entity_setup progress state to CSV import sessions.

Revision ID: 20260717_0054
Revises: 20260716_0053
Create Date: 2026-07-17
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260717_0054"
down_revision = "20260716_0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "csv_import_sessions",
        sa.Column(
            "entity_setup",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("csv_import_sessions", "entity_setup")
