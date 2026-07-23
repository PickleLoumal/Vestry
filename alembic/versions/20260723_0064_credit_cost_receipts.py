"""Add strict shadow-Credit receipts and provider billing statements.

Revision ID: 20260723_0064
Revises: 20260722_0063
Create Date: 2026-07-23
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260723_0064"
down_revision = "20260722_0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "ai_usage_events",
        "user_id",
        existing_type=sa.String(length=128),
        nullable=True,
    )
    op.add_column(
        "ai_usage_events",
        sa.Column("provider_request_id", sa.String(length=256), nullable=True),
    )
    op.create_index(
        "uq_ai_usage_provider_request",
        "ai_usage_events",
        ["provider", "provider_request_id"],
        unique=True,
        postgresql_where=sa.text("provider_request_id IS NOT NULL"),
    )
    op.execute(
        """
        CREATE POLICY ai_usage_events_platform_accounting
        ON ai_usage_events
        FOR ALL
        USING (user_id IS NULL AND current_app_user_id() IS NULL)
        WITH CHECK (user_id IS NULL AND current_app_user_id() IS NULL)
        """
    )

    op.create_table(
        "credit_cost_receipts",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("provider_request_id", sa.String(length=256), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("usage_kind", sa.String(length=16), nullable=False),
        sa.Column("input_type", sa.String(length=16), nullable=True),
        sa.Column("total_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost_usd_ticks", sa.BigInteger(), nullable=False),
        sa.Column("credit_microcredits", sa.BigInteger(), nullable=False),
        sa.Column("credit_pricing_version", sa.String(length=64), nullable=False),
        sa.Column("provider_pricing_version", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=True),
        sa.Column("billing_scope", sa.String(length=16), nullable=False),
        sa.Column("scenario", sa.String(length=64), nullable=False),
        sa.Column("run_id", sa.String(length=128), nullable=True),
        sa.Column("session_id", sa.String(length=128), nullable=True),
        sa.Column(
            "ai_usage_event_id",
            postgresql.UUID(as_uuid=False),
            nullable=False,
        ),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "provider IN ('glm', 'voyage')",
            name="ck_credit_receipt_provider",
        ),
        sa.CheckConstraint(
            "usage_kind IN ('inference', 'embedding')",
            name="ck_credit_receipt_usage_kind",
        ),
        sa.CheckConstraint(
            "(usage_kind = 'embedding' AND input_type IN ('query', 'document')) "
            "OR (usage_kind = 'inference' AND input_type IS NULL)",
            name="ck_credit_receipt_input_type",
        ),
        sa.CheckConstraint(
            "billing_scope IN ('user', 'platform')",
            name="ck_credit_receipt_billing_scope",
        ),
        sa.CheckConstraint(
            "(billing_scope = 'user' AND user_id IS NOT NULL) "
            "OR (billing_scope = 'platform' AND user_id IS NULL)",
            name="ck_credit_receipt_scope_owner",
        ),
        sa.CheckConstraint("total_tokens >= 0", name="ck_credit_receipt_tokens"),
        sa.CheckConstraint("cost_usd_ticks >= 0", name="ck_credit_receipt_cost"),
        sa.CheckConstraint(
            "credit_microcredits >= 0",
            name="ck_credit_receipt_credits",
        ),
        sa.ForeignKeyConstraint(
            ["ai_usage_event_id"],
            ["ai_usage_events.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider",
            "provider_request_id",
            name="uq_credit_receipt_provider_request",
        ),
        sa.UniqueConstraint(
            "ai_usage_event_id",
            name="uq_credit_receipt_ai_usage_event",
        ),
    )
    op.create_index(
        "ix_credit_receipts_user_created",
        "credit_cost_receipts",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_credit_receipts_provider_created",
        "credit_cost_receipts",
        ["provider", "created_at"],
    )
    op.create_index(
        "ix_credit_receipts_run",
        "credit_cost_receipts",
        ["run_id", "created_at"],
    )
    op.execute("ALTER TABLE credit_cost_receipts ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY credit_cost_receipts_owner_select
        ON credit_cost_receipts
        FOR SELECT
        USING (user_id = current_app_user_id())
        """
    )
    op.execute(
        """
        CREATE POLICY credit_cost_receipts_owner_insert
        ON credit_cost_receipts
        FOR INSERT
        WITH CHECK (
            user_id = current_app_user_id()
            OR (user_id IS NULL AND current_app_user_id() IS NULL)
        )
        """
    )

    op.create_table(
        "provider_billing_statements",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("source_reference", sa.String(length=256), nullable=False),
        sa.Column("gross_cost_usd_ticks", sa.BigInteger(), nullable=False),
        sa.Column("provider_credit_usd_ticks", sa.BigInteger(), nullable=False),
        sa.Column("net_cost_usd_ticks", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("imported_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "provider IN ('glm', 'voyage')",
            name="ck_provider_statement_provider",
        ),
        sa.CheckConstraint(
            "period_end >= period_start",
            name="ck_provider_statement_period",
        ),
        sa.CheckConstraint(
            "gross_cost_usd_ticks >= 0 "
            "AND provider_credit_usd_ticks >= 0 "
            "AND net_cost_usd_ticks >= 0",
            name="ck_provider_statement_costs",
        ),
        sa.CheckConstraint(
            "provider_credit_usd_ticks <= gross_cost_usd_ticks",
            name="ck_provider_statement_credit_cap",
        ),
        sa.CheckConstraint(
            "currency = 'USD'",
            name="ck_provider_statement_currency",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider",
            "source_reference",
            name="uq_provider_statement_reference",
        ),
    )
    op.create_index(
        "ix_provider_statement_period",
        "provider_billing_statements",
        ["provider", "period_start", "period_end"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_provider_statement_period",
        table_name="provider_billing_statements",
    )
    op.drop_table("provider_billing_statements")
    op.execute(
        "DROP POLICY IF EXISTS credit_cost_receipts_owner_insert "
        "ON credit_cost_receipts"
    )
    op.execute(
        "DROP POLICY IF EXISTS credit_cost_receipts_owner_select "
        "ON credit_cost_receipts"
    )
    op.drop_index("ix_credit_receipts_run", table_name="credit_cost_receipts")
    op.drop_index(
        "ix_credit_receipts_provider_created",
        table_name="credit_cost_receipts",
    )
    op.drop_index(
        "ix_credit_receipts_user_created",
        table_name="credit_cost_receipts",
    )
    op.drop_table("credit_cost_receipts")
    op.execute(
        "DROP POLICY IF EXISTS ai_usage_events_platform_accounting ON ai_usage_events"
    )
    op.drop_index("uq_ai_usage_provider_request", table_name="ai_usage_events")
    op.drop_column("ai_usage_events", "provider_request_id")
    op.execute("DELETE FROM ai_usage_events WHERE user_id IS NULL")
    op.alter_column(
        "ai_usage_events",
        "user_id",
        existing_type=sa.String(length=128),
        nullable=False,
    )
