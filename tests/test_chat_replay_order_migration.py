from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_replay_order_migration_is_versioned_and_preserves_read_cursors() -> None:
    source = (
        ROOT / "vestry/infrastructure/runtime_store/chat_hardcut_migration.py"
    ).read_text(encoding="utf-8")

    assert "20260810-canonical-replay-terminal-order-v1" in source
    assert "min(record.sequence) FILTER" in source
    assert "< max(record.sequence) FILTER" in source
    assert "record.sequence AS old_sequence" in source
    assert "chat_replay_order_repair_thread_idx" in source
    assert "repair.old_sequence <= cursor.last_read_global_seq" in source
    assert "WHEN 'turn_completed' THEN 2" in source
    assert "WHEN 'sidecar' THEN 3" in source
    assert "pg_advisory_xact_lock" in source
    assert "SET LOCAL lock_timeout = '30s'" in source
