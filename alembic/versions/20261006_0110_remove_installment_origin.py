"""Remove installment source metadata; keep the original statement terms."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261006_0110"
down_revision = "20261006_0109"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "installments",
        sa.Column("conversion_context", postgresql.JSONB(), nullable=True),
    )
    op.execute("""
        UPDATE installments
        SET conversion_context = origin_metadata -> 'conversion_context'
        WHERE jsonb_typeof(origin_metadata -> 'conversion_context') = 'object'
    """)
    op.drop_constraint("ck_installments_origin_valid", "installments", type_="check")
    op.drop_column("installments", "origin")
    op.drop_column("installments", "origin_metadata")


def downgrade() -> None:
    # Deleted source classifications cannot be reconstructed from financial terms.
    op.add_column(
        "installments",
        sa.Column(
            "origin", sa.String(32), nullable=False, server_default="legacy_import"
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "origin_metadata", postgresql.JSONB(), nullable=False, server_default="{}"
        ),
    )
    op.execute("""
        UPDATE installments
        SET origin_metadata = jsonb_build_object('conversion_context', conversion_context)
        WHERE conversion_context IS NOT NULL
    """)
    op.create_check_constraint(
        "ck_installments_origin_valid",
        "installments",
        "origin IN ('manual', 'conversation', 'statement_conversion', "
        "'onboarding', 'csv_import', 'legacy_import')",
    )
    op.drop_column("installments", "conversion_context")
