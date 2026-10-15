"""Keep dated balance observations separate from a reconstructed opening basis."""

from alembic import op

revision = "20261013_0119"
down_revision = "20261013_0118"
branch_labels = None
depends_on = None


def upgrade():
    statements = """
        CREATE TABLE account_balance_observations (
            id uuid PRIMARY KEY,
            ledger_id uuid NOT NULL REFERENCES ledgers(id) ON DELETE CASCADE,
            account_id uuid NOT NULL,
            as_of date NOT NULL,
            balance numeric(24,4) NOT NULL,
            currency varchar(3) NOT NULL,
            source varchar(32) NOT NULL,
            source_ref varchar(255) NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            details jsonb NOT NULL DEFAULT '{}'::jsonb,
            UNIQUE (ledger_id, source_ref, account_id),
            FOREIGN KEY (ledger_id, account_id) REFERENCES accounts(ledger_id,id),
            CHECK (source IN ('opening', 'history_repair', 'historical_import', 'reconciliation'))
        );
        CREATE INDEX ix_balance_observation_account_date
            ON account_balance_observations (ledger_id, account_id, as_of DESC, recorded_at DESC);
        ALTER TABLE account_balance_observations ENABLE ROW LEVEL SECURITY;
        CREATE POLICY balance_observation_owner_all ON account_balance_observations
        USING (EXISTS (SELECT 1 FROM ledgers l WHERE l.id = ledger_id
            AND l.owner_user_id = current_setting('app.current_user_id', true)))
        WITH CHECK (EXISTS (SELECT 1 FROM ledgers l WHERE l.id = ledger_id
            AND l.owner_user_id = current_setting('app.current_user_id', true)));
        INSERT INTO account_balance_observations
            (id, ledger_id, account_id, as_of, balance, currency, source, source_ref, recorded_at)
        SELECT id, ledger_id, id, opening_balance_as_of, opening_balance, currency,
            'opening', 'opening:' || id::text, opening_balance_recorded_at
        FROM accounts WHERE opening_balance_as_of IS NOT NULL
            AND opening_balance_recorded_at IS NOT NULL AND NOT is_system;
    """
    for statement in statements.split(";"):
        if statement.strip():
            op.execute(statement)
    op.execute("""
        CREATE TRIGGER balance_observation_immutability
        BEFORE UPDATE OR DELETE ON account_balance_observations
        FOR EACH ROW EXECUTE FUNCTION reject_vestry_immutable_row_mutation()
    """)
    op.execute("""
        CREATE TRIGGER financial_mutation_balance_observations
        AFTER INSERT ON account_balance_observations
        FOR EACH ROW EXECUTE FUNCTION vestry_capture_financial_mutation('direct', 'accounts')
    """)


def downgrade():
    op.drop_table("account_balance_observations")
