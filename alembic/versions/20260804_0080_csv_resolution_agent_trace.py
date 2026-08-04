"""Persist bounded CSV resolution-agent trajectories.

Revision ID: 20260804_0080
Revises: 20260804_0079
Create Date: 2026-08-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260804_0080"
down_revision: str | None = "20260804_0079"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column(
            "trajectory",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column("prompt_version", sa.String(length=128), nullable=True),
    )
    op.alter_column(
        "csv_review_resolution_runs",
        "trajectory",
        server_default=None,
    )


def downgrade() -> None:
    op.drop_column("csv_review_resolution_runs", "prompt_version")
    op.drop_column("csv_review_resolution_runs", "trajectory")
