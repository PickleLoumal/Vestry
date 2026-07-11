"""Add durable conversational CSV import sessions.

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
        "csv_import_sessions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("ledger_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("filename", sa.String(length=512), nullable=False),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("schema_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("encoding", sa.String(length=32), nullable=True),
        sa.Column("delimiter", sa.String(length=8), nullable=True),
        sa.Column("header_row", sa.Integer(), nullable=True),
        sa.Column("mapping", postgresql.JSONB(), nullable=False),
        sa.Column("source_profile", postgresql.JSONB(), nullable=False),
        sa.Column("counts", postgresql.JSONB(), nullable=False),
        sa.Column("account_matches", postgresql.JSONB(), nullable=False),
        sa.Column("category_matches", postgresql.JSONB(), nullable=False),
        sa.Column("allowed_actions", postgresql.JSONB(), nullable=False),
        sa.Column("progress_stage", sa.String(length=64), nullable=False),
        sa.Column("progress_completed", sa.Integer(), nullable=False),
        sa.Column("progress_total", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.String(length=255), nullable=True),
        sa.Column("commit_idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("raw_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_csv_import_sessions_owner_user_id",
        "csv_import_sessions",
        ["owner_user_id"],
    )
    op.create_index(
        "ix_csv_import_sessions_ledger_id", "csv_import_sessions", ["ledger_id"]
    )
    op.create_index("ix_csv_import_sessions_status", "csv_import_sessions", ["status"])
    op.create_index(
        "ix_csv_import_sessions_owner_status",
        "csv_import_sessions",
        ["owner_user_id", "status"],
    )
    op.create_index(
        "ix_csv_import_sessions_file_sha256",
        "csv_import_sessions",
        ["file_sha256"],
    )
    op.create_index(
        "ix_csv_import_sessions_raw_expires_at",
        "csv_import_sessions",
        ["raw_expires_at"],
    )

    op.create_table(
        "csv_import_blobs",
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("payload", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["csv_import_sessions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("session_id"),
    )

    op.create_table(
        "csv_import_rows",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("raw_data", postgresql.JSONB(), nullable=True),
        sa.Column("normalized_data", postgresql.JSONB(), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("issues", postgresql.JSONB(), nullable=False),
        sa.Column("duplicate", postgresql.JSONB(), nullable=True),
        sa.Column("relationship", postgresql.JSONB(), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=True),
        sa.Column("transaction_id", sa.UUID(), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id", "row_number", name="uq_csv_import_row_number"
        ),
    )
    op.create_index("ix_csv_import_rows_session_id", "csv_import_rows", ["session_id"])
    op.create_index("ix_csv_import_rows_decision", "csv_import_rows", ["decision"])
    op.create_index(
        "ix_csv_import_rows_fingerprint", "csv_import_rows", ["fingerprint"]
    )
    op.create_index(
        "ix_csv_import_rows_transaction_id", "csv_import_rows", ["transaction_id"]
    )
    op.create_index(
        "ix_csv_import_rows_session_decision",
        "csv_import_rows",
        ["session_id", "decision"],
    )
    op.create_index(
        "ix_csv_import_rows_session_confidence",
        "csv_import_rows",
        ["session_id", "confidence"],
    )

    op.create_table(
        "csv_import_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("ledger_id", sa.UUID(), nullable=False),
        sa.Column("schema_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("mapping", postgresql.JSONB(), nullable=False),
        sa.Column("account_aliases", postgresql.JSONB(), nullable=False),
        sa.Column("category_aliases", postgresql.JSONB(), nullable=False),
        sa.Column("merchant_aliases", postgresql.JSONB(), nullable=False),
        sa.Column("source_metadata", postgresql.JSONB(), nullable=False),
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
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_user_id",
            "ledger_id",
            "schema_fingerprint",
            name="uq_csv_import_profile_owner_schema",
        ),
    )
    op.create_index(
        "ix_csv_import_profiles_owner_user_id",
        "csv_import_profiles",
        ["owner_user_id"],
    )
    op.create_index(
        "ix_csv_import_profiles_ledger_id", "csv_import_profiles", ["ledger_id"]
    )

    op.create_table(
        "csv_import_audit",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("mapping_version", sa.Integer(), nullable=False),
        sa.Column("target_refs", postgresql.JSONB(), nullable=False),
        sa.Column("transaction_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["csv_import_sessions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id", "row_number", name="uq_csv_import_audit_row_number"
        ),
    )
    op.create_index(
        "ix_csv_import_audit_session_id", "csv_import_audit", ["session_id"]
    )
    op.create_index(
        "ix_csv_import_audit_fingerprint", "csv_import_audit", ["fingerprint"]
    )
    op.create_index("ix_csv_import_audit_outcome", "csv_import_audit", ["outcome"])
    op.create_index(
        "ix_csv_import_audit_transaction_id", "csv_import_audit", ["transaction_id"]
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_user_owns_csv_import(target_session_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM csv_import_sessions
                WHERE id = target_session_id
                  AND owner_user_id = current_app_user_id()
            )
        $$;
        """
    )
    owner_policy_tables = ("csv_import_sessions", "csv_import_profiles")
    for table in owner_policy_tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {table}_owner_all ON {table}
            FOR ALL
            USING (owner_user_id = current_app_user_id())
            WITH CHECK (owner_user_id = current_app_user_id())
            """
        )

    child_policy_tables = (
        "csv_import_blobs",
        "csv_import_rows",
        "csv_import_audit",
    )
    for table in child_policy_tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {table}_owner_all ON {table}
            FOR ALL
            USING (current_user_owns_csv_import(session_id))
            WITH CHECK (current_user_owns_csv_import(session_id))
            """
        )


def downgrade() -> None:
    for table in (
        "csv_import_audit",
        "csv_import_rows",
        "csv_import_blobs",
        "csv_import_profiles",
        "csv_import_sessions",
    ):
        op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_csv_import(uuid)")
    op.drop_table("csv_import_audit")
    op.drop_table("csv_import_profiles")
    op.drop_table("csv_import_rows")
    op.drop_table("csv_import_blobs")
    op.drop_table("csv_import_sessions")
