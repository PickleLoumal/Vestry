"""Enable owner-scoped RLS for Supabase ledger tables.

Revision ID: 20260527_0033
Revises: 20260527_0032
Create Date: 2026-05-27
"""

from __future__ import annotations

from alembic import op

revision = "20260527_0033"
down_revision = "20260527_0032"
branch_labels = None
depends_on = None


_LEDGER_TABLES = (
    "accounts",
    "categories",
    "journal_entries",
    "fx_rates",
    "transactions",
    "account_reconciliations",
    "budgets",
    "subscriptions",
    "installments",
    "installment_confirmations",
    "piggy_banks",
)

_ACCOUNT_TABLES = ("credit_card_profiles",)
_JOURNAL_ENTRY_TABLES = ("postings", "fx_execution_contexts")
_PIGGY_BANK_TABLES = ("piggy_bank_linked_accounts", "piggy_bank_events")


def _enable_all_policy(table: str, predicate: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
    op.execute(
        f"""
        CREATE POLICY {table}_owner_all
        ON {table}
        FOR ALL
        USING ({predicate})
        WITH CHECK ({predicate})
        """
    )


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_app_user_id()
        RETURNS text
        LANGUAGE sql
        STABLE
        AS $$
            SELECT NULLIF(current_setting('app.current_user_id', true), '')
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_user_owns_ledger(target_ledger_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM ledgers
                WHERE id = target_ledger_id
                  AND owner_user_id = current_app_user_id()
            )
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_user_owns_account(target_account_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM accounts
                WHERE id = target_account_id
                  AND current_user_owns_ledger(ledger_id)
            )
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_user_owns_journal_entry(target_journal_entry_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM journal_entries
                WHERE id = target_journal_entry_id
                  AND current_user_owns_ledger(ledger_id)
            )
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_user_owns_piggy_bank(target_piggy_bank_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM piggy_banks
                WHERE id = target_piggy_bank_id
                  AND current_user_owns_ledger(ledger_id)
            )
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_user_owns_proposal_group(target_group_id text)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM proposal_groups
                WHERE group_id = target_group_id
                  AND actor = current_app_user_id()
            )
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION current_user_owns_proposal_item(target_item_id text)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM proposal_items
                WHERE item_id = target_item_id
                  AND current_user_owns_proposal_group(group_id)
            )
        $$;
        """
    )

    _enable_all_policy(
        "ledgers",
        "owner_user_id = current_app_user_id()",
    )
    for table in _LEDGER_TABLES:
        _enable_all_policy(table, "current_user_owns_ledger(ledger_id)")
    for table in _ACCOUNT_TABLES:
        _enable_all_policy(table, "current_user_owns_account(account_id)")
    for table in _JOURNAL_ENTRY_TABLES:
        _enable_all_policy(table, "current_user_owns_journal_entry(journal_entry_id)")
    for table in _PIGGY_BANK_TABLES:
        _enable_all_policy(table, "current_user_owns_piggy_bank(piggy_bank_id)")

    _enable_all_policy("proposal_legacy_records", "actor = current_app_user_id()")
    _enable_all_policy("proposal_groups", "actor = current_app_user_id()")
    _enable_all_policy("proposal_items", "current_user_owns_proposal_group(group_id)")
    _enable_all_policy("proposal_revisions", "current_user_owns_proposal_item(item_id)")


def downgrade() -> None:
    tables = (
        "proposal_revisions",
        "proposal_items",
        "proposal_groups",
        "proposal_legacy_records",
        *_PIGGY_BANK_TABLES,
        *_JOURNAL_ENTRY_TABLES,
        *_ACCOUNT_TABLES,
        *_LEDGER_TABLES,
        "ledgers",
    )
    for table in tables:
        op.execute(f"DROP POLICY IF EXISTS {table}_owner_all ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_proposal_item(text)")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_proposal_group(text)")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_piggy_bank(uuid)")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_journal_entry(uuid)")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_account(uuid)")
    op.execute("DROP FUNCTION IF EXISTS current_user_owns_ledger(uuid)")
    op.execute("DROP FUNCTION IF EXISTS current_app_user_id()")
