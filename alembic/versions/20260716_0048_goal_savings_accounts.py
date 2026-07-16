"""Replace Piggy Banks with account-backed savings Goals.

Revision ID: 20260716_0048
Revises: 20260713_0047
Create Date: 2026-07-16
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260716_0048"
down_revision = "20260713_0047"
branch_labels = None
depends_on = None


def _enable_all_policy(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
    op.execute(
        f"""
        CREATE POLICY {table}_owner_all
        ON {table}
        FOR ALL
        USING (current_user_owns_ledger(ledger_id))
        WITH CHECK (current_user_owns_ledger(ledger_id))
        """
    )


def upgrade() -> None:
    # The product decision is an intentional hard cut: Piggy data is not
    # converted into ledger assets because its stored amount was not a posted
    # account balance. Piggy-scoped quantified rows therefore leave with it.
    op.execute(
        "DELETE FROM goals "
        "WHERE scope_type = 'piggy_bank' OR linked_piggy_bank_id IS NOT NULL"
    )

    op.drop_index("ix_goals_linked_piggy_bank_id", table_name="goals")
    op.drop_constraint(
        "goals_linked_piggy_bank_id_fkey",
        "goals",
        type_="foreignkey",
    )
    op.drop_column("goals", "linked_piggy_bank_id")

    op.drop_constraint("ck_goals_scope_type_valid", "goals", type_="check")
    op.create_check_constraint(
        "ck_goals_scope_type_valid",
        "goals",
        "scope_type IN ('ledger', 'account', 'category', 'tag')",
    )
    op.add_column(
        "goals",
        sa.Column(
            "kind",
            sa.String(length=32),
            nullable=False,
            server_default="quantified",
        ),
    )
    op.create_check_constraint(
        "ck_goals_kind_valid",
        "goals",
        "kind IN ('quantified', 'savings')",
    )
    op.create_index("ix_goals_kind", "goals", ["kind"], unique=False)

    op.create_table(
        "goal_savings_profiles",
        sa.Column("goal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "funding_account_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("funding_mode", sa.String(length=32), nullable=False),
        sa.Column("target_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "active_binding",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "funding_mode IN ('existing', 'virtual')",
            name="ck_goal_savings_profiles_funding_mode_valid",
        ),
        sa.CheckConstraint(
            "target_amount IS NULL OR target_amount > 0",
            name="ck_goal_savings_profiles_target_positive",
        ),
        sa.ForeignKeyConstraint(["goal_id"], ["goals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["funding_account_id"],
            ["accounts.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("goal_id"),
    )
    op.create_index(
        "ix_goal_savings_profiles_ledger_id",
        "goal_savings_profiles",
        ["ledger_id"],
    )
    op.create_index(
        "ix_goal_savings_profiles_funding_account_id",
        "goal_savings_profiles",
        ["funding_account_id"],
    )
    op.create_index(
        "ux_goal_savings_profiles_active_account",
        "goal_savings_profiles",
        ["funding_account_id"],
        unique=True,
        postgresql_where=sa.text("active_binding = true"),
    )

    op.create_table(
        "goal_funding_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("goal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "source_account_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("source_account_name", sa.String(length=255), nullable=False),
        sa.Column(
            "contributed_amount",
            sa.Numeric(18, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "outstanding_amount",
            sa.Numeric(18, 2),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "contributed_amount >= 0 AND outstanding_amount >= 0",
            name="ck_goal_funding_sources_amounts_non_negative",
        ),
        sa.ForeignKeyConstraint(["goal_id"], ["goals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_account_id"],
            ["accounts.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "goal_id",
            "source_account_id",
            name="uq_goal_funding_sources_goal_account",
        ),
    )
    op.create_index(
        "ix_goal_funding_sources_ledger_id",
        "goal_funding_sources",
        ["ledger_id"],
    )
    op.create_index(
        "ix_goal_funding_sources_goal_id",
        "goal_funding_sources",
        ["goal_id"],
    )
    op.create_index(
        "ix_goal_funding_sources_source_account_id",
        "goal_funding_sources",
        ["source_account_id"],
    )

    _enable_all_policy("goal_savings_profiles")
    _enable_all_policy("goal_funding_sources")

    op.execute("DROP TABLE piggy_bank_events CASCADE")
    op.execute("DROP TABLE piggy_bank_linked_accounts CASCADE")
    op.execute("DROP TABLE piggy_banks CASCADE")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_piggy_bank(uuid)")


def downgrade() -> None:
    # Piggy rows were deliberately discarded and cannot be reconstructed. Fail
    # before issuing any reverse DDL so a downgrade attempt cannot leave a
    # partially reverted schema outside transactional-DDL environments.
    raise RuntimeError(
        "Piggy Bank removal is data-destructive; restore a pre-migration backup "
        "instead of downgrading across 20260716_0048"
    )
