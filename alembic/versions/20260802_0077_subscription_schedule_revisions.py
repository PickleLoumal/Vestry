"""Replace mutable subscription anchors with revisioned schedules.

Revision ID: 20260802_0077
Revises: 20260730_0076
Create Date: 2026-08-02
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260802_0077"
down_revision = "20260730_0076"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "subscriptions",
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "subscriptions",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    op.create_table(
        "subscription_schedule_revisions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("subscription_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("frequency", sa.String(length=16), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=True),
        sa.Column("day_mode", sa.String(length=16), nullable=True),
        sa.Column("day_of_month", sa.Integer(), nullable=True),
        sa.Column("month_of_year", sa.Integer(), nullable=True),
        sa.Column("quarter_phase_month", sa.Integer(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_until", sa.Date(), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "effective_until IS NULL OR effective_until > effective_from",
            name="ck_subscription_schedule_revision_window",
        ),
        sa.CheckConstraint(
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
            name="ck_subscription_schedule_revision_rule_shape",
        ),
        sa.CheckConstraint(
            "(day_mode = 'day_of_month' AND day_of_month BETWEEN 1 AND 31) OR "
            "(day_mode = 'end_of_month' AND day_of_month IS NULL) OR "
            "(frequency = 'weekly' AND day_mode IS NULL AND day_of_month IS NULL)",
            name="ck_subscription_schedule_revision_day_shape",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["subscriptions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_subscription_schedule_revisions_subscription_id",
        "subscription_schedule_revisions",
        ["subscription_id"],
    )
    op.create_index(
        "uq_subscription_schedule_open_revision",
        "subscription_schedule_revisions",
        ["subscription_id"],
        unique=True,
        postgresql_where=sa.text("effective_until IS NULL"),
    )

    op.execute(
        """
        WITH legacy_refs AS (
            SELECT s.id AS subscription_id, right(t.external_ref, 10)::date AS due_date
            FROM subscriptions s
            JOIN transactions t ON t.ledger_id = s.ledger_id
            WHERE t.external_ref ~
                ('^subscription:' || s.id::text || ':[0-9]{4}-[0-9]{2}-[0-9]{2}$')
            UNION
            SELECT s.id, right(j.external_ref, 10)::date
            FROM subscriptions s
            JOIN journal_entries j ON j.ledger_id = s.ledger_id
            WHERE j.external_ref ~
                ('^subscription:' || s.id::text || ':[0-9]{4}-[0-9]{2}-[0-9]{2}$')
        ),
        legacy_due_dates AS (
            SELECT
                subscription_id,
                MIN(due_date) AS first_due_date
            FROM legacy_refs
            GROUP BY subscription_id
        ),
        anchor_changes AS (
            SELECT
                s.id AS subscription_id,
                s.frequency,
                (r.details #>> '{current_subscription,billing_anchor_date}')::date
                    AS before_anchor,
                (r.payload #>> '{patch,billing_anchor_date}')::date AS after_anchor,
                (g.executed_at AT TIME ZONE 'Asia/Hong_Kong')::date AS event_date,
                g.executed_at
            FROM subscriptions s
            JOIN proposal_revisions r
              ON r.payload #>> '{subscription_id}' = s.id::text
            JOIN proposal_items i ON i.current_revision_id = r.revision_id
            JOIN proposal_groups g ON g.group_id = i.group_id
            WHERE i.action_type = 'update_subscription'
              AND i.execution_result IS NOT NULL
              AND r.payload #>> '{patch,billing_anchor_date}' IS NOT NULL
              AND r.details #>> '{current_subscription,billing_anchor_date}' IS NOT NULL
        ),
        initial_events AS (
            SELECT
                s.id AS subscription_id,
                s.frequency,
                LEAST(
                    (s.created_at AT TIME ZONE 'Asia/Hong_Kong')::date,
                    COALESCE(
                        d.first_due_date,
                        (s.created_at AT TIME ZONE 'Asia/Hong_Kong')::date
                    )
                ) AS event_date,
                COALESCE(
                    (
                        SELECT c.before_anchor
                        FROM anchor_changes c
                        WHERE c.subscription_id = s.id
                        ORDER BY c.event_date, c.executed_at
                        LIMIT 1
                    ),
                    s.billing_anchor_date
                ) AS rule_anchor,
                0 AS priority,
                s.created_at AS event_timestamp
            FROM subscriptions s
            LEFT JOIN legacy_due_dates d ON d.subscription_id = s.id
        ),
        change_events AS (
            SELECT
                subscription_id,
                frequency,
                event_date,
                after_anchor AS rule_anchor,
                1 AS priority,
                executed_at AS event_timestamp
            FROM anchor_changes
        ),
        deduplicated_events AS (
            SELECT DISTINCT ON (subscription_id, event_date)
                subscription_id,
                frequency,
                event_date,
                rule_anchor
            FROM (
                SELECT * FROM initial_events
                UNION ALL
                SELECT * FROM change_events
            ) events
            ORDER BY subscription_id, event_date, priority DESC, event_timestamp DESC
        ),
        schedule_windows AS (
            SELECT
                subscription_id,
                frequency,
                rule_anchor,
                event_date AS effective_from,
                LEAD(event_date) OVER (
                    PARTITION BY subscription_id ORDER BY event_date
                ) AS effective_until
            FROM deduplicated_events
        )
        INSERT INTO subscription_schedule_revisions (
            subscription_id,
            frequency,
            weekday,
            day_mode,
            day_of_month,
            month_of_year,
            quarter_phase_month,
            effective_from,
            effective_until,
            timezone
        )
        SELECT
            subscription_id,
            frequency,
            CASE WHEN frequency = 'weekly'
                THEN EXTRACT(ISODOW FROM rule_anchor)::integer - 1
            END,
            CASE WHEN frequency <> 'weekly' THEN 'day_of_month' END,
            CASE WHEN frequency <> 'weekly'
                THEN EXTRACT(DAY FROM rule_anchor)::integer
            END,
            CASE WHEN frequency = 'yearly'
                THEN EXTRACT(MONTH FROM rule_anchor)::integer
            END,
            CASE WHEN frequency = 'quarterly'
                THEN ((EXTRACT(MONTH FROM rule_anchor)::integer - 1) % 3) + 1
            END,
            effective_from,
            effective_until,
            'Asia/Hong_Kong'
        FROM schedule_windows
        """
    )

    op.create_table(
        "subscription_occurrence_bindings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("subscription_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "schedule_revision_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("occurrence_key", sa.String(length=255), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["schedule_revision_id"],
            ["subscription_schedule_revisions.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["subscriptions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"], ["transactions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("occurrence_key"),
        sa.UniqueConstraint(
            "schedule_revision_id",
            "due_date",
            name="uq_subscription_occurrence_revision_due",
        ),
        sa.UniqueConstraint(
            "transaction_id", name="uq_subscription_occurrence_transaction"
        ),
    )
    op.create_index(
        "ix_subscription_occurrence_bindings_subscription_id",
        "subscription_occurrence_bindings",
        ["subscription_id"],
    )
    op.create_index(
        "ix_subscription_occurrence_bindings_schedule_revision_id",
        "subscription_occurrence_bindings",
        ["schedule_revision_id"],
    )
    op.create_index(
        "ix_subscription_occurrence_bindings_due_date",
        "subscription_occurrence_bindings",
        ["due_date"],
    )

    op.create_table(
        "subscription_pauses",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("subscription_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("paused_from", sa.Date(), nullable=False),
        sa.Column("resumed_on", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resumed_on IS NULL OR resumed_on >= paused_from",
            name="ck_subscription_pause_window",
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["subscriptions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_subscription_pauses_subscription_id",
        "subscription_pauses",
        ["subscription_id"],
    )
    op.create_index(
        "uq_subscription_open_pause",
        "subscription_pauses",
        ["subscription_id"],
        unique=True,
        postgresql_where=sa.text("resumed_on IS NULL"),
    )

    op.execute(
        """
        INSERT INTO subscription_pauses (subscription_id, paused_from)
        SELECT id, CURRENT_DATE
        FROM subscriptions
        WHERE active IS FALSE
        """
    )

    op.execute(
        """
        WITH legacy_refs AS (
            SELECT
                s.id AS subscription_id,
                r.id AS revision_id,
                t.id AS transaction_id,
                substring(t.external_ref FROM 51 FOR 10)::date AS due_date
            FROM subscriptions s
            JOIN transactions t
              ON t.ledger_id = s.ledger_id
             AND t.external_ref LIKE 'subscription:' || s.id::text || ':%'
            JOIN subscription_schedule_revisions r
              ON r.subscription_id = s.id
             AND substring(t.external_ref FROM 51 FOR 10)::date >= r.effective_from
             AND (
                 r.effective_until IS NULL
                 OR substring(t.external_ref FROM 51 FOR 10)::date < r.effective_until
             )
            WHERE t.external_ref ~ ('^subscription:' || s.id::text || ':[0-9]{4}-[0-9]{2}-[0-9]{2}$')
            UNION
            SELECT
                s.id,
                r.id,
                t.id,
                substring(j.external_ref FROM 51 FOR 10)::date
            FROM subscriptions s
            JOIN journal_entries j
              ON j.ledger_id = s.ledger_id
             AND j.external_ref LIKE 'subscription:' || s.id::text || ':%'
            JOIN transactions t ON t.journal_entry_id = j.id
            JOIN subscription_schedule_revisions r
              ON r.subscription_id = s.id
             AND substring(j.external_ref FROM 51 FOR 10)::date >= r.effective_from
             AND (
                 r.effective_until IS NULL
                 OR substring(j.external_ref FROM 51 FOR 10)::date < r.effective_until
             )
            WHERE j.external_ref ~ ('^subscription:' || s.id::text || ':[0-9]{4}-[0-9]{2}-[0-9]{2}$')
        )
        INSERT INTO subscription_occurrence_bindings (
            subscription_id,
            schedule_revision_id,
            occurrence_key,
            due_date,
            transaction_id
        )
        SELECT
            subscription_id,
            revision_id,
            'subscription:' || subscription_id::text || ':' || revision_id::text || ':' || due_date::text,
            due_date,
            transaction_id
        FROM legacy_refs
        ON CONFLICT DO NOTHING
        """
    )

    op.drop_column("subscriptions", "billing_anchor_date")
    op.drop_column("subscriptions", "frequency")
    op.drop_column("subscriptions", "active")


def downgrade() -> None:
    raise RuntimeError("subscription schedule revision migration is irreversible")
