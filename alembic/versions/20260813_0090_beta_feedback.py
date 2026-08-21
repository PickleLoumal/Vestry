"""Move authenticated beta feedback into Vestry PostgreSQL.

Revision ID: 20260813_0090
Revises: 20260810_0089
Create Date: 2026-08-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260813_0090"
down_revision: str | None = "20260810_0089"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "beta_feedback",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.UUID(), nullable=False),
        sa.Column("short_id", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column(
            "reasons",
            postgresql.ARRAY(sa.String(length=32)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "allow_contact", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "diagnostics_included", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("status", sa.String(length=32), server_default="new", nullable=False),
        sa.Column("app_version", sa.String(length=64), nullable=True),
        sa.Column("build_sha", sa.String(length=64), nullable=True),
        sa.Column("platform", sa.String(length=32), nullable=True),
        sa.Column("architecture", sa.String(length=32), nullable=True),
        sa.Column("locale", sa.String(length=32), nullable=True),
        sa.Column("installation_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delete_after", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "category IN ('bug', 'idea', 'question', 'ai_response', 'other')",
            name="ck_beta_feedback_category",
        ),
        sa.CheckConstraint(
            "source IN ('help_menu', 'settings', 'thumbs_down')",
            name="ck_beta_feedback_source",
        ),
        sa.CheckConstraint(
            "reasons <@ ARRAY['incorrect', 'unclear', 'missing_context', "
            "'tool_data_problem', 'other']::varchar[] AND cardinality(reasons) <= 5",
            name="ck_beta_feedback_reasons",
        ),
        sa.CheckConstraint(
            "status IN ('new', 'acknowledged', 'investigating', 'resolved', 'closed')",
            name="ck_beta_feedback_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("short_id"),
        sa.UniqueConstraint(
            "owner_user_id",
            "idempotency_key",
            name="uq_beta_feedback_owner_idempotency",
        ),
    )
    op.create_index(
        "ix_beta_feedback_owner_created",
        "beta_feedback",
        ["owner_user_id", "created_at"],
    )
    op.create_index(
        "ix_beta_feedback_status_created",
        "beta_feedback",
        ["status", "created_at"],
    )

    op.create_table(
        "beta_feedback_diagnostics",
        sa.Column("feedback_id", sa.UUID(), nullable=False),
        sa.Column("schema_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "schema_version = 1", name="ck_beta_feedback_diagnostics_version"
        ),
        sa.ForeignKeyConstraint(
            ["feedback_id"], ["beta_feedback.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("feedback_id"),
    )

    op.create_table(
        "beta_feedback_notification_outbox",
        sa.Column("feedback_id", sa.UUID(), nullable=False),
        sa.Column(
            "state", sa.String(length=32), server_default="pending", nullable=False
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'processing', 'delivered', 'failed')",
            name="ck_beta_feedback_outbox_state",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_beta_feedback_outbox_attempts"),
        sa.ForeignKeyConstraint(
            ["feedback_id"], ["beta_feedback.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("feedback_id"),
    )
    op.create_index(
        "ix_beta_feedback_outbox_due",
        "beta_feedback_notification_outbox",
        ["state", "next_attempt_at"],
        postgresql_where=sa.text("attempts < 8 AND state IN ('pending', 'processing')"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_beta_feedback_outbox_due",
        table_name="beta_feedback_notification_outbox",
    )
    op.drop_table("beta_feedback_notification_outbox")
    op.drop_table("beta_feedback_diagnostics")
    op.drop_index("ix_beta_feedback_status_created", table_name="beta_feedback")
    op.drop_index("ix_beta_feedback_owner_created", table_name="beta_feedback")
    op.drop_table("beta_feedback")
