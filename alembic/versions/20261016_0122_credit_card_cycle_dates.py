"""Persist concrete forward-effective credit-card cycle dates."""

import sqlalchemy as sa

from alembic import op

revision = "20261016_0122"
down_revision = "20261013_0121"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("cycle_start_date", "closing_date", "due_date"):
        op.add_column("credit_card_profiles", sa.Column(name, sa.Date(), nullable=True))
    op.create_check_constraint(
        "ck_credit_card_profile_cycle_dates",
        "credit_card_profiles",
        "(cycle_start_date IS NULL AND closing_date IS NULL AND due_date IS NULL) OR "
        "(cycle_start_date IS NOT NULL AND closing_date IS NOT NULL AND due_date IS NOT NULL "
        "AND cycle_start_date < closing_date AND closing_date < due_date)",
    )


def downgrade():
    op.drop_constraint("ck_credit_card_profile_cycle_dates", "credit_card_profiles")
    for name in ("due_date", "closing_date", "cycle_start_date"):
        op.drop_column("credit_card_profiles", name)
