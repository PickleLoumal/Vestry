"""Add encrypted per-user AI provider credentials.

Revision ID: 20260719_0059
Revises: 20260718_0058
Create Date: 2026-07-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260719_0059"
down_revision: str | None = "20260718_0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "provider_credentials",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("owner_user_id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("encrypted_secret", sa.Text(), nullable=False),
        sa.Column("key_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_user_id",
            "provider",
            name="uq_provider_credentials_owner_provider",
        ),
    )
    op.create_index(
        "ix_provider_credentials_owner_user_id",
        "provider_credentials",
        ["owner_user_id"],
    )
    op.execute("ALTER TABLE provider_credentials ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY provider_credentials_owner_all ON provider_credentials
        FOR ALL
        USING (owner_user_id = current_app_user_id())
        WITH CHECK (owner_user_id = current_app_user_id())
        """
    )


def downgrade() -> None:
    op.drop_table("provider_credentials")
