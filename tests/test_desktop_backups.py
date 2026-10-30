from __future__ import annotations

import errno
import io
import json
import tarfile
from pathlib import Path

import pytest

from vestry.desktop import backups
from vestry.desktop.embedded_pg import PostgresRuntime


def test_export_cli_streams_progress_before_final_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = _fake_postgres_runtime(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    passphrase = "correct horse battery staple"
    stopped: list[bool] = []

    class PostgresProbe:
        def stop(self) -> None:
            stopped.append(True)

    monkeypatch.setattr(
        backups, "_run_with_postgres", lambda _home: (PostgresProbe(), runtime)
    )
    monkeypatch.setattr(
        backups.sys, "stdin", io.StringIO(json.dumps({"passphrase": passphrase}))
    )
    destination = tmp_path / "export.vestrybackup"
    assert (
        backups.main(
            [
                "export",
                "--home",
                str(home),
                "--app-version",
                "1.2.3",
                "--output",
                str(destination),
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    messages = [json.loads(line) for line in output.splitlines()]
    assert [message["stage"] for message in messages[:-1]] == [
        "snapshot",
        "encrypting",
        "verifying",
    ]
    assert all(message["event"] == "backup-progress" for message in messages[:-1])
    assert messages[-1] == {"ok": True, "path": str(destination)}
    assert passphrase not in output
    assert stopped == [True]
    backups.verify_encrypted_backup(destination, passphrase=passphrase)


@pytest.mark.parametrize("fail_restore", [False, True])
def test_restore_reports_safety_snapshot_and_rollback_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_restore: bool
) -> None:
    runtime = _fake_postgres_runtime(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    credentials = home / "provider_credential_key"
    credentials.write_text("backup credentials")
    source = tmp_path / "export.vestrybackup"
    backups.export_encrypted_backup(
        home,
        runtime,
        source,
        passphrase="correct horse battery staple",
        app_version="1.2.3",
    )
    credentials.write_text("current credentials")
    stages: list[str] = []
    database_restores: list[Path] = []

    def restore_databases(
        extracted: Path, _postgres: object, _runtime: PostgresRuntime
    ) -> None:
        database_restores.append(extracted)
        if fail_restore and len(database_restores) == 1:
            raise backups.DesktopBackupError("restore failed")

    monkeypatch.setattr(backups, "_restore_databases", restore_databases)
    kwargs = {
        "passphrase": "correct horse battery staple",
        "app_version": "1.2.3",
        "on_progress": stages.append,
    }
    if fail_restore:
        with pytest.raises(backups.DesktopBackupError, match="restore failed"):
            backups.restore_encrypted_backup(home, object(), runtime, source, **kwargs)  # type: ignore[arg-type]
        assert stages == [
            "verifying",
            "safety-snapshot",
            "restoring-databases",
            "rolling-back",
        ]
        assert credentials.read_text() == "current credentials"
        assert len(database_restores) == 2
    else:
        recovery = backups.restore_encrypted_backup(
            home, object(), runtime, source, **kwargs
        )  # type: ignore[arg-type]
        assert stages == [
            "verifying",
            "safety-snapshot",
            "restoring-databases",
            "restoring-files",
        ]
        assert credentials.read_text() == "backup credentials"
        assert backups.verify_snapshot(recovery)["reason"] == "pre-restore"


def _fake_postgres_runtime(tmp_path: Path) -> PostgresRuntime:
    bin_dir = tmp_path / "pg-bin"
    bin_dir.mkdir()
    pg_dump = bin_dir / "pg_dump"
    pg_dump.write_text(
        """#!/bin/sh
set -eu
for argument in "$@"; do
  case "$argument" in
    --file=*) destination="${argument#--file=}" ;;
  esac
done
test -n "${destination:-}"
printf 'verified fake database dump' > "$destination"
""",
        encoding="utf-8",
    )
    pg_restore = bin_dir / "pg_restore"
    pg_restore.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    pg_dump.chmod(0o755)
    pg_restore.chmod(0o755)
    return PostgresRuntime(
        host="127.0.0.1",
        port=5842,
        user="postgres",
        password="secret",
        bin_dir=bin_dir,
        pgdata=tmp_path / "pgdata",
        reused_existing=True,
    )


def test_snapshot_is_verified_and_contains_portable_local_data(tmp_path: Path) -> None:
    runtime = _fake_postgres_runtime(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    (home / "provider_credential_key").write_text("credential-key", encoding="utf-8")
    (home / "chatgpt_credential_key.enc").write_bytes(b"synthetic-OS-wrapped-key")
    uploads = home / "uploads"
    uploads.mkdir()
    (uploads / "statement.csv").write_text("private", encoding="utf-8")

    snapshot = backups.create_snapshot(
        home,
        runtime,
        reason="test",
        app_version="1.2.3",
    )
    manifest = backups.verify_snapshot(snapshot, runtime=runtime)

    assert snapshot.suffix == backups.LOCAL_BACKUP_SUFFIX
    assert (snapshot.stat().st_mode & 0o777) == 0o600
    assert snapshot.read_bytes()[:2] != b"\x1f\x8b"
    assert tarfile.is_tarfile(snapshot)
    assert manifest["app_version"] == "1.2.3"
    assert manifest["databases"] == list(backups.DATABASES)
    assert "files/provider_credential_key" in manifest["files"]
    assert "files/uploads/statement.csv" in manifest["files"]
    with tarfile.open(snapshot) as archive:
        assert not any("chatgpt_credential_key" in item.name for item in archive)


def test_snapshot_and_restore_preserve_database_acl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _fake_postgres_runtime(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    postgres_calls: list[tuple[str, tuple[str, ...]]] = []

    def run_postgres_tool(
        _runtime: PostgresRuntime,
        tool: str,
        args: tuple[str, ...],
    ) -> str:
        postgres_calls.append((tool, args))
        if tool == "pg_dump":
            destination = next(
                Path(argument.removeprefix("--file="))
                for argument in args
                if argument.startswith("--file=")
            )
            destination.write_bytes(b"verified fake database dump")
        return ""

    monkeypatch.setattr(backups, "_run_postgres_tool", run_postgres_tool)

    snapshot = backups.create_snapshot(
        home,
        runtime,
        reason="acl-contract",
        app_version="1.2.3",
        include_portable_files=False,
    )
    extracted = tmp_path / "extracted"
    with tarfile.open(snapshot, "r:*") as archive:
        archive.extractall(extracted)

    class RestoreProbe:
        def execute_sql(
            self,
            _runtime: PostgresRuntime,
            _database: str,
            _sql: str,
        ) -> str:
            return ""

    backups._restore_databases(
        extracted,
        RestoreProbe(),  # type: ignore[arg-type]
        runtime,
    )

    dump_and_restore_calls = [
        args for tool, args in postgres_calls if tool in {"pg_dump", "pg_restore"}
    ]
    assert dump_and_restore_calls
    assert all("--no-acl" not in args for args in dump_and_restore_calls)


def test_portable_backup_encryption_round_trips_and_rejects_wrong_password(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"sensitive financial backup" * 100)
    encrypted = tmp_path / f"portable{backups.PORTABLE_BACKUP_SUFFIX}"
    restored = tmp_path / "restored.bin"

    backups._encrypt_file(source, encrypted, "correct horse battery staple")
    backups._decrypt_file(encrypted, restored, "correct horse battery staple")

    assert restored.read_bytes() == source.read_bytes()
    assert (encrypted.stat().st_mode & 0o777) == 0o600
    with pytest.raises(backups.DesktopBackupError, match=r"incorrect|damaged"):
        backups._decrypt_file(encrypted, restored, "this password is wrong")


@pytest.mark.parametrize(
    "untracked_name",
    ["untracked.txt", "files/uploads/manifest.json", "files/automations/manifest.json"],
)
def test_snapshot_rejects_files_not_covered_by_the_manifest(
    tmp_path: Path, untracked_name: str
) -> None:
    payload = tmp_path / "payload"
    database_root = payload / "databases"
    database_root.mkdir(parents=True)
    files: dict[str, str] = {}
    for database in backups.DATABASES:
        dump = database_root / f"{database}.dump"
        dump.write_bytes(b"verified dump")
        files[dump.relative_to(payload).as_posix()] = backups._sha256(dump)
    untracked = payload / untracked_name
    untracked.parent.mkdir(parents=True, exist_ok=True)
    untracked.write_text("not authenticated", encoding="utf-8")
    (payload / "manifest.json").write_text(
        json.dumps(
            {
                "format_version": backups.BACKUP_FORMAT_VERSION,
                "created_at": "2026-07-23T00:00:00+00:00",
                "reason": "test",
                "app_version": "1.2.3",
                "databases": list(backups.DATABASES),
                "files": files,
            }
        ),
        encoding="utf-8",
    )
    snapshot = tmp_path / f"untracked{backups.LOCAL_BACKUP_SUFFIX}"
    with tarfile.open(snapshot, "w:gz") as archive:
        for candidate in payload.rglob("*"):
            archive.add(candidate, arcname=candidate.relative_to(payload))

    with pytest.raises(backups.DesktopBackupError, match="do not match"):
        backups.verify_snapshot(snapshot)


def test_snapshot_hashes_nested_manifest_and_rejects_corruption(tmp_path: Path) -> None:
    runtime = _fake_postgres_runtime(tmp_path)
    home = tmp_path / "home"
    nested_manifest = home / "automations" / "task" / "manifest.json"
    nested_manifest.parent.mkdir(parents=True)
    nested_manifest.write_text('{"enabled": false}', encoding="utf-8")
    snapshot = backups.create_snapshot(
        home, runtime, reason="test", app_version="1.2.3"
    )
    manifest = backups.verify_snapshot(snapshot, runtime=runtime)
    relative_name = "files/automations/task/manifest.json"
    assert manifest["files"][relative_name] == backups._sha256(nested_manifest)

    payload = tmp_path / "payload"
    backups._extract_snapshot(snapshot, payload)
    restored_home = tmp_path / "restored"
    restored_home.mkdir()
    backups._restore_portable_paths(restored_home, payload)
    assert (restored_home / "automations/task/manifest.json").read_bytes() == (
        nested_manifest.read_bytes()
    )

    (payload / relative_name).write_text('{"enabled": true}', encoding="utf-8")
    corrupted = tmp_path / f"corrupted{backups.LOCAL_BACKUP_SUFFIX}"
    with tarfile.open(corrupted, "w") as archive:
        for candidate in payload.rglob("*"):
            archive.add(
                candidate, arcname=candidate.relative_to(payload), recursive=False
            )

    with pytest.raises(backups.DesktopBackupError, match="integrity check failed"):
        backups.verify_snapshot(corrupted)


def test_restore_rejects_backup_created_by_newer_application(tmp_path: Path) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"sensitive financial backup")
    encrypted = tmp_path / f"portable{backups.PORTABLE_BACKUP_SUFFIX}"
    backups._encrypt_file(source, encrypted, "correct horse battery staple")

    with pytest.raises(backups.DesktopBackupError, match="newer Vestry"):
        backups._assert_app_version_compatible(
            {"app_version": "2.0.0"},
            current_app_version="1.9.9",
        )

    backups._assert_app_version_compatible(
        {"app_version": "1.9.9"},
        current_app_version="2.0.0",
    )


class _MigrationProbe:
    def __init__(self, current: str, *, rag_migrated: bool = True) -> None:
        self.current = current
        self.rag_migrated = rag_migrated

    def execute_sql(
        self,
        _runtime: PostgresRuntime,
        database: str,
        sql: str,
    ) -> str:
        if database == "vestry_rag":
            if "to_regclass" in sql:
                return "chat_schema_migrations" if self.rag_migrated else ""
            return (
                "20260810-canonical-replay-terminal-order-v1"
                if self.rag_migrated
                else ""
            )
        if "to_regclass" in sql:
            return "alembic_version"
        return self.current


def test_migration_backup_only_runs_when_an_existing_install_is_behind(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _fake_postgres_runtime(tmp_path)
    created = tmp_path / f"created{backups.LOCAL_BACKUP_SUFFIX}"
    monkeypatch.setattr(
        backups,
        "create_snapshot",
        lambda *_args, **_kwargs: created,
    )
    monkeypatch.setattr(backups, "_target_migration_heads", lambda _root: {"head-b"})
    monkeypatch.setattr(backups, "prune_local_snapshots", lambda _home: None)

    assert (
        backups.backup_before_pending_migrations(
            tmp_path,
            _MigrationProbe("head-a"),  # type: ignore[arg-type]
            runtime,
            tmp_path,
            app_version="1.2.3",
            existing_installation=True,
        )
        == created
    )
    assert (
        backups.backup_before_pending_migrations(
            tmp_path,
            _MigrationProbe("head-b"),  # type: ignore[arg-type]
            runtime,
            tmp_path,
            app_version="1.2.3",
            existing_installation=True,
        )
        is None
    )

    assert (
        backups.backup_before_pending_migrations(
            tmp_path,
            _MigrationProbe("head-b", rag_migrated=False),  # type: ignore[arg-type]
            runtime,
            tmp_path,
            app_version="1.2.3",
            existing_installation=True,
        )
        == created
    )


def test_local_snapshot_retention_keeps_the_newest_files(tmp_path: Path) -> None:
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    snapshots = []
    for index in range(4):
        snapshot = backup_root / f"{index}{backups.LOCAL_BACKUP_SUFFIX}"
        snapshot.write_text(str(index), encoding="utf-8")
        snapshot.touch()
        snapshots.append(snapshot)

    backups.prune_local_snapshots(tmp_path, keep=2)

    remaining = sorted(backup_root.glob(f"*{backups.LOCAL_BACKUP_SUFFIX}"))
    assert len(remaining) == 2
    assert set(remaining) == set(snapshots[-2:])


def test_disk_full_does_not_publish_partial_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _fake_postgres_runtime(tmp_path)
    home = tmp_path / "home"
    destination = tmp_path / "backups" / f"snapshot{backups.LOCAL_BACKUP_SUFFIX}"
    real_open = backups.tarfile.open

    def fail_archive_write(name, mode="r", *args, **kwargs):
        if mode == "w":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(name, mode, *args, **kwargs)

    monkeypatch.setattr(backups.tarfile, "open", fail_archive_write)

    with pytest.raises(OSError) as exc_info:
        backups.create_snapshot(
            home,
            runtime,
            reason="disk-full",
            app_version="1.2.3",
            destination=destination,
        )

    assert exc_info.value.errno == errno.ENOSPC
    assert not destination.exists()
    assert not destination.with_name(f".{destination.name}.tmp").exists()
