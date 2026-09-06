"""Remove redundant subscription billing-day fields.

Revision ID: 20260903_0095
Revises: 20260903_0094
Create Date: 2026-09-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260903_0095"
down_revision: str | None = "20260903_0094"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_subscription_schedule_revision_day_shape",
        "subscription_schedule_revisions",
        type_="check",
    )
    op.drop_constraint(
        "ck_subscription_schedule_revision_rule_shape",
        "subscription_schedule_revisions",
        type_="check",
    )
    op.drop_column("subscription_schedule_revisions", "day_mode")
    op.drop_column("subscription_schedule_revisions", "day_of_month")
    op.create_check_constraint(
        "ck_subscription_schedule_revision_rule_shape",
        "subscription_schedule_revisions",
        "(frequency = 'weekly' AND weekday BETWEEN 0 AND 6 "
        "AND month_of_year IS NULL AND quarter_phase_month IS NULL) OR "
        "(frequency = 'monthly' AND weekday IS NULL "
        "AND month_of_year IS NULL AND quarter_phase_month IS NULL) OR "
        "(frequency = 'quarterly' AND weekday IS NULL "
        "AND month_of_year IS NULL AND quarter_phase_month BETWEEN 1 AND 3) OR "
        "(frequency = 'yearly' AND weekday IS NULL "
        "AND month_of_year BETWEEN 1 AND 12 AND quarter_phase_month IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_subscription_schedule_revision_rule_shape",
        "subscription_schedule_revisions",
        type_="check",
    )
    op.add_column(
        "subscription_schedule_revisions",
        sa.Column("day_mode", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "subscription_schedule_revisions",
        sa.Column("day_of_month", sa.Integer(), nullable=True),
    )
    op.execute(
        """
        UPDATE subscription_schedule_revisions
        SET day_mode = 'day_of_month',
            day_of_month = EXTRACT(DAY FROM effective_from)::integer
        WHERE frequency <> 'weekly'
        """
    )
    op.create_check_constraint(
        "ck_subscription_schedule_revision_rule_shape",
        "subscription_schedule_revisions",
        "(frequency = 'weekly' AND weekday BETWEEN 0 AND 6 "
        "AND day_mode IS NULL AND day_of_month IS NULL "
        "AND month_of_year IS NULL AND quarter_phase_month IS NULL) OR "
        "(frequency = 'monthly' AND weekday IS NULL "
        "AND day_mode IN ('day_of_month', 'end_of_month') "
        "AND month_of_year IS NULL AND quarter_phase_month IS NULL) OR "
        "(frequency = 'quarterly' AND weekday IS NULL "
        "AND day_mode IN ('day_of_month', 'end_of_month') "
        "AND month_of_year IS NULL AND quarter_phase_month BETWEEN 1 AND 3) OR "
        "(frequency = 'yearly' AND weekday IS NULL "
        "AND day_mode IN ('day_of_month', 'end_of_month') "
        "AND month_of_year BETWEEN 1 AND 12 AND quarter_phase_month IS NULL)",
    )
    op.create_check_constraint(
        "ck_subscription_schedule_revision_day_shape",
        "subscription_schedule_revisions",
        "(day_mode = 'day_of_month' AND day_of_month BETWEEN 1 AND 31) OR "
        "(day_mode = 'end_of_month' AND day_of_month IS NULL) OR "
        "(frequency = 'weekly' AND day_mode IS NULL AND day_of_month IS NULL)",
    )
