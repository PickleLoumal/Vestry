"""Store category removal receipts for exact, atomic undo."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260925_0105"
down_revision = "20260922_0104"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "category_deletion_receipts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "ledger_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ledgers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("restored_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_category_deletion_receipts_ledger_id",
        "category_deletion_receipts",
        ["ledger_id"],
    )


def downgrade() -> None:
    op.drop_table("category_deletion_receipts")
