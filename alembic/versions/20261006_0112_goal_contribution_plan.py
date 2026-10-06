"""Persist monthly contribution intent on the immutable Goal funding rule."""

import sqlalchemy as sa

from alembic import op

revision = "20261006_0112"
down_revision = "20261006_0111"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "goal_funding_rules", sa.Column("start_date", sa.Date(), nullable=True)
    )
    op.add_column(
        "goal_funding_rules", sa.Column("target_date", sa.Date(), nullable=True)
    )
    op.add_column(
        "goal_funding_rules",
        sa.Column("monthly_contribution", sa.Numeric(24, 4), nullable=True),
    )
    op.create_check_constraint(
        "ck_goal_funding_rules_contribution_plan",
        "goal_funding_rules",
        "(start_date IS NULL AND target_date IS NULL "
        "AND monthly_contribution IS NULL) OR "
        "(start_date IS NOT NULL AND target_date IS NOT NULL "
        "AND monthly_contribution IS NOT NULL AND target_amount IS NOT NULL "
        "AND target_date > start_date AND monthly_contribution > 0)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_goal_funding_rules_contribution_plan", "goal_funding_rules", type_="check"
    )
    for column in ("monthly_contribution", "target_date", "start_date"):
        op.drop_column("goal_funding_rules", column)
