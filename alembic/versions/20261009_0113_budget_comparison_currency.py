"""Recover only provably unconverted incomplete budget comparison snapshots.

Never rebase a complete snapshot or infer an FX rate from a ledger setting.
Amounts, original currencies, template dates and row identities are preserved.
"""

from alembic import op

revision = "20261009_0113"
down_revision = "20261006_0112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE budgets AS budget
        SET comparison_currency = upper(btrim(budget.currency)),
            comparison_amount_base = budget.amount
        WHERE upper(btrim(budget.budget_currency_original)) = upper(btrim(budget.currency))
          AND budget.budget_amount_original = budget.amount
          AND budget.comparison_fx_rate_id IS NULL
          AND (NULLIF(btrim(budget.comparison_currency), '') IS NULL
               OR budget.comparison_amount_base IS NULL)
          AND (NULLIF(btrim(budget.comparison_currency), '') IS NULL
               OR upper(btrim(budget.comparison_currency)) = upper(btrim(budget.currency)))
          AND (budget.comparison_amount_base IS NULL
               OR budget.comparison_amount_base = budget.amount)
    """)


def downgrade() -> None:
    # A metadata recovery must not reintroduce an unknown currency on downgrade.
    pass
