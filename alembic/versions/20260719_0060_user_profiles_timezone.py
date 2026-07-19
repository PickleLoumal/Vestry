"""Add user_profiles.timezone for calendar business day.

Revision ID: 20260719_0060
Revises: 20260719_0059
Create Date: 2026-07-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260719_0060"
down_revision: str | None = "20260719_0059"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_profiles",
        sa.Column(
            "timezone",
            sa.Text(),
            nullable=False,
            server_default="Asia/Hong_Kong",
        ),
    )
    op.execute(
        "UPDATE user_profiles SET timezone = 'Asia/Hong_Kong' "
        "WHERE timezone IS NULL OR BTRIM(timezone) = ''"
    )


def downgrade() -> None:
    op.drop_column("user_profiles", "timezone")
