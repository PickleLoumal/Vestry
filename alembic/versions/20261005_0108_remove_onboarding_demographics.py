"""Remove unused age and employment fields from onboarding and profiles."""

import sqlalchemy as sa

from alembic import op

revision = "20261005_0108"
down_revision = "20261005_0107"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE user_onboarding "
        "SET draft = draft - 'age_band' - 'employment_status', "
        "version = version + 1, updated_at = NOW() "
        "WHERE draft ?| ARRAY['age_band', 'employment_status']"
    )
    op.drop_column("user_financial_profiles", "age_band")
    op.drop_column("user_financial_profiles", "employment_status")


def downgrade() -> None:
    op.add_column(
        "user_financial_profiles", sa.Column("age_band", sa.String(16), nullable=True)
    )
    op.add_column(
        "user_financial_profiles",
        sa.Column("employment_status", sa.String(32), nullable=True),
    )
