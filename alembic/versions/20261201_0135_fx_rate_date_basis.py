"""Distinguish the observation timestamp from the requested valuation date."""

import sqlalchemy as sa

from alembic import op

revision = "20261201_0135"
down_revision = "20261116_0134"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "fx_rates",
        sa.Column(
            "date_basis", sa.String(20), nullable=False, server_default="observation"
        ),
    )
    op.create_check_constraint(
        "ck_fx_rates_date_basis",
        "fx_rates",
        "date_basis IN ('observation', 'valuation_request')",
    )
    op.alter_column("fx_rates", "date_basis", server_default=None)
    # These rows stored the requested valuation day even when a prior close
    # was carried forward. Budgets can refer to them by ID.
    op.execute("""
        UPDATE fx_rates SET date_basis = 'valuation_request'
        WHERE source = 'market_data_historical'
    """)


def downgrade() -> None:
    op.drop_constraint("ck_fx_rates_date_basis", "fx_rates", type_="check")
    op.drop_column("fx_rates", "date_basis")
