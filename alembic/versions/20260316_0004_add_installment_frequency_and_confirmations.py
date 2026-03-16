"""Add installment frequency and immutable confirmation snapshots.

Revision ID: 20260316_0004
Revises: 20260316_0003
Create Date: 2026-03-16
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260316_0004"
down_revision = "20260316_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installments",
        sa.Column(
            "frequency",
            sa.String(length=16),
            nullable=False,
            server_default="monthly",
        ),
    )

    op.create_table(
        "installment_confirmations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("installment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["installment_id"], ["installments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("installment_id"),
    )
    op.create_index(
        op.f("ix_installment_confirmations_installment_id"),
        "installment_confirmations",
        ["installment_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_installment_confirmations_ledger_id"),
        "installment_confirmations",
        ["ledger_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_installment_confirmations_ledger_id"),
        table_name="installment_confirmations",
    )
    op.drop_index(
        op.f("ix_installment_confirmations_installment_id"),
        table_name="installment_confirmations",
    )
    op.drop_table("installment_confirmations")
    op.drop_column("installments", "frequency")
