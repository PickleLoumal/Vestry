"""Add an idempotent identity for CSV review resolution runs.

Revision ID: 20260804_0081
Revises: 20260804_0080
Create Date: 2026-08-04
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260804_0081"
down_revision: str | None = "20260804_0080"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _selection_hash(
    *,
    session_id: object,
    version: int,
    row_ids: list[str],
    provider: str,
    model: str,
) -> str:
    payload = {
        "session_id": str(session_id),
        "version": version,
        "row_ids": sorted(row_ids),
        "provider": provider,
        "model": model,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def upgrade() -> None:
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column("selection_hash", sa.String(length=64), nullable=True),
    )
    connection = op.get_bind()
    runs = connection.execute(
        sa.text(
            """
            SELECT run.id, run.session_id, run.base_session_version,
                   run.provider, run.model,
                   COALESCE(
                       array_agg(link.row_id::text ORDER BY link.position)
                           FILTER (WHERE link.row_id IS NOT NULL),
                       ARRAY[]::text[]
                   ) AS row_ids
            FROM csv_review_resolution_runs AS run
            LEFT JOIN csv_review_resolution_rows AS link ON link.run_id = run.id
            GROUP BY run.id
            """
        )
    ).mappings()
    update_hash = sa.text(
        "UPDATE csv_review_resolution_runs SET selection_hash = :selection_hash WHERE id = :run_id"
    )
    for run in runs:
        connection.execute(
            update_hash,
            {
                "run_id": run["id"],
                "selection_hash": _selection_hash(
                    session_id=run["session_id"],
                    version=int(run["base_session_version"]),
                    row_ids=list(run["row_ids"] or []),
                    provider=str(run["provider"] or ""),
                    model=str(run["model"] or ""),
                ),
            },
        )

    connection.execute(
        sa.text(
            """
            UPDATE csv_review_resolution_rows
            SET status = 'failed'
            WHERE run_id IN (
                SELECT id
                FROM csv_review_resolution_runs
                WHERE status IN ('queued', 'working') AND task_id IS NULL
            )
            """
        )
    )
    connection.execute(
        sa.text(
            """
            UPDATE csv_import_rows AS row
            SET ai_resolution_status = 'failed'
            FROM csv_review_resolution_runs AS run
            WHERE row.ai_resolution_run_id = run.id
              AND run.status IN ('queued', 'working')
              AND run.task_id IS NULL
            """
        )
    )
    connection.execute(
        sa.text(
            """
            UPDATE csv_review_resolution_runs
            SET status = 'failed',
                error = 'The prior resolution cannot be resumed because it has no task identity.'
            WHERE status IN ('queued', 'working') AND task_id IS NULL
            """
        )
    )

    duplicate_groups = connection.execute(
        sa.text(
            """
            SELECT session_id, owner_user_id, selection_hash,
                   array_agg(id ORDER BY created_at DESC, id DESC) AS run_ids
            FROM csv_review_resolution_runs
            WHERE status IN ('queued', 'working', 'ready')
            GROUP BY session_id, owner_user_id, selection_hash
            HAVING count(*) > 1
            """
        )
    ).mappings()
    for group in duplicate_groups:
        losing_ids = list(group["run_ids"] or [])[1:]
        if not losing_ids:
            continue
        connection.execute(
            sa.text(
                """
                UPDATE csv_review_resolution_runs
                SET status = 'failed',
                    error = 'Superseded by the canonical idempotent resolution run.'
                WHERE id = ANY(:run_ids)
                """
            ),
            {"run_ids": losing_ids},
        )
        connection.execute(
            sa.text(
                """
                UPDATE csv_import_rows
                SET ai_resolution_status = 'failed'
                WHERE ai_resolution_run_id = ANY(:run_ids)
                """
            ),
            {"run_ids": losing_ids},
        )
        connection.execute(
            sa.text(
                """
                UPDATE csv_review_resolution_rows
                SET status = 'failed'
                WHERE run_id = ANY(:run_ids)
                """
            ),
            {"run_ids": losing_ids},
        )

    op.alter_column(
        "csv_review_resolution_runs",
        "selection_hash",
        existing_type=sa.String(length=64),
        nullable=False,
    )
    op.create_index(
        "uq_csv_review_resolution_runs_active_selection",
        "csv_review_resolution_runs",
        ["session_id", "owner_user_id", "selection_hash"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'working', 'ready')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_csv_review_resolution_runs_active_selection",
        table_name="csv_review_resolution_runs",
    )
    op.drop_column("csv_review_resolution_runs", "selection_hash")
