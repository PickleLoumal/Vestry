"""Remove unused autopay settings and account-level minimum payment formulas."""

import sqlalchemy as sa

from alembic import op

revision = "20261005_0107"
down_revision = "20260928_0106"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("credit_card_profiles", "autopay_mode")
    op.drop_column("credit_card_profiles", "minimum_payment_rule")
    op.drop_column("credit_card_profiles", "minimum_payment_fixed_amount")


def downgrade() -> None:
    op.add_column(
        "credit_card_profiles", sa.Column("autopay_mode", sa.String(32), nullable=True)
    )
    op.add_column(
        "credit_card_profiles",
        sa.Column("minimum_payment_rule", sa.String(64), nullable=True),
    )
    op.add_column(
        "credit_card_profiles",
        sa.Column("minimum_payment_fixed_amount", sa.Numeric(24, 4), nullable=True),
    )
