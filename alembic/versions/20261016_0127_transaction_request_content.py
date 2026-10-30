"""Keep replay content directly; remove transaction content fingerprints."""

from pathlib import Path

import sqlalchemy as sa
from alembic.util import load_python_file
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261016_0127"
down_revision = "20261016_0126"
branch_labels = None
depends_on = None


def prior_schema():
    return load_python_file(Path(__file__).parent, "20261016_0122_transaction_notes.py")


def upgrade():
    prior = prior_schema()
    op.add_column("transactions", sa.Column("request_payload", JSONB(), nullable=True))
    op.add_column(
        "journal_entries", sa.Column("mutation_payload", JSONB(), nullable=True)
    )
    op.execute("DROP VIEW current_transactions")
    op.drop_column("transactions", "request_fingerprint")
    op.drop_column("journal_entries", "mutation_fingerprint")
    op.execute(
        prior.VIEW_SQL.format(notes=", journal.notes").replace(
            "               transaction.request_fingerprint,\n", ""
        )
    )
    op.execute("GRANT SELECT ON current_transactions TO vestry_credit_runtime")
    # Replay content is immutable with the revision that owns it.
    op.execute(prior.IMMUTABILITY_SQL.replace(", 'mutation_fingerprint'", ""))


def downgrade():
    prior = prior_schema()
    op.execute("DROP VIEW current_transactions")
    op.add_column("transactions", sa.Column("request_fingerprint", sa.String(64)))
    op.add_column("journal_entries", sa.Column("mutation_fingerprint", sa.String(64)))
    op.execute(prior.VIEW_SQL.format(notes=", journal.notes"))
    op.execute("GRANT SELECT ON current_transactions TO vestry_credit_runtime")
    op.execute(prior.IMMUTABILITY_SQL)
    op.drop_column("transactions", "request_payload")
    op.drop_column("journal_entries", "mutation_payload")
