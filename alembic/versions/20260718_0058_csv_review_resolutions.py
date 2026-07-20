"""Add durable CSV Review AI resolution runs.

Revision ID: 20260718_0058
Revises: 20260718_0057
Create Date: 2026-07-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260718_0058"
down_revision: str | None = "20260718_0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "csv_review_resolution_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("base_session_version", sa.Integer(), nullable=False),
        sa.Column("selected_row_ids", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("row_statuses", postgresql.JSONB(), nullable=False),
        sa.Column("token_usage", postgresql.JSONB(), nullable=False),
        sa.Column("task_id", sa.String(length=255), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["csv_import_sessions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_csv_review_resolution_runs_session_status",
        "csv_review_resolution_runs",
        ["session_id", "status"],
    )
    op.create_index(
        "ix_csv_review_resolution_runs_owner_user_id",
        "csv_review_resolution_runs",
        ["owner_user_id"],
    )
    op.create_index(
        "ix_csv_review_resolution_runs_status",
        "csv_review_resolution_runs",
        ["status"],
    )

    op.create_table(
        "csv_review_resolution_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("row_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("checklist_id", sa.String(length=64), nullable=False),
        sa.Column("field", sa.String(length=64), nullable=False),
        sa.Column("proposed_value", postgresql.JSONB(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("basis_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("atomic_group_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["csv_review_resolution_runs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["csv_import_sessions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["row_id"], ["csv_import_rows.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_csv_review_resolution_items_run_status",
        "csv_review_resolution_items",
        ["run_id", "status"],
    )
    op.create_index(
        "ix_csv_review_resolution_items_session_row",
        "csv_review_resolution_items",
        ["session_id", "row_id"],
    )
    op.create_index(
        "ix_csv_review_resolution_items_owner_user_id",
        "csv_review_resolution_items",
        ["owner_user_id"],
    )
    op.create_index(
        "ix_csv_review_resolution_items_status",
        "csv_review_resolution_items",
        ["status"],
    )

    for table in ("csv_review_resolution_runs", "csv_review_resolution_items"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {table}_owner_all ON {table}
            FOR ALL
            USING (owner_user_id = current_app_user_id())
            WITH CHECK (owner_user_id = current_app_user_id())
            """
        )


def downgrade() -> None:
    op.drop_table("csv_review_resolution_items")
    op.drop_table("csv_review_resolution_runs")
