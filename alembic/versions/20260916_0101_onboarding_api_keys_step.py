"""Allow the recoverable API key setup step in onboarding."""

from alembic import op

revision = "20260916_0101"
down_revision = "20260916_0100"
branch_labels = None
depends_on = None

_PREVIOUS_STEPS = (
    "profile-setup",
    "source",
    "upload",
    "accounts",
    "manual-account",
    "categories",
    "financial-picture",
    "review",
)


def _replace_constraint(steps: tuple[str, ...]) -> None:
    op.drop_constraint(
        "ck_user_onboarding_current_step_valid", "user_onboarding", type_="check"
    )
    allowed = ", ".join(f"'{step}'" for step in steps)
    op.create_check_constraint(
        "ck_user_onboarding_current_step_valid",
        "user_onboarding",
        f"current_step IS NULL OR current_step IN ({allowed})",
    )


def upgrade() -> None:
    _replace_constraint((*_PREVIOUS_STEPS, "api-keys"))


def downgrade() -> None:
    op.execute(
        "UPDATE user_onboarding SET current_step = 'source' WHERE current_step = 'api-keys'"
    )
    _replace_constraint(_PREVIOUS_STEPS)
