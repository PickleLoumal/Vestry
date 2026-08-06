"""Reconcile rows orphaned by the destructive 0082 upgrade.

Revision ID: 20260805_0083
Revises: 20260804_0082
Create Date: 2026-08-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260805_0083"
down_revision: str | None = "20260804_0082"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RETIRED_CONTRACT_ERROR = (
    "This resolution used the retired review proposal contract; run it again."
)


def upgrade() -> None:
    connection = op.get_bind()
    orphaned_runs = connection.execute(
        sa.text(
            """
            SELECT run.id
            FROM csv_review_resolution_runs AS run
            WHERE run.error = :retired_error
               OR (
                    run.status = 'ready'
                    AND NOT EXISTS (
                        SELECT 1
                        FROM csv_review_resolution_items AS item
                        WHERE item.run_id = run.id
                    )
               )
            """
        ),
        {"retired_error": _RETIRED_CONTRACT_ERROR},
    ).scalars()
    run_ids = list(orphaned_runs)
    if not run_ids:
        return

    connection.execute(
        sa.text(
            """
            UPDATE csv_import_rows
            SET ai_resolution_status = 'unprocessed',
                ai_resolution_run_id = NULL
            WHERE ai_resolution_run_id = ANY(:run_ids)
              AND transaction_id IS NULL
            """
        ),
        {"run_ids": run_ids},
    )
    connection.execute(
        sa.text(
            """
            UPDATE csv_review_resolution_rows
            SET status = 'failed',
                updated_at = now()
            WHERE run_id = ANY(:run_ids)
            """
        ),
        {"run_ids": run_ids},
    )
    connection.execute(
        sa.text(
            """
            UPDATE csv_review_resolution_runs
            SET status = 'failed',
                stage = 'failed',
                error = CASE
                    WHEN error = :retired_error THEN error
                    ELSE 'The run has no persisted Review outcomes.'
                END,
                resolution_status_counts = COALESCE(
                    (
                        SELECT jsonb_object_agg(summary.status, summary.total)
                        FROM (
                            SELECT status, count(*) AS total
                            FROM csv_review_resolution_rows
                            WHERE run_id = csv_review_resolution_runs.id
                            GROUP BY status
                        ) AS summary
                    ),
                    '{}'::jsonb
                ),
                updated_at = now()
            WHERE id = ANY(:run_ids)
            """
        ),
        {"run_ids": run_ids, "retired_error": _RETIRED_CONTRACT_ERROR},
    )


def downgrade() -> None:
    raise RuntimeError("Orphaned CSV Review outcomes cannot be reconstructed")
