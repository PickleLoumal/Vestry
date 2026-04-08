"""Persist ledger proposals: legacy rows + grouped batches (normalized).

Revision ID: 20260408_0020
Revises: 20260408_0019
Create Date: 2026-04-08
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260408_0020"
down_revision = "20260408_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "proposal_legacy_records",
        sa.Column("proposal_id", sa.String(length=80), nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("actor", sa.String(length=256), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "impact_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execution_result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint("proposal_id"),
    )
    op.create_index(
        "ix_proposal_legacy_records_session_id",
        "proposal_legacy_records",
        ["session_id"],
        unique=False,
    )

    op.create_table(
        "proposal_groups",
        sa.Column("group_id", sa.String(length=80), nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("actor", sa.String(length=256), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("title", sa.Text(), server_default="", nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("group_id"),
    )
    op.create_index(
        "ix_proposal_groups_session_created",
        "proposal_groups",
        ["session_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "proposal_items",
        sa.Column("item_id", sa.String(length=80), nullable=False),
        sa.Column("group_id", sa.String(length=80), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("current_revision_id", sa.String(length=80), nullable=False),
        sa.Column("execution_result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("legacy_proposal_id", sa.String(length=80), nullable=True),
        sa.ForeignKeyConstraint(["group_id"], ["proposal_groups.group_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("item_id"),
        sa.UniqueConstraint("group_id", "display_order", name="uq_proposal_items_group_display_order"),
    )
    op.create_index(
        "ix_proposal_items_group_id",
        "proposal_items",
        ["group_id"],
        unique=False,
    )
    op.create_index(
        "uq_proposal_items_legacy_proposal_id",
        "proposal_items",
        ["legacy_proposal_id"],
        unique=True,
        postgresql_where=sa.text("legacy_proposal_id IS NOT NULL"),
    )

    op.create_table(
        "proposal_revisions",
        sa.Column("revision_id", sa.String(length=80), nullable=False),
        sa.Column("item_id", sa.String(length=80), nullable=False),
        sa.Column("summary", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "impact_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("supersedes_revision_id", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["proposal_items.item_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("revision_id"),
    )
    op.create_index(
        "ix_proposal_revisions_item_created",
        "proposal_revisions",
        ["item_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_proposal_revisions_item_id",
        "proposal_revisions",
        ["item_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_proposal_revisions_item_id", table_name="proposal_revisions")
    op.drop_index("ix_proposal_revisions_item_created", table_name="proposal_revisions")
    op.drop_table("proposal_revisions")
    op.drop_index("uq_proposal_items_legacy_proposal_id", table_name="proposal_items")
    op.drop_index("ix_proposal_items_group_id", table_name="proposal_items")
    op.drop_table("proposal_items")
    op.drop_index("ix_proposal_groups_session_created", table_name="proposal_groups")
    op.drop_table("proposal_groups")
    op.drop_index("ix_proposal_legacy_records_session_id", table_name="proposal_legacy_records")
    op.drop_table("proposal_legacy_records")
