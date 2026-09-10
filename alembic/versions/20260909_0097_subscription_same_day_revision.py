"""Use subscription date as the sole recurrence anchor, preserving posted history.

The cutover bounds future generation; it never rewrites dates or amounts in the
journal. New subscriptions and user-requested date changes start on their chosen
date, including past dates. Only pre-cutover revisions receive this boundary.
"""

from alembic import op

revision = "20260909_0097"
down_revision = "20260907_0096"
branch_labels = None
depends_on = None


def upgrade() -> None:
    statements = """
        ALTER TABLE subscription_schedule_revisions
            DROP CONSTRAINT ck_subscription_schedule_revision_window,
            DROP CONSTRAINT ck_subscription_schedule_revision_rule_shape;
        ALTER TABLE subscription_schedule_revisions
            ADD COLUMN subscription_date date;
        UPDATE subscription_schedule_revisions
        SET subscription_date = effective_from,
            effective_from = GREATEST(
                effective_from, (CURRENT_TIMESTAMP AT TIME ZONE timezone)::date
            ),
            effective_until = CASE WHEN effective_until IS NULL THEN NULL ELSE
                GREATEST(
                    effective_until,
                    (CURRENT_TIMESTAMP AT TIME ZONE timezone)::date
                ) END;
        ALTER TABLE subscription_schedule_revisions
            ALTER COLUMN subscription_date SET NOT NULL,
            DROP COLUMN weekday,
            DROP COLUMN month_of_year,
            DROP COLUMN quarter_phase_month,
            DROP COLUMN IF EXISTS day_of_month,
            DROP COLUMN IF EXISTS day_mode,
            ADD CONSTRAINT ck_subscription_schedule_revision_window
                CHECK (effective_until IS NULL OR effective_until >= effective_from),
            ADD CONSTRAINT ck_subscription_schedule_revision_rule_shape
                CHECK (frequency IN ('weekly', 'monthly', 'quarterly', 'yearly'));
        UPDATE subscriptions SET version = version + 1;
    """
    for statement in statements.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    raise RuntimeError("Subscription date is canonical; downgrade is unsupported")
