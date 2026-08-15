"""Normalize Goal funding occurrences and balance inclusion.

Revision ID: 20260814_0091
Revises: 20260813_0090
Create Date: 2026-08-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260814_0091"
down_revision: str | None = "20260813_0090"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enable_owner_policy(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY {table}_owner_all ON {table}
        FOR ALL
        USING (
            EXISTS (
                SELECT 1 FROM ledgers
                WHERE ledgers.id = {table}.ledger_id
                  AND ledgers.owner_user_id = current_setting('app.current_user_id', true)
            )
        )
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM ledgers
                WHERE ledgers.id = {table}.ledger_id
                  AND ledgers.owner_user_id = current_setting('app.current_user_id', true)
            )
        )
        """
    )
    op.create_check_constraint(
        "ck_goal_funding_bindings_balance_inclusion_valid",
        "goal_funding_bindings",
        "funding_mode = 'existing' OR include_account_balance = false",
    )


def upgrade() -> None:
    op.add_column(
        "goal_funding_bindings",
        sa.Column(
            "include_account_balance",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.execute(
        "UPDATE goal_funding_bindings "
        "SET include_account_balance = false "
        "WHERE funding_mode = 'virtual'"
    )
    op.drop_constraint(
        "ck_goal_funding_binding_events_type_valid",
        "goal_funding_binding_events",
        type_="check",
    )
    op.create_check_constraint(
        "ck_goal_funding_binding_events_type_valid",
        "goal_funding_binding_events",
        "event_type IN ('bound', 'unbound', 'rebound', 'archived', "
        "'balance_inclusion_changed')",
    )
    op.drop_constraint(
        "ck_goal_command_receipts_kind_valid",
        "goal_command_receipts",
        type_="check",
    )
    op.create_check_constraint(
        "ck_goal_command_receipts_kind_valid",
        "goal_command_receipts",
        "command_kind IN ('create', 'definition_revision', "
        "'lifecycle_transition', 'funding_bind', 'funding_rebind', "
        "'funding_unbind', 'funding_balance_inclusion', 'funded_archive')",
    )

    op.create_table(
        "goal_funding_occurrence_bindings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("goal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("occurrence_key", sa.String(length=255), nullable=False),
        sa.Column("movement_kind", sa.String(length=32), nullable=False),
        sa.Column("binding_revision", sa.Integer(), nullable=False),
        sa.Column("transaction_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "movement_kind IN ('contribution', 'release', 'migration', 'return')",
            name="ck_goal_funding_occurrences_kind_valid",
        ),
        sa.CheckConstraint(
            "binding_revision > 0 AND btrim(occurrence_key) <> ''",
            name="ck_goal_funding_occurrences_identity_valid",
        ),
        sa.ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_funding_occurrences_goal_ledger",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_goal_funding_occurrences_transaction_ledger",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "goal_id",
            "occurrence_key",
            name="uq_goal_funding_occurrences_goal_key",
        ),
        sa.UniqueConstraint(
            "transaction_id",
            name="uq_goal_funding_occurrences_transaction",
        ),
    )
    op.create_index(
        "ix_goal_funding_occurrences_ledger_id",
        "goal_funding_occurrence_bindings",
        ["ledger_id"],
    )
    op.create_index(
        "ix_goal_funding_occurrences_goal_id",
        "goal_funding_occurrence_bindings",
        ["goal_id"],
    )
    op.create_index(
        "ix_goal_funding_occurrences_transaction_id",
        "goal_funding_occurrence_bindings",
        ["transaction_id"],
    )
    op.create_index(
        "ix_goal_funding_occurrences_goal_created",
        "goal_funding_occurrence_bindings",
        ["goal_id", "created_at"],
    )
    _enable_owner_policy("goal_funding_occurrence_bindings")


def downgrade() -> None:
    op.drop_table("goal_funding_occurrence_bindings")
    op.drop_constraint(
        "ck_goal_command_receipts_kind_valid",
        "goal_command_receipts",
        type_="check",
    )
    op.create_check_constraint(
        "ck_goal_command_receipts_kind_valid",
        "goal_command_receipts",
        "command_kind IN ('create', 'definition_revision', "
        "'lifecycle_transition', 'funding_bind', 'funding_rebind', "
        "'funding_unbind', 'funded_archive')",
    )
    op.drop_constraint(
        "ck_goal_funding_binding_events_type_valid",
        "goal_funding_binding_events",
        type_="check",
    )
    op.create_check_constraint(
        "ck_goal_funding_binding_events_type_valid",
        "goal_funding_binding_events",
        "event_type IN ('bound', 'unbound', 'rebound', 'archived')",
    )
    op.drop_constraint(
        "ck_goal_funding_bindings_balance_inclusion_valid",
        "goal_funding_bindings",
        type_="check",
    )
    op.drop_column("goal_funding_bindings", "include_account_balance")
