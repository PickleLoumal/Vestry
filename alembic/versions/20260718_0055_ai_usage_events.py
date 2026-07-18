"""Add owner-scoped AI token usage events.

Revision ID: 20260718_0055
Revises: 20260717_0054
Create Date: 2026-07-18
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260718_0055"
down_revision = "20260717_0054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_usage_events",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("scenario", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "cached_input_tokens", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "reasoning_tokens", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("run_id", sa.String(length=128), nullable=True),
        sa.Column("session_id", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("input_tokens >= 0", name="ck_ai_usage_input_nonnegative"),
        sa.CheckConstraint(
            "cached_input_tokens >= 0", name="ck_ai_usage_cached_nonnegative"
        ),
        sa.CheckConstraint("output_tokens >= 0", name="ck_ai_usage_output_nonnegative"),
        sa.CheckConstraint(
            "reasoning_tokens >= 0", name="ck_ai_usage_reasoning_nonnegative"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ai_usage_events_user_created",
        "ai_usage_events",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_ai_usage_events_user_scenario",
        "ai_usage_events",
        ["user_id", "scenario"],
    )
    op.execute("ALTER TABLE ai_usage_events ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY ai_usage_events_owner_all
        ON ai_usage_events
        FOR ALL
        USING (user_id = current_app_user_id())
        WITH CHECK (user_id = current_app_user_id())
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS ai_usage_events_owner_all ON ai_usage_events")
    op.drop_index("ix_ai_usage_events_user_scenario", table_name="ai_usage_events")
    op.drop_index("ix_ai_usage_events_user_created", table_name="ai_usage_events")
    op.drop_table("ai_usage_events")
