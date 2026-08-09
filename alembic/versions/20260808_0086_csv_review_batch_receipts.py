"""Persist idempotent CSV review batch acceptance receipts.

Revision ID: 20260808_0086
Revises: 20260807_0085
Create Date: 2026-08-08
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260808_0086"
down_revision: str | None = "20260807_0085"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "csv_review_resolution_batch_receipts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("requested_item_ids", postgresql.JSONB(), nullable=False),
        sa.Column("before_version", sa.Integer(), nullable=False),
        sa.Column("after_version", sa.Integer(), nullable=False),
        sa.Column("units", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(requested_item_ids) = 'array'",
            name="ck_csv_review_batch_receipt_item_ids",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(units) = 'array'",
            name="ck_csv_review_batch_receipt_units",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["csv_import_sessions.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id",
            "owner_user_id",
            "idempotency_key",
            name="uq_csv_review_batch_receipt_idempotency",
        ),
    )
    op.create_index(
        "ix_csv_review_resolution_batch_receipts_session_id",
        "csv_review_resolution_batch_receipts",
        ["session_id"],
    )
    op.create_index(
        "ix_csv_review_resolution_batch_receipts_owner_user_id",
        "csv_review_resolution_batch_receipts",
        ["owner_user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_csv_review_resolution_batch_receipts_owner_user_id",
        table_name="csv_review_resolution_batch_receipts",
    )
    op.drop_index(
        "ix_csv_review_resolution_batch_receipts_session_id",
        table_name="csv_review_resolution_batch_receipts",
    )
    op.drop_table("csv_review_resolution_batch_receipts")
