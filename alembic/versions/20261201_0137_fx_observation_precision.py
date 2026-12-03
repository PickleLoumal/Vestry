"""Retain quoted precision and classify FX dates inserted by older writers."""

import sqlalchemy as sa

from alembic import op

revision = "20261201_0137"
down_revision = "20261201_0136"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The quoted direction can be the denominator. A fixed scale before
    # inversion loses significant digits even for ordinary currency pairs.
    op.alter_column("fx_rates", "rate", type_=sa.Numeric())
    op.execute("""
        CREATE FUNCTION infer_fx_rate_date_basis() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            NEW.date_basis := CASE WHEN NEW.source = 'market_data_historical'
                THEN 'valuation_request' ELSE 'observation' END;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER infer_fx_rate_date_basis BEFORE INSERT ON fx_rates
        FOR EACH ROW WHEN (NEW.date_basis = 'infer_from_source')
        EXECUTE FUNCTION infer_fx_rate_date_basis()
    """)
    # An omitted field activates inference. An explicit NULL or invalid
    # basis still fails the existing NOT NULL and CHECK constraints.
    op.alter_column("fx_rates", "date_basis", server_default="infer_from_source")


def downgrade() -> None:
    op.alter_column("fx_rates", "date_basis", server_default=None)
    op.execute("DROP TRIGGER infer_fx_rate_date_basis ON fx_rates")
    op.execute("DROP FUNCTION infer_fx_rate_date_basis()")
    # Narrowing numeric would silently change the observations behind
    # existing conversions. Allow a downgrade only while all rows fit.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM fx_rates WHERE rate <> rate::numeric(18,10))
            THEN
                RAISE EXCEPTION 'FX observations cannot be represented at scale 10';
            END IF;
        END $$
    """)
    op.alter_column("fx_rates", "rate", type_=sa.Numeric(18, 10))
