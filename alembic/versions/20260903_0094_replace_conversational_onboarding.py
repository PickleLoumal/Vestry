"""Replace conversational onboarding with the form-driven workflow.

Revision ID: 20260903_0094
Revises: 20260827_0093
Create Date: 2026-09-03
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260903_0094"
down_revision: str | None = "20260827_0093"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_STEPS = (
    "profile-setup",
    "source",
    "upload",
    "accounts",
    "manual-account",
    "categories",
    "financial-picture",
    "review",
)

_LEGACY_STEPS = (
    "baseline",
    "profile",
    "accounts",
    "categories",
    "budget",
    "review",
)


def _legacy_pending_steps() -> str:
    return json.dumps(
        [
            {
                "step": step,
                "status": "pending",
                "draft": {},
                "version": 0,
                "confirmed_entity_ids": [],
            }
            for step in _LEGACY_STEPS
        ]
    )


def _replace_bootstrap_functions() -> None:
    bind = op.get_bind()
    schema = str(bind.execute(sa.text("SELECT current_schema()")).scalar_one())
    quoted_schema = bind.dialect.identifier_preparer.quote_schema(schema)
    for function_name, owner_expression in (
        ("initialize_user_profile_onboarding", "NEW.auth_user_id::text"),
        ("initialize_app_user_onboarding", "NEW.id::text"),
    ):
        op.execute(
            f"""
            CREATE OR REPLACE FUNCTION {function_name}()
            RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = {quoted_schema}, pg_temp
            AS $$
            BEGIN
                INSERT INTO user_onboarding (
                    owner_user_id, status, current_step, version, draft
                ) VALUES (
                    {owner_expression}, 'not_started', 'profile-setup', 0, '{{}}'::jsonb
                ) ON CONFLICT (owner_user_id) DO NOTHING;
                RETURN NEW;
            END
            $$
            """
        )


def _restore_legacy_bootstrap_functions() -> None:
    bind = op.get_bind()
    schema = str(bind.execute(sa.text("SELECT current_schema()")).scalar_one())
    quoted_schema = bind.dialect.identifier_preparer.quote_schema(schema)
    for function_name, owner_expression in (
        ("initialize_user_profile_onboarding", "NEW.auth_user_id::text"),
        ("initialize_app_user_onboarding", "NEW.id::text"),
    ):
        op.execute(
            f"""
            CREATE OR REPLACE FUNCTION {function_name}()
            RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = {quoted_schema}, pg_temp
            AS $$
            BEGIN
                INSERT INTO user_onboarding (owner_user_id, status, current_step)
                VALUES ({owner_expression}, 'not_started', 'baseline')
                ON CONFLICT (owner_user_id) DO NOTHING;
                RETURN NEW;
            END
            $$
            """
        )


def upgrade() -> None:
    op.add_column(
        "user_onboarding",
        sa.Column(
            "draft",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "user_onboarding",
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_user_onboarding_version_nonnegative",
        "user_onboarding",
        "version >= 0",
    )

    op.drop_constraint(
        "ck_user_onboarding_current_step_valid", "user_onboarding", type_="check"
    )
    op.drop_constraint(
        "ck_user_onboarding_applying_step_valid", "user_onboarding", type_="check"
    )
    op.drop_constraint(
        "ck_user_onboarding_apply_claim_complete", "user_onboarding", type_="check"
    )
    op.drop_constraint(
        "ck_user_onboarding_profile_focus_valid", "user_onboarding", type_="check"
    )

    # Old partial conversational drafts have no valid representation in the new
    # product flow. Delete them before installing the new step constraint so
    # legacy step names cannot make the migration itself fail.
    op.execute("DELETE FROM user_onboarding WHERE status <> 'completed'")
    op.execute(
        "UPDATE user_onboarding SET current_step = NULL, draft = '{}'::jsonb, "
        "version = 0, apply_token = NULL, apply_started_at = NULL "
        "WHERE status = 'completed'"
    )

    allowed = ", ".join(f"'{step}'" for step in _STEPS)
    op.create_check_constraint(
        "ck_user_onboarding_current_step_valid",
        "user_onboarding",
        f"current_step IS NULL OR current_step IN ({allowed})",
    )
    op.create_check_constraint(
        "ck_user_onboarding_apply_claim_complete",
        "user_onboarding",
        "(apply_token IS NULL AND apply_started_at IS NULL) OR "
        "(apply_token IS NOT NULL AND apply_started_at IS NOT NULL)",
    )
    op.alter_column("user_onboarding", "current_step", server_default="profile-setup")

    for column in (
        "session_id",
        "applying_step",
        "steps",
        "locale",
        "welcome_completed",
        "profile_focus",
    ):
        op.drop_column("user_onboarding", column)

    op.alter_column(
        "user_financial_profiles",
        "risk_posture",
        existing_type=sa.String(length=16),
        nullable=True,
    )
    op.alter_column(
        "user_financial_profiles",
        "primary_financial_goal",
        existing_type=sa.Text(),
        nullable=True,
    )
    _replace_bootstrap_functions()


def downgrade() -> None:
    pending_steps = _legacy_pending_steps()
    op.drop_constraint(
        "ck_user_onboarding_current_step_valid", "user_onboarding", type_="check"
    )
    op.drop_constraint(
        "ck_user_onboarding_apply_claim_complete", "user_onboarding", type_="check"
    )

    op.add_column(
        "user_onboarding", sa.Column("session_id", sa.String(length=128), nullable=True)
    )
    op.add_column(
        "user_onboarding",
        sa.Column("applying_step", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "user_onboarding",
        sa.Column(
            "steps",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text(f"'{pending_steps}'::jsonb"),
        ),
    )
    op.add_column(
        "user_onboarding", sa.Column("locale", sa.String(length=16), nullable=True)
    )
    op.add_column(
        "user_onboarding",
        sa.Column(
            "welcome_completed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "user_onboarding",
        sa.Column(
            "profile_focus",
            sa.String(length=32),
            nullable=False,
            server_default="about_me",
        ),
    )

    # A downgrade restores the legacy schema, but deliberately cannot recreate
    # the old drafts that the upgrade was explicitly required to delete.
    op.execute(
        "UPDATE user_onboarding SET current_step = 'baseline', "
        "apply_token = NULL, apply_started_at = NULL, applying_step = NULL, "
        f"steps = '{pending_steps}'::jsonb, welcome_completed = FALSE, "
        "profile_focus = 'about_me' WHERE status <> 'completed'"
    )
    op.execute(
        "UPDATE user_onboarding SET current_step = NULL, applying_step = NULL, "
        "apply_token = NULL, apply_started_at = NULL, welcome_completed = TRUE, "
        "profile_focus = 'profile_ready' WHERE status = 'completed'"
    )

    legacy_allowed = ", ".join(
        f"'{step}'" for step in (*_LEGACY_STEPS, "profile_goals")
    )
    op.create_check_constraint(
        "ck_user_onboarding_current_step_valid",
        "user_onboarding",
        f"current_step IS NULL OR current_step IN ({legacy_allowed})",
    )
    op.create_check_constraint(
        "ck_user_onboarding_applying_step_valid",
        "user_onboarding",
        f"applying_step IS NULL OR applying_step IN ({legacy_allowed})",
    )
    op.create_check_constraint(
        "ck_user_onboarding_apply_claim_complete",
        "user_onboarding",
        "(apply_token IS NULL AND applying_step IS NULL "
        "AND apply_started_at IS NULL) OR "
        "(apply_token IS NOT NULL AND applying_step IS NOT NULL "
        "AND apply_started_at IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_user_onboarding_profile_focus_valid",
        "user_onboarding",
        "profile_focus IN ('about_me', 'style', 'goals', 'profile_ready')",
    )
    op.alter_column("user_onboarding", "current_step", server_default="baseline")

    op.drop_constraint(
        "ck_user_onboarding_version_nonnegative", "user_onboarding", type_="check"
    )
    op.drop_column("user_onboarding", "version")
    op.drop_column("user_onboarding", "draft")

    op.execute(
        "UPDATE user_financial_profiles SET risk_posture = 'balanced' "
        "WHERE risk_posture IS NULL"
    )
    op.execute(
        "UPDATE user_financial_profiles SET primary_financial_goal = "
        "'Not specified' WHERE primary_financial_goal IS NULL"
    )
    op.alter_column(
        "user_financial_profiles",
        "risk_posture",
        existing_type=sa.String(length=16),
        nullable=False,
    )
    op.alter_column(
        "user_financial_profiles",
        "primary_financial_goal",
        existing_type=sa.Text(),
        nullable=False,
    )
    _restore_legacy_bootstrap_functions()
