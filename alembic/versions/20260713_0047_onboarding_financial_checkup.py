"""Add recoverable financial-checkup onboarding storage.

Revision ID: 20260713_0047
Revises: 20260713_0046
Create Date: 2026-07-13
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260713_0047"
down_revision = "20260713_0046"
branch_labels = None
depends_on = None


_NEW_STEPS = ("baseline", "profile", "accounts", "categories", "budget", "review")


def _pending_steps() -> str:
    return json.dumps(
        [
            {
                "step": step,
                "status": "pending",
                "draft": {},
                "version": 0,
                "confirmed_entity_ids": [],
            }
            for step in _NEW_STEPS
        ]
    )


def _owner_policies(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    for operation in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        policy = f"{table_name}_owner_{operation.lower()}"
        owner_check = "owner_user_id = current_setting('app.current_user_id', true)"
        if operation == "INSERT":
            clause = f"WITH CHECK ({owner_check})"
        elif operation == "UPDATE":
            clause = f"USING ({owner_check}) WITH CHECK ({owner_check})"
        else:
            clause = f"USING ({owner_check})"
        op.execute(f"CREATE POLICY {policy} ON {table_name} FOR {operation} {clause}")


def upgrade() -> None:
    bind = op.get_bind()
    schema = str(bind.execute(sa.text("SELECT current_schema()")).scalar_one())
    quoted_schema = bind.dialect.identifier_preparer.quote_schema(schema)

    op.drop_constraint(
        "ck_user_onboarding_current_step_valid",
        "user_onboarding",
        type_="check",
    )
    op.drop_constraint(
        "ck_user_onboarding_applying_step_valid",
        "user_onboarding",
        type_="check",
    )
    allowed = (
        "'baseline', 'profile', 'profile_goals', 'accounts', "
        "'categories', 'budget', 'review'"
    )
    op.create_check_constraint(
        "ck_user_onboarding_current_step_valid",
        "user_onboarding",
        f"current_step IS NULL OR current_step IN ({allowed})",
    )
    op.create_check_constraint(
        "ck_user_onboarding_applying_step_valid",
        "user_onboarding",
        f"applying_step IS NULL OR applying_step IN ({allowed})",
    )
    op.alter_column(
        "user_onboarding",
        "current_step",
        server_default="baseline",
    )
    op.alter_column(
        "user_onboarding",
        "steps",
        server_default=sa.text(f"'{_pending_steps()}'::jsonb"),
    )
    op.add_column(
        "user_onboarding",
        sa.Column(
            "completion_entity_ids_by_type",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "user_onboarding",
        sa.Column("initial_health_snapshot", postgresql.JSONB(), nullable=True),
    )

    # Only future rows use the new state machine. Existing rows, including every
    # completed legacy owner, are intentionally untouched.
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION initialize_user_profile_onboarding()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = {quoted_schema}, pg_temp
        AS $$
        BEGIN
            INSERT INTO user_onboarding (owner_user_id, status, current_step)
            VALUES (NEW.auth_user_id::text, 'not_started', 'baseline')
            ON CONFLICT (owner_user_id) DO NOTHING;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION initialize_app_user_onboarding()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = {quoted_schema}, pg_temp
        AS $$
        BEGIN
            INSERT INTO user_onboarding (owner_user_id, status, current_step)
            VALUES (NEW.id::text, 'not_started', 'baseline')
            ON CONFLICT (owner_user_id) DO NOTHING;
            RETURN NEW;
        END
        $$
        """
    )

    op.create_table(
        "user_financial_profiles",
        sa.Column("owner_user_id", sa.String(length=64), primary_key=True),
        sa.Column("preferred_name", sa.String(length=100), nullable=False),
        sa.Column("age_band", sa.String(length=16), nullable=False),
        sa.Column("employment_status", sa.String(length=32), nullable=False),
        sa.Column("risk_posture", sa.String(length=16), nullable=False),
        sa.Column("primary_financial_goal", sa.Text(), nullable=False),
        sa.Column("onboarding_idempotency_key", sa.String(length=255), nullable=False),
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
        sa.UniqueConstraint(
            "onboarding_idempotency_key",
            name="uq_financial_profile_onboarding_key",
        ),
    )
    op.create_table(
        "user_financial_baselines",
        sa.Column("owner_user_id", sa.String(length=64), primary_key=True),
        sa.Column("reporting_currency", sa.String(length=3), nullable=False),
        sa.Column(
            "average_monthly_take_home_income", sa.Numeric(18, 2), nullable=False
        ),
        sa.Column("average_monthly_all_in_expenses", sa.Numeric(18, 2), nullable=False),
        sa.Column("income_stability", sa.String(length=32), nullable=False),
        sa.Column("expense_tag_percentages", postgresql.JSONB(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("onboarding_idempotency_key", sa.String(length=255), nullable=False),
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
        sa.UniqueConstraint(
            "onboarding_idempotency_key",
            name="uq_financial_baseline_onboarding_key",
        ),
    )
    op.create_table(
        "onboarding_memory_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), nullable=False, server_default="pending"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("projected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_onboarding_memory_outbox_key"),
    )
    _owner_policies("user_financial_profiles")
    _owner_policies("user_financial_baselines")
    _owner_policies("onboarding_memory_outbox")

    op.add_column(
        "accounts",
        sa.Column("opening_balance_as_of", sa.Date(), nullable=True),
    )
    op.add_column(
        "credit_card_profiles",
        sa.Column("repayment_behavior", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "credit_card_profiles",
        sa.Column("apr", sa.Numeric(7, 4), nullable=True),
    )
    op.add_column(
        "credit_card_profiles",
        sa.Column("planned_monthly_payment", sa.Numeric(18, 2), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("onboarding_idempotency_key", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ux_installments_onboarding_idempotency_key",
        "installments",
        ["onboarding_idempotency_key"],
        unique=True,
        postgresql_where=sa.text("onboarding_idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ux_installments_onboarding_idempotency_key",
        table_name="installments",
    )
    op.drop_column("installments", "onboarding_idempotency_key")
    op.drop_column("credit_card_profiles", "planned_monthly_payment")
    op.drop_column("credit_card_profiles", "apr")
    op.drop_column("credit_card_profiles", "repayment_behavior")
    op.drop_column("accounts", "opening_balance_as_of")
    op.drop_table("onboarding_memory_outbox")
    op.drop_table("user_financial_baselines")
    op.drop_table("user_financial_profiles")
    op.drop_column("user_onboarding", "initial_health_snapshot")
    op.drop_column("user_onboarding", "completion_entity_ids_by_type")
    op.drop_constraint(
        "ck_user_onboarding_applying_step_valid",
        "user_onboarding",
        type_="check",
    )
    op.drop_constraint(
        "ck_user_onboarding_current_step_valid",
        "user_onboarding",
        type_="check",
    )
    legacy = "'profile_goals', 'accounts', 'categories', 'budget'"
    op.create_check_constraint(
        "ck_user_onboarding_current_step_valid",
        "user_onboarding",
        f"current_step IS NULL OR current_step IN ({legacy})",
    )
    op.create_check_constraint(
        "ck_user_onboarding_applying_step_valid",
        "user_onboarding",
        f"applying_step IS NULL OR applying_step IN ({legacy})",
    )
