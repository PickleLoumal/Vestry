"""Remove the installation-wide user binding; retain all user-owned data."""

import sqlalchemy as sa

from alembic import op

revision = "20260916_0100"
down_revision = "20260914_0099"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("local_workspace_owner")


def downgrade() -> None:
    # Removed installation bindings cannot be inferred from existing profiles.
    op.create_table(
        "local_workspace_owner",
        sa.Column("id", sa.SmallInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("auth_user_id", sa.UUID(), nullable=False),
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
        sa.CheckConstraint("id = 1", name="ck_local_workspace_owner_singleton"),
        sa.PrimaryKeyConstraint("id"),
    )
