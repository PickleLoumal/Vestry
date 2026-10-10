"""Historical feedback data remains recoverable after retiring hosted ingestion."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/20260813_0090_beta_feedback.py"


def test_feedback_migration_owns_feedback_diagnostics_and_outbox_atomically() -> None:
    source = MIGRATION.read_text(encoding="utf-8")

    assert '"beta_feedback"' in source
    assert '"beta_feedback_diagnostics"' in source
    assert '"beta_feedback_notification_outbox"' in source
    assert "uq_beta_feedback_owner_idempotency" in source
    assert "ck_beta_feedback_reasons" in source
    assert "postgresql.ARRAY" in source
    assert source.count('ondelete="CASCADE"') == 2
    assert "ix_beta_feedback_outbox_due" in source
    assert "attempts < 8 AND state IN ('pending', 'processing')" in source


def test_supabase_feedback_database_and_functions_are_removed() -> None:
    assert not (ROOT / "supabase/functions/submit-beta-feedback").exists()
    assert not (ROOT / "supabase/functions/retry-feedback-notifications").exists()
    assert not (ROOT / "supabase/migrations/20260716081543_beta_feedback.sql").exists()
    assert not (
        ROOT / "supabase/migrations/20260731090000_beta_feedback_multi_reason.sql"
    ).exists()
