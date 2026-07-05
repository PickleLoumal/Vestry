"""Allow local profile bootstrap and workspace ownership claims.

Revision ID: 20260628_0040
Revises: 20260628_0039
Create Date: 2026-06-28
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260628_0040"
down_revision = "20260628_0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "local_workspace_owner",
        sa.Column(
            "id",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("1"),
        ),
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
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = 'user_profiles'
            )
            AND NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = current_schema()
                  AND tablename = 'user_profiles'
                  AND policyname = 'user_profiles_owner_insert'
            ) THEN
                CREATE POLICY user_profiles_owner_insert
                ON user_profiles
                FOR INSERT
                WITH CHECK (
                    auth_user_id::text = current_setting('app.current_user_id', true)
                );
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS user_profiles_owner_insert ON user_profiles")
    op.drop_table("local_workspace_owner")
