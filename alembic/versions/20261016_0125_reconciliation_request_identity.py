"""Use optional caller identity and stored request content for reconciliations."""

import hashlib
import json

import sqlalchemy as sa

from alembic import op

revision = "20261016_0125"
down_revision = "20261016_0124"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("account_reconciliations", "idempotency_key", nullable=True)
    op.drop_column("account_reconciliations", "request_fingerprint")


def downgrade():
    # Only a schema rollback reconstructs the prior release's required column.
    op.add_column(
        "account_reconciliations", sa.Column("request_fingerprint", sa.String(64))
    )
    connection = op.get_bind()
    table = sa.table(
        "account_reconciliations",
        sa.column("id"),
        sa.column("request_payload"),
        sa.column("request_fingerprint"),
    )
    for identity, payload in connection.execute(
        sa.select(table.c.id, table.c.request_payload)
    ):
        encoded = json.dumps(
            payload,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
        connection.execute(
            table.update()
            .where(table.c.id == identity)
            .values(request_fingerprint=hashlib.sha256(encoded).hexdigest())
        )
    op.alter_column("account_reconciliations", "request_fingerprint", nullable=False)
    op.execute(
        "UPDATE account_reconciliations SET idempotency_key = id::text "
        "WHERE idempotency_key IS NULL"
    )
    op.alter_column("account_reconciliations", "idempotency_key", nullable=False)
