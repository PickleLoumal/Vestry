from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_supabase_ledger_rls_migration_scopes_core_tables_to_current_user() -> None:
    migration = ROOT / "alembic/versions/20260527_0033_supabase_ledger_rls.py"
    text = migration.read_text()

    assert "ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in text
    assert "owner_user_id = current_app_user_id()" in text
    assert "current_setting('app.current_user_id', true)" in text
    for table in (
        "accounts",
        "categories",
        "transactions",
        "journal_entries",
        "postings",
        "budgets",
        "subscriptions",
        "installments",
        "piggy_banks",
        "proposal_groups",
        "proposal_items",
    ):
        assert table in text
    assert "current_user_owns_ledger(ledger_id)" in text
    assert "current_user_owns_account(account_id)" in text
    assert "current_user_owns_journal_entry(journal_entry_id)" in text
    assert "current_user_owns_piggy_bank(piggy_bank_id)" in text
