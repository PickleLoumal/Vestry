from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/20260716_0050_backfill_safe_legacy_journals.py"


def test_backfill_migration_only_promotes_unambiguous_legacy_rows() -> None:
    text = MIGRATION.read_text(encoding="utf-8")

    assert 'revision = "20260716_0050"' in text
    assert 'down_revision = "20260716_0049"' in text
    assert "transaction.currency = source_account.currency" in text
    assert "counter_account.currency = transaction.currency" in text
    assert "transaction.account_id <> transaction.counter_account_id" in text
    assert "transaction.journal_entry_id IS NULL" in text


def test_backfill_migration_preserves_projection_and_builds_postings() -> None:
    text = MIGRATION.read_text(encoding="utf-8")

    assert "INSERT INTO journal_entries" in text
    assert "INSERT INTO postings" in text
    assert "UPDATE transactions AS transaction" in text
    assert "legacy_transaction_backfill" in text
    assert "WHEN transaction.type = 'expense' THEN -transaction.amount" in text
    assert "WHEN transaction.type = 'income' THEN transaction.amount" in text
