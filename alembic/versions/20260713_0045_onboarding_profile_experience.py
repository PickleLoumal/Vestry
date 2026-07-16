"""Add welcome and profile-focus state to onboarding.

Revision ID: 20260713_0045
Revises: 20260711_0044
Create Date: 2026-07-13
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260713_0045"
down_revision = "20260711_0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_onboarding",
        sa.Column("locale", sa.String(length=16), nullable=True),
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
    op.create_check_constraint(
        "ck_user_onboarding_profile_focus_valid",
        "user_onboarding",
        "profile_focus IN ('about_me', 'style', 'goals', 'profile_ready')",
    )
    op.execute(
        "UPDATE user_onboarding SET welcome_completed = TRUE, "
        "profile_focus = 'profile_ready' WHERE status = 'completed'"
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_user_onboarding_profile_focus_valid",
        "user_onboarding",
        type_="check",
    )
    op.drop_column("user_onboarding", "profile_focus")
    op.drop_column("user_onboarding", "welcome_completed")
    op.drop_column("user_onboarding", "locale")
