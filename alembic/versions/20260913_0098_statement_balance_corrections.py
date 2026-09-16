"""Keep signed balance corrections separate from statement cash and spending."""

import sqlalchemy as sa

from alembic import op

revision = "20260913_0098"
down_revision = "20260909_0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "credit_card_statements",
        sa.Column(
            "balance_correction_amount",
            sa.Numeric(24, 4),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    op.drop_column("credit_card_statements", "balance_correction_amount")
