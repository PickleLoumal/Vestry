"""Enhance installments table with fee, status, auto_post, and source tracking.

Revision ID: 20260316_0002
Revises: 20260212_0001
Create Date: 2026-03-16
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260316_0002"
down_revision = "20260212_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installments",
        sa.Column(
            "original_amount",
            sa.Numeric(precision=18, scale=2),
            nullable=True,
            comment="Pre-fee principal before bank adds interest/handling charges",
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "fee_total",
            sa.Numeric(precision=18, scale=2),
            nullable=True,
            server_default=sa.text("0"),
            comment="Total handling fee across all periods",
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "fee_per_period",
            sa.Numeric(precision=18, scale=2),
            nullable=True,
            server_default=sa.text("0"),
            comment="Handling fee charged per billing period",
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "source_transaction_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
            comment="Original transaction that triggered this installment conversion",
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'active'"),
            comment="active | completed | cancelled",
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "auto_post",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="Automatically post expense transaction on due date",
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "notes",
            sa.Text(),
            nullable=True,
        ),
    )

    op.create_foreign_key(
        "fk_installments_source_transaction",
        "installments",
        "transactions",
        ["source_transaction_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_installments_status",
        "installments",
        ["status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_installments_status", table_name="installments")
    op.drop_constraint(
        "fk_installments_source_transaction",
        "installments",
        type_="foreignkey",
    )
    op.drop_column("installments", "notes")
    op.drop_column("installments", "auto_post")
    op.drop_column("installments", "status")
    op.drop_column("installments", "source_transaction_id")
    op.drop_column("installments", "fee_per_period")
    op.drop_column("installments", "fee_total")
    op.drop_column("installments", "original_amount")
