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


def _column_names(inspector: sa.Inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table_name in ("user_profiles", "app_users"):
        if table_name not in inspector.get_table_names():
            continue
        if "timezone" not in _column_names(inspector, table_name):
            op.add_column(
                table_name,
                sa.Column(
                    "timezone",
                    sa.Text(),
                    nullable=False,
                    server_default="Asia/Hong_Kong",
                ),
            )
        op.execute(
            f"UPDATE {table_name} SET timezone = 'Asia/Hong_Kong' "
            "WHERE timezone IS NULL OR BTRIM(timezone) = ''"
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table_name in ("app_users", "user_profiles"):
        if (
            table_name in inspector.get_table_names()
            and "timezone" in _column_names(inspector, table_name)
        ):
            op.drop_column(table_name, "timezone")
