"""Retain original fields on each immutable transaction source record."""

import sqlalchemy as sa

from alembic import op

revision = "20261016_0123"
down_revision = "20261016_0122_vql"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "transaction_source_identities",
        sa.Column("source_data_json", sa.Text(), nullable=False, server_default="{}"),
    )


def downgrade():
    op.drop_column("transaction_source_identities", "source_data_json")
