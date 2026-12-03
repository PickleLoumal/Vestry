"""Publish committed FX observations under the existing ledger commit-order lock."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261201_0136"
down_revision = "20261201_0135"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "fx_rates",
        sa.Column(
            "recorded_revision", sa.BigInteger(), nullable=False, server_default="0"
        ),
    )
    op.create_index(
        "ix_fx_rates_ledger_recorded_revision",
        "fx_rates",
        ["ledger_id", "recorded_revision"],
    )
    op.create_table(
        "fx_publications",
        sa.Column(
            "ledger_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ledgers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("through_revision", sa.BigInteger(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("ledger_id", "through_revision"),
    )
    op.create_index(
        "ix_fx_publications_ledger_time",
        "fx_publications",
        ["ledger_id", "published_at"],
    )
    # The pre-upgrade cohort is fixed. Preserve its original recorded-time
    # predicate; later inserts can only become eligible at a positive frontier.
    op.execute("""INSERT INTO fx_publications
        SELECT DISTINCT ledger_id, 0, TIMESTAMPTZ '0001-01-01 00:00:00+00'
        FROM fx_rates""")
    op.execute("ALTER TABLE fx_publications ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY fx_publications_owner_all ON fx_publications FOR ALL
        USING (current_user_owns_ledger(ledger_id)) WITH CHECK (current_user_owns_ledger(ledger_id))""")
    op.execute(
        "CREATE SEQUENCE fx_observation_order OWNED BY fx_rates.recorded_revision"
    )
    op.execute("GRANT USAGE ON SEQUENCE fx_observation_order TO PUBLIC")
    op.execute("""CREATE FUNCTION vestry_record_fx_revision() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            -- All ordinary financial writers hold this same row through commit.
            -- An independently allocated sequence value alone is not commit ordered.
            PERFORM 1 FROM ledger_mutation_frontiers WHERE ledger_id=NEW.ledger_id FOR UPDATE;
            IF NOT FOUND THEN
                INSERT INTO ledger_mutation_frontiers (ledger_id,revision) VALUES (NEW.ledger_id,0)
                ON CONFLICT (ledger_id) DO UPDATE SET ledger_id=excluded.ledger_id;
            END IF;
            NEW.recorded_revision := nextval('fx_observation_order');
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER financial_fx_record_revision BEFORE INSERT ON fx_rates
        FOR EACH ROW EXECUTE FUNCTION vestry_record_fx_revision()""")


def downgrade():
    op.execute("DROP TRIGGER financial_fx_record_revision ON fx_rates")
    op.execute("DROP FUNCTION vestry_record_fx_revision()")
    op.drop_table("fx_publications")
    op.drop_index("ix_fx_rates_ledger_recorded_revision", table_name="fx_rates")
    op.drop_column("fx_rates", "recorded_revision")
