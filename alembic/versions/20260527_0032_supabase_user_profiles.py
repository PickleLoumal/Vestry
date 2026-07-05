"""Add Supabase-backed user profiles.

Revision ID: 20260527_0032
Revises: 20260527_0031
Create Date: 2026-05-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260527_0032"
down_revision = "20260527_0031"
branch_labels = None
depends_on = None


def _table_names(inspector: sa.Inspector) -> set[str]:
    return set(inspector.get_table_names())


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = _table_names(inspector)

    # gen_random_uuid() is core since PG13; pgcrypto is only installed when
    # the server ships it (embedded pgembed PostgreSQL 17 does not).
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_available_extensions WHERE name = 'pgcrypto'
            ) THEN
                CREATE EXTENSION IF NOT EXISTS pgcrypto;
            END IF;
        END
        $$;
        """
    )

    if "user_profiles" not in tables:
        op.create_table("user_profiles",
            sa.Column(
                "id",
                sa.UUID(),
                nullable=False,
                server_default=sa.text("gen_random_uuid()"),
            ),
            sa.Column("auth_user_id", sa.UUID(), nullable=False),
            sa.Column("username", sa.Text(), nullable=False),
            sa.Column("display_name", sa.String(length=120), nullable=True),
            sa.Column("avatar_url", sa.Text(), nullable=True),
            sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("legacy_app_user_id", sa.UUID(), nullable=True),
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
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("auth_user_id", name="uq_user_profiles_auth_user_id"),
            sa.UniqueConstraint("username", name="uq_user_profiles_username"),
        )
        op.create_index(
            "ix_user_profiles_legacy_app_user_id",
            "user_profiles",
            ["legacy_app_user_id"],
        )

    op.execute("ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = current_schema()
                  AND tablename = 'user_profiles'
                  AND policyname = 'user_profiles_owner_select'
            ) THEN
                CREATE POLICY user_profiles_owner_select
                ON user_profiles
                FOR SELECT
                USING (
                    auth_user_id::text = current_setting('app.current_user_id', true)
                );
            END IF;
        END
        $$;
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = current_schema()
                  AND tablename = 'user_profiles'
                  AND policyname = 'user_profiles_owner_update'
            ) THEN
                CREATE POLICY user_profiles_owner_update
                ON user_profiles
                FOR UPDATE
                USING (
                    auth_user_id::text = current_setting('app.current_user_id', true)
                )
                WITH CHECK (
                    auth_user_id::text = current_setting('app.current_user_id', true)
                );
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "user_profiles" in _table_names(inspector):
        op.execute("DROP POLICY IF EXISTS user_profiles_owner_update ON user_profiles")
        op.execute("DROP POLICY IF EXISTS user_profiles_owner_select ON user_profiles")
        op.drop_index("ix_user_profiles_legacy_app_user_id", table_name="user_profiles")
        op.drop_table("user_profiles")
