"""Remove arbitrary 512-character storage limits on filenames and diagnostics."""

import sqlalchemy as sa

from alembic import op

revision = "20261031_0123"
down_revision = "20261016_0122"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "csv_import_sessions", "filename", existing_type=sa.String(512), type_=sa.Text()
    )
    op.alter_column(
        "provider_usage_attempts",
        "last_error_message",
        existing_type=sa.String(512),
        type_=sa.Text(),
    )


def downgrade():
    op.alter_column(
        "provider_usage_attempts",
        "last_error_message",
        existing_type=sa.Text(),
        type_=sa.String(512),
    )
    op.alter_column(
        "csv_import_sessions", "filename", existing_type=sa.Text(), type_=sa.String(512)
    )
