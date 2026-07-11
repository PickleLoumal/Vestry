"""Add owner-scoped conversational onboarding state.

Revision ID: 20260711_0041_onboarding
Revises: 20260628_0040
Create Date: 2026-07-11
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260711_0041_onboarding"
down_revision = "20260628_0040"
branch_labels = None
depends_on = None


_STEP_ORDER = ("profile_goals", "accounts", "categories", "budget")


def _steps(*, status: str) -> str:
    return json.dumps(
        [
            {
                "step": step,
                "status": status,
                "draft": {},
                "version": 0,
                "confirmed_entity_ids": [],
            }
            for step in _STEP_ORDER
        ]
    )


def upgrade() -> None:
    bind = op.get_bind()
    schema_result = bind.execute(sa.text("SELECT current_schema()"))
    schema = str(schema_result.scalar_one())
    quoted_schema = bind.dialect.identifier_preparer.quote_schema(schema)
    pending_steps = _steps(status="pending")
    completed_steps = _steps(status="confirmed")
    op.create_table(
        "user_onboarding",
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="not_started",
        ),
        sa.Column(
            "current_step",
            sa.String(length=32),
            nullable=True,
            server_default="profile_goals",
        ),
        sa.Column("session_id", sa.String(length=128), nullable=True),
        sa.Column("applying_step", sa.String(length=32), nullable=True),
        sa.Column("apply_token", sa.String(length=64), nullable=True),
        sa.Column("apply_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "steps",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text(f"'{pending_steps}'::jsonb"),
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
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('not_started', 'in_progress', 'completed')",
            name="ck_user_onboarding_status_valid",
        ),
        sa.CheckConstraint(
            "current_step IS NULL OR current_step IN "
            "('profile_goals', 'accounts', 'categories', 'budget')",
            name="ck_user_onboarding_current_step_valid",
        ),
        sa.CheckConstraint(
            "applying_step IS NULL OR applying_step IN "
            "('profile_goals', 'accounts', 'categories', 'budget')",
            name="ck_user_onboarding_applying_step_valid",
        ),
        sa.CheckConstraint(
            "(apply_token IS NULL AND applying_step IS NULL "
            "AND apply_started_at IS NULL) OR "
            "(apply_token IS NOT NULL AND applying_step IS NOT NULL "
            "AND apply_started_at IS NOT NULL)",
            name="ck_user_onboarding_apply_claim_complete",
        ),
        sa.PrimaryKeyConstraint("owner_user_id"),
    )

    # Existing owners are deliberately grandfathered. Missing rows created after
    # this migration remain not_started through the two bootstrap triggers below.
    op.execute(
        sa.text(
            f"""
            INSERT INTO user_onboarding (
                owner_user_id, status, current_step, session_id, steps, completed_at
            )
            SELECT auth_user_id::text, 'completed', NULL, NULL,
                   '{completed_steps}'::jsonb, NOW()
            FROM user_profiles
            ON CONFLICT (owner_user_id) DO NOTHING
            """
        )
    )
    op.execute(
        sa.text(
            f"""
            INSERT INTO user_onboarding (
                owner_user_id, status, current_step, session_id, steps, completed_at
            )
            SELECT id::text, 'completed', NULL, NULL,
                   '{completed_steps}'::jsonb, NOW()
            FROM app_users
            ON CONFLICT (owner_user_id) DO NOTHING
            """
        )
    )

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
            VALUES (NEW.auth_user_id::text, 'not_started', 'profile_goals')
            ON CONFLICT (owner_user_id) DO NOTHING;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER user_profiles_initialize_onboarding
        AFTER INSERT ON user_profiles
        FOR EACH ROW EXECUTE FUNCTION initialize_user_profile_onboarding()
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
            VALUES (NEW.id::text, 'not_started', 'profile_goals')
            ON CONFLICT (owner_user_id) DO NOTHING;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER app_users_initialize_onboarding
        AFTER INSERT ON app_users
        FOR EACH ROW EXECUTE FUNCTION initialize_app_user_onboarding()
        """
    )

    op.execute("ALTER TABLE user_onboarding ENABLE ROW LEVEL SECURITY")
    for operation in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        policy_name = f"user_onboarding_owner_{operation.lower()}"
        if operation == "INSERT":
            predicate = (
                "WITH CHECK (owner_user_id = "
                "current_setting('app.current_user_id', true))"
            )
        elif operation == "UPDATE":
            predicate = (
                "USING (owner_user_id = current_setting('app.current_user_id', true)) "
                "WITH CHECK (owner_user_id = "
                "current_setting('app.current_user_id', true))"
            )
        else:
            predicate = (
                "USING (owner_user_id = "
                "current_setting('app.current_user_id', true))"
            )
        op.execute(
            f"CREATE POLICY {policy_name} ON user_onboarding "
            f"FOR {operation} {predicate}"
        )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS app_users_initialize_onboarding ON app_users"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS user_profiles_initialize_onboarding ON user_profiles"
    )
    op.execute("DROP FUNCTION IF EXISTS initialize_app_user_onboarding()")
    op.execute("DROP FUNCTION IF EXISTS initialize_user_profile_onboarding()")
    op.drop_table("user_onboarding")
