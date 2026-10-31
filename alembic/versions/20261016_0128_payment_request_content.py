"""Payment retries compare the request content already owned by the payment."""

import sqlalchemy as sa

from alembic import op

revision = "20261016_0128"
down_revision = "20261016_0127"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_column("credit_card_statement_payments", "request_fingerprint")


def downgrade():
    # Restore the previous schema only; no fingerprint is used by this runtime.
    import hashlib
    import json

    op.add_column(
        "credit_card_statement_payments",
        sa.Column("request_fingerprint", sa.String(64)),
    )
    connection = op.get_bind()
    table = sa.table(
        "credit_card_statement_payments",
        sa.column("id"),
        sa.column("request_payload"),
        sa.column("request_fingerprint"),
    )
    for identity, payload in connection.execute(
        sa.select(table.c.id, table.c.request_payload)
    ):
        encoded = json.dumps(
            payload, allow_nan=False, sort_keys=True, separators=(",", ":")
        ).encode()
        connection.execute(
            table.update()
            .where(table.c.id == identity)
            .values(request_fingerprint=hashlib.sha256(encoded).hexdigest())
        )
    op.alter_column(
        "credit_card_statement_payments", "request_fingerprint", nullable=False
    )
