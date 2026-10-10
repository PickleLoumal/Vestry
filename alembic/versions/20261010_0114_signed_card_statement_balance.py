"""Preserve issuer credit balances independently of non-negative amounts due."""

from alembic import op

revision = "20261010_0114"
down_revision = "20261009_0113"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_credit_card_statements_amounts_valid",
        "credit_card_statements",
        type_="check",
    )
    op.create_check_constraint(
        "ck_credit_card_statements_amounts_valid",
        "credit_card_statements",
        "minimum_payment_due >= 0 AND minimum_payment_due <= greatest(statement_balance, 0)",
    )


def downgrade() -> None:
    # Refuse a lossy downgrade if real credit-balance statements have been recorded.
    op.drop_constraint(
        "ck_credit_card_statements_amounts_valid",
        "credit_card_statements",
        type_="check",
    )
    op.create_check_constraint(
        "ck_credit_card_statements_amounts_valid",
        "credit_card_statements",
        "statement_balance >= 0 AND minimum_payment_due >= 0 AND minimum_payment_due <= statement_balance",
    )
