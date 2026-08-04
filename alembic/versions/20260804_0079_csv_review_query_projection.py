"""Normalize CSV review resolution rows and indexed review projections.

Revision ID: 20260804_0079
Revises: 20260803_0078
Create Date: 2026-08-04
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260804_0079"
down_revision: str | None = "20260803_0078"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _backfill_review_query_projection() -> None:
    """Use the release's canonical readiness rule for the one-time backfill."""

    from vestry.imports.contracts import CsvImportRow
    from vestry.imports.row_readiness import row_readiness_complete

    connection = op.get_bind()
    sessions = connection.execute(
        sa.text("SELECT id, account_matches FROM csv_import_sessions")
    ).mappings()
    update_projection = sa.text(
        """
        UPDATE csv_import_rows
        SET review_complete = :review_complete,
            review_transaction_type = :review_transaction_type
        WHERE id = :projection_row_id
        """
    )
    for session in sessions:
        rows = connection.execute(
            sa.text(
                """
                SELECT id, row_number, raw_data, normalized_data, confidence,
                       decision, issues, duplicate, relationship, fingerprint,
                       transaction_id
                FROM csv_import_rows
                WHERE session_id = :session_id
                ORDER BY row_number
                """
            ),
            {"session_id": session["id"]},
        ).mappings()
        account_matches = tuple(session["account_matches"] or [])
        for partition in rows.partitions(1000):
            updates: list[dict[str, object]] = []
            for stored in partition:
                row = CsvImportRow(
                    id=UUID(str(stored["id"])),
                    row_number=int(stored["row_number"]),
                    raw_data=dict(stored["raw_data"] or {}),
                    normalized_data=dict(stored["normalized_data"] or {}),
                    confidence=(
                        float(stored["confidence"])
                        if stored["confidence"] is not None
                        else None
                    ),
                    decision=str(stored["decision"]),
                    issues=tuple(stored["issues"] or []),
                    duplicate=(
                        dict(stored["duplicate"])
                        if stored["duplicate"] is not None
                        else None
                    ),
                    relationship=(
                        dict(stored["relationship"])
                        if stored["relationship"] is not None
                        else None
                    ),
                    fingerprint=stored["fingerprint"],
                    transaction_id=(
                        UUID(str(stored["transaction_id"]))
                        if stored["transaction_id"] is not None
                        else None
                    ),
                )
                updates.append(
                    {
                        "projection_row_id": row.id,
                        "review_complete": row_readiness_complete(
                            row,
                            account_matches=account_matches,
                        ),
                        "review_transaction_type": str(
                            row.normalized_data.get("transaction_type") or "expense"
                        ),
                    }
                )
            if updates:
                connection.execute(update_projection, updates)


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_csv_import_rows_id_session",
        "csv_import_rows",
        ["id", "session_id"],
    )
    op.create_unique_constraint(
        "uq_csv_review_resolution_runs_identity",
        "csv_review_resolution_runs",
        ["id", "session_id", "owner_user_id"],
    )
    op.create_table(
        "csv_review_resolution_rows",
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("row_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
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
        sa.CheckConstraint(
            "status IN ('queued', 'working', 'ready', 'needs_user', 'failed', "
            "'accepted', 'stale', 'unprocessed')",
            name="ck_csv_review_resolution_rows_status",
        ),
        sa.ForeignKeyConstraint(
            ["run_id", "session_id", "owner_user_id"],
            [
                "csv_review_resolution_runs.id",
                "csv_review_resolution_runs.session_id",
                "csv_review_resolution_runs.owner_user_id",
            ],
            name="fk_csv_review_resolution_rows_run_identity",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["row_id", "session_id"],
            ["csv_import_rows.id", "csv_import_rows.session_id"],
            name="fk_csv_review_resolution_rows_row_identity",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("run_id", "row_id"),
        sa.UniqueConstraint(
            "run_id",
            "position",
            name="uq_csv_review_resolution_rows_run_position",
        ),
    )
    op.create_index(
        "ix_csv_review_resolution_rows_session_row_created",
        "csv_review_resolution_rows",
        ["session_id", "row_id", "created_at"],
    )
    op.create_index(
        "ix_csv_review_resolution_rows_run_status",
        "csv_review_resolution_rows",
        ["run_id", "status"],
    )
    op.create_index(
        "ix_csv_review_resolution_rows_row_id",
        "csv_review_resolution_rows",
        ["row_id"],
    )
    op.create_index(
        "ix_csv_review_resolution_rows_owner_user_id",
        "csv_review_resolution_rows",
        ["owner_user_id"],
    )
    op.execute("ALTER TABLE csv_review_resolution_rows ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY csv_review_resolution_rows_owner_all
        ON csv_review_resolution_rows
        FOR ALL
        USING (owner_user_id = current_app_user_id())
        WITH CHECK (owner_user_id = current_app_user_id())
        """
    )

    op.execute(
        """
        INSERT INTO csv_review_resolution_rows (
            run_id, row_id, session_id, owner_user_id, position, status,
            created_at, updated_at
        )
        SELECT run.id,
               selected.value::uuid,
               run.session_id,
               run.owner_user_id,
               selected.ordinality - 1,
               CASE
                   WHEN run.row_statuses ->> selected.value IN (
                       'queued', 'working', 'ready', 'needs_user', 'failed',
                       'accepted', 'stale', 'unprocessed'
                   ) THEN run.row_statuses ->> selected.value
                   ELSE 'unprocessed'
               END,
               run.created_at,
               run.updated_at
        FROM csv_review_resolution_runs AS run
        CROSS JOIN LATERAL jsonb_array_elements_text(run.selected_row_ids)
            WITH ORDINALITY AS selected(value, ordinality)
        """
    )

    op.add_column(
        "csv_import_rows",
        sa.Column(
            "review_complete",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "csv_import_rows",
        sa.Column(
            "review_transaction_type",
            sa.String(length=32),
            nullable=False,
            server_default="expense",
        ),
    )
    op.add_column(
        "csv_import_rows",
        sa.Column("ai_resolution_run_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "csv_import_rows",
        sa.Column("ai_resolution_status", sa.String(length=32), nullable=True),
    )
    op.create_foreign_key(
        "fk_csv_import_rows_ai_resolution_run_id",
        "csv_import_rows",
        "csv_review_resolution_runs",
        ["ai_resolution_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        UPDATE csv_import_rows AS row
        SET ai_resolution_run_id = current.run_id,
            ai_resolution_status = current.status
        FROM (
            SELECT DISTINCT ON (session_id, row_id)
                   session_id, row_id, run_id, status
            FROM csv_review_resolution_rows
            ORDER BY session_id, row_id, created_at DESC, run_id DESC
        ) AS current
        WHERE row.session_id = current.session_id
          AND row.id = current.row_id
        """
    )
    _backfill_review_query_projection()
    op.alter_column(
        "csv_import_rows",
        "review_complete",
        server_default=None,
    )
    op.alter_column(
        "csv_import_rows",
        "review_transaction_type",
        server_default=None,
    )
    op.create_check_constraint(
        "ck_csv_import_rows_ai_resolution_status",
        "csv_import_rows",
        "ai_resolution_status IS NULL OR ai_resolution_status IN "
        "('queued', 'working', 'ready', 'needs_user', 'failed', 'accepted', "
        "'stale', 'unprocessed')",
    )
    op.create_index(
        "ix_csv_import_rows_session_review",
        "csv_import_rows",
        ["session_id", "review_complete", "row_number"],
    )
    op.create_index(
        "ix_csv_import_rows_attention_incomplete",
        "csv_import_rows",
        ["session_id", "row_number"],
        postgresql_where=sa.text(
            "review_complete = false AND transaction_id IS NULL "
            "AND decision <> 'exclude'"
        ),
    )
    op.create_index(
        "ix_csv_import_rows_session_type",
        "csv_import_rows",
        ["session_id", "review_transaction_type"],
    )
    op.create_index(
        "ix_csv_import_rows_session_resolution",
        "csv_import_rows",
        ["session_id", "ai_resolution_status", "row_number"],
    )
    op.create_index(
        "ix_csv_import_rows_ai_resolution_run_id",
        "csv_import_rows",
        ["ai_resolution_run_id"],
    )

    op.drop_column("csv_review_resolution_runs", "row_statuses")
    op.drop_column("csv_review_resolution_runs", "selected_row_ids")


def downgrade() -> None:
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column(
            "selected_row_ids",
            postgresql.JSONB(),
            nullable=False,
            server_default="[]",
        ),
    )
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column(
            "row_statuses",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
    )
    op.execute(
        """
        UPDATE csv_review_resolution_runs AS run
        SET selected_row_ids = projection.selected_row_ids,
            row_statuses = projection.row_statuses
        FROM (
            SELECT run_id,
                   jsonb_agg(row_id::text ORDER BY position) AS selected_row_ids,
                   jsonb_object_agg(row_id::text, status) AS row_statuses
            FROM csv_review_resolution_rows
            GROUP BY run_id
        ) AS projection
        WHERE run.id = projection.run_id
        """
    )
    op.drop_index("ix_csv_import_rows_ai_resolution_run_id", "csv_import_rows")
    op.drop_index("ix_csv_import_rows_session_resolution", "csv_import_rows")
    op.drop_index("ix_csv_import_rows_session_type", "csv_import_rows")
    op.drop_index("ix_csv_import_rows_attention_incomplete", "csv_import_rows")
    op.drop_index("ix_csv_import_rows_session_review", "csv_import_rows")
    op.drop_constraint(
        "fk_csv_import_rows_ai_resolution_run_id",
        "csv_import_rows",
        type_="foreignkey",
    )
    op.drop_constraint(
        "ck_csv_import_rows_ai_resolution_status",
        "csv_import_rows",
        type_="check",
    )
    op.drop_column("csv_import_rows", "ai_resolution_status")
    op.drop_column("csv_import_rows", "ai_resolution_run_id")
    op.drop_column("csv_import_rows", "review_transaction_type")
    op.drop_column("csv_import_rows", "review_complete")
    op.drop_table("csv_review_resolution_rows")
    op.drop_constraint(
        "uq_csv_review_resolution_runs_identity",
        "csv_review_resolution_runs",
        type_="unique",
    )
    op.drop_constraint(
        "uq_csv_import_rows_id_session",
        "csv_import_rows",
        type_="unique",
    )
