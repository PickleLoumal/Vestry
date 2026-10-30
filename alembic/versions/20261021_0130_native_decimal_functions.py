"""Own decimal arithmetic once in PostgreSQL rather than expanding SQL trees.

Revision ID: 20261021_0130
Revises: 20261019_0129
"""

from alembic import op

revision = "20261021_0130"
down_revision = "20261019_0129"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION public.vestry_decimal_round(value numeric, places integer)
        RETURNS numeric LANGUAGE plpgsql IMMUTABLE RETURNS NULL ON NULL INPUT
        PARALLEL SAFE AS $$
        DECLARE
            rounded numeric;
            scaled numeric;
        BEGIN
            rounded := pg_catalog.round(value, places);
            scaled := value * pg_catalog.power(10::numeric, places::numeric);
            IF abs(scaled) % 1 = 0.5 AND floor(abs(scaled)) % 2 = 0 THEN
                rounded := rounded - sign(value) *
                    pg_catalog.power(10::numeric, (-places)::numeric);
            END IF;
            RETURN rounded;
        END
        $$
    """)
    op.execute("""
        CREATE FUNCTION public.vestry_decimal_quotient(
            total numeric, denominator numeric, digits integer, half_up boolean
        ) RETURNS numeric LANGUAGE plpgsql IMMUTABLE RETURNS NULL ON NULL INPUT
        PARALLEL SAFE AS $$
        DECLARE
            quotient numeric;
            places integer;
        BEGIN
            places := pg_catalog.scale(total) + digits + length(denominator::text);
            quotient := pg_catalog.round(total, places) / denominator;
            IF quotient = 0 THEN
                RETURN 0::numeric;
            END IF;
            places := digits - 1 - floor(
                pg_catalog.log(10::numeric, abs(quotient))
            )::integer;
            IF half_up THEN
                RETURN pg_catalog.round(quotient, places);
            END IF;
            RETURN public.vestry_decimal_round(quotient, places);
        END
        $$
    """)


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION public.vestry_decimal_quotient(numeric, numeric, integer, boolean)"
    )
    op.execute("DROP FUNCTION public.vestry_decimal_round(numeric, integer)")
