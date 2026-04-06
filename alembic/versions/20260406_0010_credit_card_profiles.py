"""Add account subtype and credit card profile metadata.

Revision ID: 20260406_0010
Revises: 20260403_0009
Create Date: 2026-04-06
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260406_0010"
down_revision = "20260403_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("subtype", sa.String(length=32), nullable=True))
    op.create_index("ix_accounts_subtype", "accounts", ["subtype"], unique=False)

    op.create_table(
        "credit_card_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("issuer", sa.String(length=255), nullable=True),
        sa.Column("credit_limit", sa.Numeric(18, 2), nullable=True),
        sa.Column("statement_day", sa.Integer(), nullable=True),
        sa.Column("payment_due_day", sa.Integer(), nullable=True),
        sa.Column("grace_period_days", sa.Integer(), nullable=True),
        sa.Column("autopay_mode", sa.String(length=32), nullable=True),
        sa.Column("minimum_payment_rule", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id"),
    )
    op.create_index(
        "ix_credit_card_profiles_account_id",
        "credit_card_profiles",
        ["account_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_credit_card_profiles_account_id", table_name="credit_card_profiles"
    )
    op.drop_table("credit_card_profiles")
    op.drop_index("ix_accounts_subtype", table_name="accounts")
    op.drop_column("accounts", "subtype")
