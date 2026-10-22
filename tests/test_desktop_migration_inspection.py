"""Migration checks are live, schema-aware, and reusable within one launch."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vestry.desktop import backups


@pytest.mark.parametrize(
    "current,target,pending,expected",
    [
        ({"a"}, {"a"}, False, False),
        ({"a"}, {"a"}, True, True),
        ({"a"}, {"b"}, False, True),
        (set(), {"a"}, False, True),
        ({"a", "b"}, {"a", "b"}, False, False),
        ({"a"}, {"a", "b"}, False, True),
    ],
)
def test_live_inspection_preserves_full_head_sets_and_runtime_checks(
    monkeypatch, tmp_path, current, target, pending, expected
):
    current_read = Mock(return_value=current)
    runtime_read = Mock(return_value=pending)
    monkeypatch.setattr(backups, "_current_migration_heads", current_read)
    monkeypatch.setattr(backups, "_target_migration_heads", lambda _root: target)
    monkeypatch.setattr(backups, "_pending_runtime_data_migrations", runtime_read)
    postgres, runtime = object(), object()
    state = backups.inspect_migrations(
        postgres, runtime, tmp_path, ledger_schema="ledger_custom"
    )
    assert state.current_ledger_heads == current
    assert state.target_ledger_heads == target
    assert state.ledger_current is (current == target)
    assert state.backup_required is expected
    current_read.assert_called_once_with(
        postgres, runtime, ledger_schema="ledger_custom"
    )
    runtime_read.assert_called_once_with(postgres, runtime)
    # The same immutable launch facts drive the snapshot decision; no repeat query.
    monkeypatch.setattr(
        backups,
        "inspect_migrations",
        Mock(side_effect=AssertionError("duplicate inspection")),
    )
    snapshot = tmp_path / "snapshot"
    snapshot_create = Mock(return_value=snapshot)
    monkeypatch.setattr(backups, "create_snapshot", snapshot_create)
    monkeypatch.setattr(backups, "prune_local_snapshots", lambda _home: None)
    result = backups.backup_before_pending_migrations(
        tmp_path,
        postgres,
        runtime,
        tmp_path,
        app_version="test",
        existing_installation=True,
        inspection=state,
    )
    assert result == (snapshot if expected else None)
    assert snapshot_create.call_count == int(expected)


def test_inspection_reads_configured_ledger_schema_without_using_public_heads():
    sql = []

    def execute(_runtime, database, query):
        assert database == "vestry_ledger"
        sql.append(query)
        return "table" if "to_regclass" in query else "head-a\nhead-b\n"

    result = backups._current_migration_heads(
        SimpleNamespace(execute_sql=execute), object(), ledger_schema="ledger_custom"
    )
    assert result == {"head-a", "head-b"}
    assert all('"ledger_custom".alembic_version' in query for query in sql)
    assert all("public" not in query for query in sql)


def test_invalid_schema_is_rejected_before_any_database_command():
    postgres = SimpleNamespace(execute_sql=Mock())
    with pytest.raises(ValueError, match="simple PostgreSQL identifier"):
        backups._current_migration_heads(
            postgres, object(), ledger_schema="bad; schema"
        )
    postgres.execute_sql.assert_not_called()
