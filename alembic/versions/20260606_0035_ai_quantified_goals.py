"""Add AI-quantified goals.

Revision ID: 20260606_0035
Revises: 20260531_0034
Create Date: 2026-06-06
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260606_0035"
down_revision = "20260531_0034"
branch_labels = None
depends_on = None


def _enable_all_policy(table: str, predicate: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
    op.execute(
        f"""
        CREATE POLICY {table}_owner_all
        ON {table}
        FOR ALL
        USING ({predicate})
        WITH CHECK ({predicate})
        """
    )


def upgrade() -> None:
    op.create_table("goals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("template_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="draft", nullable=False),
        sa.Column(
            "priority",
            sa.String(length=32),
            server_default="standard",
            nullable=False,
        ),
        sa.Column("scope_type", sa.String(length=32), server_default="ledger", nullable=False),
        sa.Column("scope_ref_id", sa.String(length=128), nullable=True),
        sa.Column("scope_value", sa.String(length=255), nullable=True),
        sa.Column("primary_metric", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "guardrails",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("linked_piggy_bank_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'paused', 'completed', 'archived')",
            name="ck_goals_status_valid",
        ),
        sa.CheckConstraint(
            "priority IN ('critical', 'standard', 'aspirational')",
            name="ck_goals_priority_valid",
        ),
        sa.CheckConstraint(
            "scope_type IN ('ledger', 'account', 'category', 'tag', 'piggy_bank')",
            name="ck_goals_scope_type_valid",
        ),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["linked_piggy_bank_id"],
            ["piggy_banks.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_goals_ledger_id", "goals", ["ledger_id"], unique=False)
    op.create_index("ix_goals_template_id", "goals", ["template_id"], unique=False)
    op.create_index("ix_goals_status", "goals", ["status"], unique=False)
    op.create_index("ix_goals_priority", "goals", ["priority"], unique=False)
    op.create_index(
        "ix_goals_linked_piggy_bank_id",
        "goals",
        ["linked_piggy_bank_id"],
        unique=False,
    )
    op.create_index(
        "ix_goals_ledger_status_priority",
        "goals",
        ["ledger_id", "status", "priority"],
        unique=False,
    )

    op.create_table("goal_evaluation_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("goal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "evaluated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "primary_metric_value",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "guardrail_values",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("health_score", sa.Numeric(5, 2), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column(
            "blockers",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "quant_meta",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["goal_id"], ["goals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_goal_evaluation_snapshots_goal_id",
        "goal_evaluation_snapshots",
        ["goal_id"],
        unique=False,
    )
    op.create_index(
        "ix_goal_evaluation_snapshots_ledger_id",
        "goal_evaluation_snapshots",
        ["ledger_id"],
        unique=False,
    )
    op.create_index(
        "ix_goal_evaluation_snapshots_goal_evaluated",
        "goal_evaluation_snapshots",
        ["goal_id", "evaluated_at"],
        unique=False,
    )

    _enable_all_policy("goals", "current_user_owns_ledger(ledger_id)")
    _enable_all_policy(
        "goal_evaluation_snapshots",
        "current_user_owns_ledger(ledger_id)",
    )


def downgrade() -> None:
    op.execute(
        "DROP POLICY IF EXISTS goal_evaluation_snapshots_owner_all "
        "ON goal_evaluation_snapshots"
    )
    op.execute("ALTER TABLE goal_evaluation_snapshots DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS goals_owner_all ON goals")
    op.execute("ALTER TABLE goals DISABLE ROW LEVEL SECURITY")

    op.drop_index(
        "ix_goal_evaluation_snapshots_goal_evaluated",
        table_name="goal_evaluation_snapshots",
    )
    op.drop_index(
        "ix_goal_evaluation_snapshots_ledger_id",
        table_name="goal_evaluation_snapshots",
    )
    op.drop_index(
        "ix_goal_evaluation_snapshots_goal_id",
        table_name="goal_evaluation_snapshots",
    )
    op.drop_table("goal_evaluation_snapshots")

    op.drop_index("ix_goals_ledger_status_priority", table_name="goals")
    op.drop_index("ix_goals_linked_piggy_bank_id", table_name="goals")
    op.drop_index("ix_goals_priority", table_name="goals")
    op.drop_index("ix_goals_status", table_name="goals")
    op.drop_index("ix_goals_template_id", table_name="goals")
    op.drop_index("ix_goals_ledger_id", table_name="goals")
    op.drop_table("goals")
