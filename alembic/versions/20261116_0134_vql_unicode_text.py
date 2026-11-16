"""Give VQL one database-owned Unicode character-classification contract.

Revision ID: 20261116_0134
Revises: 20261115_0133
"""

from alembic import op

revision = "20261116_0134"
down_revision = "20261115_0133"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # PostgreSQL 17 supplies Unicode classification without ICU (including the
    # desktop distribution). PostgreSQL 16 uses its ICU root provider. Neither
    # definition depends on the host's installed libc locale names.
    op.execute("""
        DO $$ BEGIN
            IF current_setting('server_version_num')::integer >= 170000 THEN
                CREATE COLLATION public.vestry_unicode
                    (provider = builtin, locale = 'C.UTF-8');
            ELSE
                CREATE COLLATION public.vestry_unicode
                    (provider = icu, locale = 'und');
            END IF;
        END $$
    """)

    op.execute("""
        CREATE FUNCTION public.vestry_text_lower(value text)
        RETURNS text LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
        RETURN lower(value COLLATE public.vestry_unicode)
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.vestry_text_lower(text)")
    op.execute("DROP COLLATION public.vestry_unicode")
