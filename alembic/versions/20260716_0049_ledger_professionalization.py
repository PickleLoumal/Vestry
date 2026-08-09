"""Harden journal, account, card, budget, category, and installment semantics.

Revision ID: 20260716_0049
Revises: 20260716_0048
Create Date: 2026-07-16
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260716_0049"
down_revision = "20260716_0048"
branch_labels = None
depends_on = None

MONEY_TYPE = sa.Numeric(precision=24, scale=4)
MONEY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("accounts", "opening_balance"),
    ("credit_card_profiles", "credit_limit"),
    ("credit_card_profiles", "minimum_payment_fixed_amount"),
    ("credit_card_profiles", "planned_monthly_payment"),
    ("credit_card_statements", "previous_balance"),
    ("credit_card_statements", "new_charges"),
    ("credit_card_statements", "payments_credits"),
    ("credit_card_statements", "statement_balance"),
    ("credit_card_statements", "minimum_payment_due"),
    ("credit_card_statements", "paid_amount"),
    ("credit_card_statements", "cash_paid_amount"),
    ("credit_card_statements", "statement_credit_amount"),
    ("credit_card_statement_payments", "amount"),
    ("postings", "amount_signed"),
    ("transactions", "amount"),
    ("account_reconciliations", "balance_before"),
    ("account_reconciliations", "target_balance"),
    ("account_reconciliations", "difference_amount"),
    ("account_reconciliations", "balance_after"),
    ("budgets", "amount"),
    ("budgets", "budget_amount_original"),
    ("budgets", "comparison_amount_base"),
    ("subscriptions", "amount"),
    ("installments", "total_amount"),
    ("installments", "original_amount"),
    ("installments", "installment_amount"),
    ("installments", "fee_total"),
    ("installments", "fee_per_period"),
    ("goal_savings_profiles", "target_amount"),
    ("goal_funding_sources", "contributed_amount"),
    ("goal_funding_sources", "outstanding_amount"),
    ("user_financial_baselines", "average_monthly_take_home_income"),
    ("user_financial_baselines", "average_monthly_all_in_expenses"),
)


def _preflight_normalized_categories() -> None:
    bind = op.get_bind()
    collisions = bind.execute(
        sa.text(
            """
            SELECT
                ledger_id::text AS ledger_id,
                type,
                parent_id::text AS parent_id,
                lower(btrim(name)) AS normalized_name,
                count(*) AS row_count
            FROM categories
            GROUP BY ledger_id, type, parent_id, lower(btrim(name))
            HAVING count(*) > 1
            ORDER BY row_count DESC, ledger_id, type, parent_id
            LIMIT 10
            """
        )
    ).mappings().all()
    if collisions:
        details = "; ".join(
            (
                f"ledger={row['ledger_id']}, type={row['type']}, "
                f"parent={row['parent_id']}, name={row['normalized_name']!r}, "
                f"count={row['row_count']}"
            )
            for row in collisions
        )
        raise RuntimeError(
            "Cannot normalize category names because case-insensitive sibling "
            f"collisions exist: {details}"
        )

    blanks = bind.scalar(
        sa.text("SELECT count(*) FROM categories WHERE btrim(name) = ''")
    )
    if blanks:
        raise RuntimeError(
            f"Cannot normalize category names because {blanks} blank names exist"
        )


def _preflight_payment_transactions() -> None:
    duplicate = op.get_bind().scalar(
        sa.text(
            """
            SELECT count(*)
            FROM (
                SELECT transaction_id
                FROM credit_card_statement_payments
                GROUP BY transaction_id
                HAVING count(*) > 1
            ) AS duplicate_transactions
            """
        )
    )
    if duplicate:
        raise RuntimeError(
            "Cannot enforce one card-payment record per transaction: "
            f"{duplicate} duplicate transaction groups exist"
        )


def _preflight_installment_principal_backfill() -> None:
    invalid = op.get_bind().scalar(
        sa.text(
            """
            SELECT count(*)
            FROM installments
            WHERE original_amount IS NULL
              AND total_amount - COALESCE(fee_total, 0) <= 0
            """
        )
    )
    if invalid:
        raise RuntimeError(
            "Cannot derive installment principal for "
            f"{invalid} rows; repair or quarantine those contracts first"
        )


def _replace_foreign_key(
    *,
    table: str,
    name: str,
    local_columns: list[str],
    remote_table: str,
    remote_columns: list[str],
    ondelete: str,
) -> None:
    matching = [
        foreign_key
        for foreign_key in sa.inspect(op.get_bind()).get_foreign_keys(table)
        if foreign_key.get("constrained_columns") == local_columns
    ]
    if len(matching) > 1:
        raise RuntimeError(
            f"Cannot replace {table}({', '.join(local_columns)}): "
            "multiple foreign keys own the same local columns"
        )
    if matching:
        existing_name = matching[0].get("name")
        if not existing_name:
            raise RuntimeError(
                f"Cannot replace unnamed foreign key on {table}"
            )
        op.drop_constraint(existing_name, table, type_="foreignkey")
    op.create_foreign_key(
        name,
        table,
        remote_table,
        local_columns,
        remote_columns,
        ondelete=ondelete,
    )


def _add_not_valid_check(table: str, name: str, expression: str) -> None:
    # NOT VALID enforces all future writes while legacy rows remain visible to the integrity audit.
    op.execute(
        sa.text(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} "
            f"CHECK ({expression}) NOT VALID"
        )
    )


def upgrade() -> None:
    _preflight_normalized_categories()
    _preflight_payment_transactions()
    _preflight_installment_principal_backfill()

    op.add_column(
        "journal_entries",
        sa.Column(
            "supersedes_journal_entry_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.add_column(
        "journal_entries",
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "journal_entries",
        sa.Column("status_change_reason", sa.String(length=64), nullable=True),
    )
    op.create_foreign_key(
        "journal_entries_supersedes_journal_entry_id_fkey",
        "journal_entries",
        "journal_entries",
        ["supersedes_journal_entry_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ux_journal_entries_single_successor",
        "journal_entries",
        ["supersedes_journal_entry_id"],
        unique=True,
        postgresql_where=sa.text("supersedes_journal_entry_id IS NOT NULL"),
    )

    op.add_column(
        "transactions",
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("source_type", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "transactions",
        sa.Column("source_id", sa.String(length=255), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE transactions AS transaction
            SET source_type = journal.source_type,
                source_id = journal.source_id
            FROM journal_entries AS journal
            WHERE journal.id = transaction.journal_entry_id
            """
        )
    )
    op.create_unique_constraint(
        "uq_transactions_ledger_idempotency_key",
        "transactions",
        ["ledger_id", "idempotency_key"],
    )
    op.create_index(
        "ix_transactions_source_identity",
        "transactions",
        ["ledger_id", "source_type", "source_id"],
        unique=False,
    )

    op.add_column(
        "credit_card_statements",
        sa.Column(
            "cash_paid_amount",
            sa.Numeric(precision=18, scale=2),
            nullable=True,
            server_default="0",
        ),
    )
    op.add_column(
        "credit_card_statements",
        sa.Column(
            "statement_credit_amount",
            sa.Numeric(precision=18, scale=2),
            nullable=True,
            server_default="0",
        ),
    )
    op.execute(
        sa.text(
            """
            UPDATE credit_card_statements
            SET cash_paid_amount = paid_amount,
                statement_credit_amount = 0
            """
        )
    )
    op.alter_column("credit_card_statements", "cash_paid_amount", nullable=False)
    op.alter_column("credit_card_statements", "statement_credit_amount", nullable=False)
    op.create_unique_constraint(
        "uq_credit_card_statement_payments_transaction_id",
        "credit_card_statement_payments",
        ["transaction_id"],
    )

    op.execute(
        sa.text(
            """
            UPDATE accounts
            SET opening_balance_as_of = created_at::date
            WHERE opening_balance <> 0
              AND opening_balance_as_of IS NULL
            """
        )
    )
    op.execute(sa.text("UPDATE categories SET name = btrim(name)"))
    op.execute(
        sa.text(
            """
            UPDATE installments
            SET original_amount = total_amount - COALESCE(fee_total, 0)
            WHERE original_amount IS NULL
            """
        )
    )
    op.alter_column("installments", "original_amount", nullable=False)

    for table, column in MONEY_COLUMNS:
        op.alter_column(
            table,
            column,
            type_=MONEY_TYPE,
            postgresql_using=f"{column}::numeric(24, 4)",
        )

    op.drop_index("ux_categories_root_name_per_type", table_name="categories")
    op.drop_index("ux_categories_child_name_per_parent", table_name="categories")
    op.create_index(
        "ux_categories_root_name_per_type",
        "categories",
        ["ledger_id", "type", sa.text("lower(btrim(name))")],
        unique=True,
        postgresql_where=sa.text("parent_id IS NULL"),
    )
    op.create_index(
        "ux_categories_child_name_per_parent",
        "categories",
        ["ledger_id", "type", "parent_id", sa.text("lower(btrim(name))")],
        unique=True,
        postgresql_where=sa.text("parent_id IS NOT NULL"),
    )

    op.drop_index(
        "ux_installments_onboarding_idempotency_key",
        table_name="installments",
    )
    op.create_index(
        "ux_installments_ledger_onboarding_idempotency",
        "installments",
        ["ledger_id", "onboarding_idempotency_key"],
        unique=True,
        postgresql_where=sa.text("onboarding_idempotency_key IS NOT NULL"),
    )

    op.create_check_constraint(
        "ck_accounts_type_valid",
        "accounts",
        "type IN ('asset', 'liability')",
    )
    op.create_check_constraint(
        "ck_accounts_subtype_matches_type",
        "accounts",
        "subtype IS NULL OR "
        "(type = 'asset' AND subtype IN "
        "('checking', 'savings', 'cash', 'e_wallet', 'goal_savings')) OR "
        "(type = 'liability' AND subtype IN ('credit_card', 'loan', 'line_of_credit'))",
    )
    op.create_check_constraint(
        "ck_accounts_opening_balance_has_date",
        "accounts",
        "opening_balance = 0 OR opening_balance_as_of IS NOT NULL",
    )
    op.create_check_constraint(
        "ck_categories_name_not_blank",
        "categories",
        "btrim(name) <> ''",
    )
    op.create_check_constraint(
        "ck_journal_entries_status_valid",
        "journal_entries",
        "status IN ('posted', 'superseded', 'voided')",
    )
    op.create_check_constraint(
        "ck_postings_amount_non_zero",
        "postings",
        "amount_signed <> 0",
    )
    op.create_check_constraint(
        "ck_transactions_amount_positive",
        "transactions",
        "amount > 0",
    )
    op.create_check_constraint(
        "ck_transactions_idempotency_key_not_blank",
        "transactions",
        "idempotency_key IS NULL OR btrim(idempotency_key) <> ''",
    )
    op.create_check_constraint(
        "ck_credit_card_statement_payments_amount_positive",
        "credit_card_statement_payments",
        "amount > 0",
    )
    op.create_check_constraint(
        "ck_credit_card_statements_amounts_valid",
        "credit_card_statements",
        "statement_balance >= 0 AND minimum_payment_due >= 0 "
        "AND minimum_payment_due <= statement_balance",
    )
    op.create_check_constraint(
        "ck_credit_card_statements_payment_amounts_non_negative",
        "credit_card_statements",
        "paid_amount >= 0 AND cash_paid_amount >= 0 "
        "AND statement_credit_amount >= 0",
    )
    op.create_check_constraint(
        "ck_credit_card_statements_status_valid",
        "credit_card_statements",
        "status IN "
        "('open', 'closed', 'unpaid', 'partially_paid', 'paid', 'overdue')",
    )
    _add_not_valid_check(
        "credit_card_statements",
        "ck_credit_card_statements_minimum_grace_period",
        "due_date >= closing_date + 21",
    )
    op.create_check_constraint(
        "ck_budgets_amounts_positive",
        "budgets",
        "amount > 0 AND budget_amount_original > 0 "
        "AND comparison_amount_base > 0",
    )
    op.create_check_constraint(
        "ck_installments_amounts_valid",
        "installments",
        "total_amount > 0 AND original_amount > 0 "
        "AND installment_amount > 0 AND COALESCE(fee_total, 0) >= 0 "
        "AND COALESCE(fee_per_period, 0) >= 0",
    )
    _add_not_valid_check(
        "installments",
        "ck_installments_contract_total",
        "total_amount = original_amount + COALESCE(fee_total, 0)",
    )
    op.create_check_constraint(
        "ck_installments_progress_valid",
        "installments",
        "installments_total > 0 AND installments_paid >= 0 "
        "AND installments_paid <= installments_total",
    )
    op.create_check_constraint(
        "ck_installments_frequency_valid",
        "installments",
        "frequency IN ('weekly', 'monthly', 'yearly')",
    )
    op.create_check_constraint(
        "ck_installments_status_valid",
        "installments",
        "status IN ('active', 'completed', 'cancelled')",
    )
    op.create_check_constraint(
        "ck_installments_status_progress_consistent",
        "installments",
        "(status = 'active' AND installments_paid < installments_total "
        "AND next_due_date IS NOT NULL) OR "
        "(status = 'completed' AND installments_paid = installments_total "
        "AND next_due_date IS NULL) OR "
        "(status = 'cancelled' AND next_due_date IS NULL)",
    )

    foreign_keys = (
        ("accounts", "fk_accounts_linked_account_id", ["linked_account_id"], "accounts", ["id"], "RESTRICT"),
        ("categories", "categories_parent_id_fkey", ["parent_id"], "categories", ["id"], "RESTRICT"),
        ("credit_card_profiles", "fk_credit_card_profiles_default_funding_account_id_accounts", ["default_funding_account_id"], "accounts", ["id"], "RESTRICT"),
        ("credit_card_statements", "credit_card_statements_account_id_fkey", ["account_id"], "accounts", ["id"], "RESTRICT"),
        ("credit_card_statement_payments", "credit_card_statement_payments_transaction_id_fkey", ["transaction_id"], "transactions", ["id"], "RESTRICT"),
        ("journal_entries", "journal_entries_primary_category_id_fkey", ["primary_category_id"], "categories", ["id"], "RESTRICT"),
        ("postings", "postings_account_id_fkey", ["account_id"], "accounts", ["id"], "RESTRICT"),
        ("postings", "postings_category_id_fkey", ["category_id"], "categories", ["id"], "RESTRICT"),
        ("transactions", "transactions_account_id_fkey", ["account_id"], "accounts", ["id"], "RESTRICT"),
        ("transactions", "transactions_counter_account_id_fkey", ["counter_account_id"], "accounts", ["id"], "RESTRICT"),
        ("transactions", "transactions_category_id_fkey", ["category_id"], "categories", ["id"], "RESTRICT"),
        ("transactions", "fk_transactions_journal_entry_id_journal_entries", ["journal_entry_id"], "journal_entries", ["id"], "RESTRICT"),
        ("account_reconciliations", "account_reconciliations_account_id_fkey", ["account_id"], "accounts", ["id"], "RESTRICT"),
        ("account_reconciliations", "account_reconciliations_correction_transaction_id_fkey", ["correction_transaction_id"], "transactions", ["id"], "RESTRICT"),
        ("budgets", "budgets_category_id_fkey", ["category_id"], "categories", ["id"], "RESTRICT"),
        ("subscriptions", "subscriptions_account_id_fkey", ["account_id"], "accounts", ["id"], "RESTRICT"),
        ("subscriptions", "subscriptions_category_id_fkey", ["category_id"], "categories", ["id"], "RESTRICT"),
        ("installments", "installments_account_id_fkey", ["account_id"], "accounts", ["id"], "RESTRICT"),
        ("installments", "installments_category_id_fkey", ["category_id"], "categories", ["id"], "RESTRICT"),
        ("installments", "fk_installments_source_transaction", ["source_transaction_id"], "transactions", ["id"], "RESTRICT"),
    )
    for table, name, local, remote_table, remote, ondelete in foreign_keys:
        _replace_foreign_key(
            table=table,
            name=name,
            local_columns=local,
            remote_table=remote_table,
            remote_columns=remote,
            ondelete=ondelete,
        )


def downgrade() -> None:
    raise RuntimeError(
        "20260716_0049 widens monetary precision and establishes immutable audit "
        "links; restore a pre-migration backup instead of narrowing or deleting data"
    )
