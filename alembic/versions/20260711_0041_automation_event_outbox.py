"""Add durable Automation domain-event outbox.

Revision ID: 20260711_0041
Revises: 20260628_0040
Create Date: 2026-07-11
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260711_0041"
down_revision = "20260628_0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_event_outbox",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("ledger_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("source_ref", sa.String(length=255), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_automation_event_outbox_pending",
        "automation_event_outbox",
        ["delivered_at", "created_at"],
    )
    op.create_index(
        "ix_automation_event_outbox_user_id",
        "automation_event_outbox",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_automation_event_outbox_user_id",
        table_name="automation_event_outbox",
    )
    op.drop_index(
        "ix_automation_event_outbox_pending",
        table_name="automation_event_outbox",
    )
    op.drop_table("automation_event_outbox")
