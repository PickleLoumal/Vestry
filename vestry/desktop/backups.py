"""Verified desktop backups for migrations and device transfer.

Local migration snapshots are permission-restricted tar archives. Portable
exports wrap the same verified snapshot in AES-256-GCM encryption with a key
derived from the user's passphrase.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from vestry.desktop.embedded_pg import EmbeddedPostgres, PostgresRuntime

BACKUP_FORMAT_VERSION = 1
LOCAL_BACKUP_SUFFIX = ".vestrysnapshot"
PORTABLE_BACKUP_SUFFIX = ".vestrybackup"
DEFAULT_BACKUP_RETENTION = 5
MAX_ARCHIVE_MEMBERS = 100_000
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024 * 1024
DATABASES = ("vestry_ledger", "vestry_rag")
REQUIRED_RAG_DATA_MIGRATIONS = ("20260810-canonical-replay-terminal-order-v1",)

_MAGIC = b"VESTRY-BACKUP\x00\x01"
_SALT_BYTES = 16
_NONCE_BYTES = 12
_TAG_BYTES = 16
_CHUNK_BYTES = 1024 * 1024
_PORTABLE_PATHS = ("provider_credential_key", "uploads", "automations", "memory")


class DesktopBackupError(RuntimeError):
    """Raised when a desktop backup cannot be created, verified, or restored."""


@dataclass(frozen=True, slots=True)
class MigrationInspection:
    current_ledger_heads: frozenset[str]
    target_ledger_heads: frozenset[str]
    runtime_data_pending: bool

    @property
    def ledger_current(self) -> bool:
        return self.current_ledger_heads == self.target_ledger_heads

    @property
    def backup_required(self) -> bool:
        return not self.ledger_current or self.runtime_data_pending


def _utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _secure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _run_postgres_tool(
    runtime: PostgresRuntime,
    executable: str,
    arguments: Iterable[str],
) -> subprocess.CompletedProcess[str]:
    binary = runtime.bin_dir / executable
    if not binary.exists():
        raise DesktopBackupError(f"Required PostgreSQL tool is missing: {executable}")
    env = dict(os.environ)
    if runtime.password:
        env["PGPASSWORD"] = runtime.password
    result = subprocess.run(
        [str(binary), *arguments],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "unknown error"
        raise DesktopBackupError(f"{executable} failed: {detail}")
    return result


def _copy_portable_paths(home: Path, work_dir: Path) -> None:
    files_root = work_dir / "files"
    for relative_name in _PORTABLE_PATHS:
        source = home / relative_name
        if not source.exists() or source.is_symlink():
            continue
        destination = files_root / relative_name
        if source.is_file():
            _secure_directory(destination.parent)
            shutil.copy2(source, destination, follow_symlinks=False)
            destination.chmod(0o600)
            continue
        for candidate in source.rglob("*"):
            if candidate.is_symlink() or not candidate.is_file():
                continue
            relative = candidate.relative_to(source)
            target = destination / relative
            _secure_directory(target.parent)
            shutil.copy2(candidate, target, follow_symlinks=False)
            target.chmod(0o600)


def _safe_tar_info(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    if info.isfile():
        info.mode = 0o600
    elif info.isdir():
        info.mode = 0o700
    return info


def _manifest_for(
    work_dir: Path,
    *,
    reason: str,
    app_version: str,
) -> dict[str, Any]:
    file_hashes = {
        path.relative_to(work_dir).as_posix(): _sha256(path)
        for path in sorted(work_dir.rglob("*"))
        if path.is_file() and path != work_dir / "manifest.json"
    }
    return {
        "format_version": BACKUP_FORMAT_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "reason": reason,
        "app_version": app_version,
        "databases": list(DATABASES),
        "files": file_hashes,
    }


def create_snapshot(
    home: Path,
    runtime: PostgresRuntime,
    *,
    reason: str,
    app_version: str,
    destination: Path | None = None,
    include_portable_files: bool = True,
) -> Path:
    """Create and verify one logical snapshot of both desktop databases."""
    backup_root = home / "backups"
    _secure_directory(backup_root)
    reclaim_old_migration_snapshots(backup_root)
    safe_reason = "".join(
        char if char.isalnum() or char in "-_" else "-" for char in reason
    )
    final_path = destination or (
        backup_root / f"{_utc_stamp()}-{safe_reason}{LOCAL_BACKUP_SUFFIX}"
    )
    final_path = final_path.expanduser().resolve()
    final_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=backup_root) as temp_name:
        work_dir = Path(temp_name)
        database_root = work_dir / "databases"
        _secure_directory(database_root)

        for database in DATABASES:
            dump_path = database_root / f"{database}.dump"
            _run_postgres_tool(
                runtime,
                "pg_dump",
                (
                    "--host",
                    runtime.host,
                    "--port",
                    str(runtime.port),
                    "--username",
                    runtime.user,
                    "--format=custom",
                    "--compress=6",
                    "--no-owner",
                    f"--file={dump_path}",
                    database,
                ),
            )
            dump_path.chmod(0o600)
            _run_postgres_tool(runtime, "pg_restore", ("--list", str(dump_path)))

        if include_portable_files:
            _copy_portable_paths(home, work_dir)

        manifest = _manifest_for(work_dir, reason=reason, app_version=app_version)
        manifest_path = work_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        manifest_path.chmod(0o600)

        temporary_archive = final_path.with_name(f".{final_path.name}.tmp")
        temporary_archive.unlink(missing_ok=True)
        try:
            # Each PostgreSQL custom-format dump is already compressed. Keep
            # the outer snapshot as an uncompressed tar so startup does not
            # spend another full pass attempting to gzip compressed payloads.
            with tarfile.open(temporary_archive, "w") as archive:
                for candidate in sorted(work_dir.rglob("*")):
                    archive.add(
                        candidate,
                        arcname=candidate.relative_to(work_dir).as_posix(),
                        recursive=False,
                        filter=_safe_tar_info,
                    )
                    if candidate.is_file():
                        # The archive now owns this staged copy. Reclaim it
                        # before adding the next dump or portable file.
                        candidate.unlink()
            temporary_archive.chmod(0o600)
            # pg_restore already checked both staged dumps. Verify the bytes
            # written to the archive against those same known-good hashes.
            with tarfile.open(temporary_archive, "r:") as archive:
                hashes = {}
                stored_manifest = None
                for member in _validated_members(archive):
                    if not member.isfile():
                        continue
                    with archive.extractfile(member) as stream:
                        if member.name == "manifest.json":
                            stored_manifest = json.load(stream)
                        else:
                            hashes[member.name] = hashlib.file_digest(
                                stream, "sha256"
                            ).hexdigest()
                if stored_manifest != manifest or hashes != manifest["files"]:
                    raise DesktopBackupError("Backup integrity check failed")
            os.replace(temporary_archive, final_path)
            final_path.chmod(0o600)
        finally:
            temporary_archive.unlink(missing_ok=True)
    return final_path


def _validated_members(archive: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = archive.getmembers()
    if len(members) > MAX_ARCHIVE_MEMBERS:
        raise DesktopBackupError("Backup contains too many files")
    total_bytes = 0
    for member in members:
        relative = PurePosixPath(member.name)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or member.issym()
            or member.islnk()
            or member.isdev()
        ):
            raise DesktopBackupError("Backup contains an unsafe path")
        total_bytes += member.size
        if total_bytes > MAX_ARCHIVE_BYTES:
            raise DesktopBackupError("Backup is larger than the supported limit")
    return members


def _extract_snapshot(snapshot: Path, destination: Path) -> dict[str, Any]:
    # Auto-detection preserves restore compatibility with the gzip-wrapped
    # snapshots created by earlier Vestry versions.
    with tarfile.open(snapshot, "r:*") as archive:
        members = _validated_members(archive)
        archive.extractall(destination, members=members, filter="data")

    manifest_path = destination / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DesktopBackupError("Backup manifest is missing or invalid") from exc
    if manifest.get("format_version") != BACKUP_FORMAT_VERSION:
        raise DesktopBackupError(
            "Backup format is not supported by this version of Vestry"
        )
    if manifest.get("databases") != list(DATABASES):
        raise DesktopBackupError("Backup database set is incomplete")
    expected_hashes = manifest.get("files")
    if not isinstance(expected_hashes, dict):
        raise DesktopBackupError("Backup manifest does not contain file hashes")
    actual_files = {
        path.relative_to(destination).as_posix()
        for path in destination.rglob("*")
        if path.is_file() and path != manifest_path
    }
    if set(expected_hashes) != actual_files:
        raise DesktopBackupError("Backup contents do not match its manifest")
    required_dumps = {f"databases/{database}.dump" for database in DATABASES}
    if not required_dumps.issubset(actual_files):
        raise DesktopBackupError("Backup database dumps are incomplete")
    for relative_name, expected_hash in expected_hashes.items():
        if (
            not isinstance(relative_name, str)
            or not isinstance(expected_hash, str)
            or re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None
        ):
            raise DesktopBackupError("Backup manifest contains an invalid hash entry")
        relative = PurePosixPath(relative_name)
        if relative.is_absolute() or ".." in relative.parts:
            raise DesktopBackupError("Backup manifest contains an unsafe path")
        candidate = destination.joinpath(*relative.parts)
        if not candidate.is_file() or _sha256(candidate) != expected_hash:
            raise DesktopBackupError(
                f"Backup integrity check failed for {relative_name}"
            )
    return manifest


def verify_snapshot(
    snapshot: Path,
    *,
    runtime: PostgresRuntime | None = None,
) -> dict[str, Any]:
    """Verify archive paths, manifest hashes, and PostgreSQL dump readability."""
    with tempfile.TemporaryDirectory(prefix="vestry-backup-verify-") as temp_name:
        extracted = Path(temp_name)
        manifest = _extract_snapshot(snapshot, extracted)
        if runtime is not None:
            for database in DATABASES:
                _run_postgres_tool(
                    runtime,
                    "pg_restore",
                    ("--list", str(extracted / "databases" / f"{database}.dump")),
                )
        return manifest


def _assert_app_version_compatible(
    manifest: dict[str, Any],
    *,
    current_app_version: str,
) -> None:
    created_by = manifest.get("app_version")
    if not isinstance(created_by, str):
        raise DesktopBackupError("Backup does not identify its Vestry version")
    semver = re.compile(
        r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
        r"(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$"
    )

    def version_key(
        value: str,
    ) -> tuple[int, int, int, int, tuple[tuple[int, object], ...]]:
        match = semver.fullmatch(value)
        if match is None:
            raise ValueError(value)
        prerelease = match.group(4)
        identifiers: tuple[tuple[int, object], ...] = ()
        if prerelease is not None:
            identifiers = tuple(
                (0, int(item)) if item.isdigit() else (1, item)
                for item in prerelease.split(".")
            )
        return (
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            1 if prerelease is None else 0,
            identifiers,
        )

    try:
        backup_version = version_key(created_by)
        current_version = version_key(current_app_version)
    except ValueError:
        if current_app_version != "development":
            raise DesktopBackupError(
                "Backup contains an invalid Vestry version"
            ) from None
        return
    if backup_version > current_version:
        raise DesktopBackupError(
            "This backup was created by a newer Vestry version. "
            "Update Vestry before restoring it."
        )


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    if len(passphrase) < 12 or len(passphrase) > 256:
        raise DesktopBackupError("Backup passphrase must contain 12 to 256 characters")
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(
        passphrase.encode("utf-8")
    )


def _encrypt_file(source: Path, destination: Path, passphrase: str) -> None:
    salt = os.urandom(_SALT_BYTES)
    nonce = os.urandom(_NONCE_BYTES)
    key = _derive_key(passphrase, salt)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(_MAGIC)

    temporary = destination.with_name(f".{destination.name}.tmp")
    temporary.unlink(missing_ok=True)
    try:
        with source.open("rb") as reader, temporary.open("wb") as writer:
            writer.write(_MAGIC)
            writer.write(salt)
            writer.write(nonce)
            while chunk := reader.read(_CHUNK_BYTES):
                writer.write(encryptor.update(chunk))
            writer.write(encryptor.finalize())
            writer.write(encryptor.tag)
        temporary.chmod(0o600)
        os.replace(temporary, destination)
        destination.chmod(0o600)
    finally:
        temporary.unlink(missing_ok=True)


def _decrypt_file(source: Path, destination: Path, passphrase: str) -> None:
    minimum_size = len(_MAGIC) + _SALT_BYTES + _NONCE_BYTES + _TAG_BYTES
    if source.stat().st_size < minimum_size:
        raise DesktopBackupError("Encrypted backup is truncated")
    with source.open("rb") as reader:
        if reader.read(len(_MAGIC)) != _MAGIC:
            raise DesktopBackupError("This is not a Vestry encrypted backup")
        salt = reader.read(_SALT_BYTES)
        nonce = reader.read(_NONCE_BYTES)
        ciphertext_bytes = source.stat().st_size - minimum_size
        reader.seek(-_TAG_BYTES, os.SEEK_END)
        tag = reader.read(_TAG_BYTES)
        reader.seek(len(_MAGIC) + _SALT_BYTES + _NONCE_BYTES)

        key = _derive_key(passphrase, salt)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        decryptor.authenticate_additional_data(_MAGIC)
        temporary = destination.with_name(f".{destination.name}.tmp")
        temporary.unlink(missing_ok=True)
        try:
            with temporary.open("wb") as writer:
                remaining = ciphertext_bytes
                while remaining:
                    chunk = reader.read(min(_CHUNK_BYTES, remaining))
                    if not chunk:
                        raise DesktopBackupError("Encrypted backup is truncated")
                    writer.write(decryptor.update(chunk))
                    remaining -= len(chunk)
                try:
                    writer.write(decryptor.finalize())
                except InvalidTag as exc:
                    raise DesktopBackupError(
                        "Backup passphrase is incorrect or the file is damaged"
                    ) from exc
            temporary.chmod(0o600)
            os.replace(temporary, destination)
            destination.chmod(0o600)
        finally:
            temporary.unlink(missing_ok=True)


def export_encrypted_backup(
    home: Path,
    runtime: PostgresRuntime,
    destination: Path,
    *,
    passphrase: str,
    app_version: str,
    on_progress: Callable[[str], None] | None = None,
) -> Path:
    destination = destination.expanduser().resolve()
    if destination.suffix != PORTABLE_BACKUP_SUFFIX:
        destination = destination.with_suffix(PORTABLE_BACKUP_SUFFIX)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vestry-export-") as temp_name:
        snapshot = Path(temp_name) / f"payload{LOCAL_BACKUP_SUFFIX}"
        if on_progress:
            on_progress("snapshot")
        create_snapshot(
            home,
            runtime,
            reason="portable-export",
            app_version=app_version,
            destination=snapshot,
            include_portable_files=True,
        )
        if on_progress:
            on_progress("encrypting")
        _encrypt_file(snapshot, destination, passphrase)
        if on_progress:
            on_progress("verifying")
        verify_encrypted_backup(destination, passphrase=passphrase)
    return destination


def verify_encrypted_backup(
    source: Path,
    *,
    passphrase: str,
    current_app_version: str | None = None,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="vestry-export-verify-") as temp_name:
        snapshot = Path(temp_name) / f"payload{LOCAL_BACKUP_SUFFIX}"
        _decrypt_file(source.expanduser().resolve(), snapshot, passphrase)
        manifest = verify_snapshot(snapshot)
        if current_app_version is not None:
            _assert_app_version_compatible(
                manifest,
                current_app_version=current_app_version,
            )
        return manifest


def _restore_databases(
    extracted: Path,
    postgres: EmbeddedPostgres,
    runtime: PostgresRuntime,
) -> None:
    for database in DATABASES:
        postgres.execute_sql(
            runtime,
            "postgres",
            (
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                f"WHERE datname = '{database}' AND pid <> pg_backend_pid()"
            ),
        )
        postgres.execute_sql(
            runtime,
            "postgres",
            f'DROP DATABASE IF EXISTS "{database}"',
        )
        postgres.execute_sql(runtime, "postgres", f'CREATE DATABASE "{database}"')
        _run_postgres_tool(
            runtime,
            "pg_restore",
            (
                "--host",
                runtime.host,
                "--port",
                str(runtime.port),
                "--username",
                runtime.user,
                "--dbname",
                database,
                "--exit-on-error",
                "--no-owner",
                str(extracted / "databases" / f"{database}.dump"),
            ),
        )


def _restore_portable_paths(home: Path, extracted: Path) -> None:
    files_root = extracted / "files"
    for relative_name in _PORTABLE_PATHS:
        source = files_root / relative_name
        destination = home / relative_name
        if destination.is_dir():
            shutil.rmtree(destination)
        else:
            destination.unlink(missing_ok=True)
        if not source.exists():
            continue
        if source.is_file():
            shutil.copy2(source, destination)
            destination.chmod(0o600)
        else:
            shutil.copytree(source, destination)
            for candidate in destination.rglob("*"):
                candidate.chmod(0o700 if candidate.is_dir() else 0o600)


def restore_snapshot(
    home: Path,
    postgres: EmbeddedPostgres,
    runtime: PostgresRuntime,
    snapshot: Path,
) -> None:
    """Restore a verified local snapshot without creating another snapshot."""
    backup_root = home / "backups"
    _secure_directory(backup_root)
    with tempfile.TemporaryDirectory(
        prefix="vestry-snapshot-restore-",
        dir=backup_root,
    ) as temp_name:
        extracted = Path(temp_name)
        verify_snapshot(snapshot, runtime=runtime)
        _extract_snapshot(snapshot, extracted)
        _restore_databases(extracted, postgres, runtime)
        _restore_portable_paths(home, extracted)


def restore_encrypted_backup(
    home: Path,
    postgres: EmbeddedPostgres,
    runtime: PostgresRuntime,
    source: Path,
    *,
    passphrase: str,
    app_version: str,
    on_progress: Callable[[str], None] | None = None,
) -> Path:
    """Restore a portable backup, rolling back to a safety snapshot on failure."""
    backup_root = home / "backups"
    _secure_directory(backup_root)
    with tempfile.TemporaryDirectory(
        prefix="vestry-restore-", dir=backup_root
    ) as temp_name:
        extracted = Path(temp_name) / "payload"
        _secure_directory(extracted)
        encrypted_payload = Path(temp_name) / f"payload{LOCAL_BACKUP_SUFFIX}"
        if on_progress:
            on_progress("verifying")
        _decrypt_file(source.expanduser().resolve(), encrypted_payload, passphrase)
        manifest = _extract_snapshot(encrypted_payload, extracted)
        _assert_app_version_compatible(
            manifest,
            current_app_version=app_version,
        )
        for database in DATABASES:
            _run_postgres_tool(
                runtime,
                "pg_restore",
                ("--list", str(extracted / "databases" / f"{database}.dump")),
            )

        if on_progress:
            on_progress("safety-snapshot")
        recovery = create_snapshot(
            home,
            runtime,
            reason="pre-restore",
            app_version=app_version,
            include_portable_files=True,
        )
        try:
            if on_progress:
                on_progress("restoring-databases")
            _restore_databases(extracted, postgres, runtime)
            if on_progress:
                on_progress("restoring-files")
            _restore_portable_paths(home, extracted)
        except Exception:
            if on_progress:
                on_progress("rolling-back")
            with tempfile.TemporaryDirectory(
                prefix="vestry-restore-rollback-", dir=backup_root
            ) as rollback_name:
                rollback_root = Path(rollback_name)
                _extract_snapshot(recovery, rollback_root)
                _restore_databases(rollback_root, postgres, runtime)
                _restore_portable_paths(home, rollback_root)
            raise
    prune_local_snapshots(home)
    return recovery


def _target_migration_heads(root: Path) -> set[str]:
    from alembic.config import Config as AlembicConfig
    from alembic.script import ScriptDirectory

    config = AlembicConfig(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    return set(ScriptDirectory.from_config(config).get_heads())


def _current_migration_heads(
    postgres: EmbeddedPostgres,
    runtime: PostgresRuntime,
    *,
    ledger_schema: str | None = None,
) -> set[str]:
    from vestry.ledger.db import _quote_schema_identifier

    schema = _quote_schema_identifier(ledger_schema or "public")
    version_table = postgres.execute_sql(
        runtime,
        "vestry_ledger",
        f"SELECT to_regclass('{schema}.alembic_version')",
    )
    if not version_table:
        return set()
    raw = postgres.execute_sql(
        runtime,
        "vestry_ledger",
        f"SELECT version_num FROM {schema}.alembic_version ORDER BY version_num",
    )
    return {line.strip() for line in raw.splitlines() if line.strip()}


def _pending_runtime_data_migrations(
    postgres: EmbeddedPostgres,
    runtime: PostgresRuntime,
) -> bool:
    table = postgres.execute_sql(
        runtime,
        "vestry_rag",
        "SELECT to_regclass('public.chat_schema_migrations')",
    )
    if not table:
        return True
    installed = postgres.execute_sql(
        runtime,
        "vestry_rag",
        "SELECT name FROM public.chat_schema_migrations ORDER BY name",
    )
    installed_names = {line.strip() for line in installed.splitlines() if line.strip()}
    return not set(REQUIRED_RAG_DATA_MIGRATIONS).issubset(installed_names)


def inspect_migrations(
    postgres: EmbeddedPostgres,
    runtime: PostgresRuntime,
    root: Path,
    *,
    ledger_schema: str | None = None,
) -> MigrationInspection:
    """Read authoritative database heads once for this launch, never from disk cache."""
    return MigrationInspection(
        current_ledger_heads=frozenset(
            _current_migration_heads(postgres, runtime, ledger_schema=ledger_schema)
        ),
        target_ledger_heads=frozenset(_target_migration_heads(root)),
        runtime_data_pending=_pending_runtime_data_migrations(postgres, runtime),
    )


def reclaim_old_migration_snapshots(backup_root: Path) -> None:
    """Make room for a new snapshot, retaining the newest rollback point."""
    snapshots = sorted(
        (
            p
            for p in backup_root.glob("*-pre-migration.vestrysnapshot")
            if re.fullmatch(r"\d{8}T\d{6}Z-pre-migration\.vestrysnapshot", p.name)
            and p.is_file()
            and not p.is_symlink()
        ),
        reverse=True,
    )
    if len(snapshots) < 2:
        return
    # The previous dump estimates the next one. Keep space for a staged
    # dump plus its archive and headroom for PostgreSQL WAL/checkpoints.
    target = 2 * snapshots[0].stat().st_size + 1024**3
    for stale in reversed(snapshots[1:]):
        if shutil.disk_usage(backup_root).free >= target:
            break
        stale.unlink(missing_ok=True)


def prune_local_snapshots(home: Path, *, keep: int = DEFAULT_BACKUP_RETENTION) -> None:
    backup_root = home / "backups"
    if not backup_root.exists():
        return
    snapshots = sorted(
        backup_root.glob(f"*{LOCAL_BACKUP_SUFFIX}"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for stale in snapshots[max(1, keep) :]:
        stale.unlink(missing_ok=True)


def backup_before_pending_migrations(
    home: Path,
    postgres: EmbeddedPostgres,
    runtime: PostgresRuntime,
    root: Path,
    *,
    app_version: str,
    existing_installation: bool,
    inspection: MigrationInspection | None = None,
) -> Path | None:
    if not existing_installation:
        return None
    inspection = inspection or inspect_migrations(postgres, runtime, root)
    if not inspection.backup_required:
        return None
    snapshot = create_snapshot(
        home,
        runtime,
        reason="pre-migration",
        app_version=app_version,
        include_portable_files=True,
    )
    prune_local_snapshots(home)
    return snapshot


def _read_passphrase() -> str:
    try:
        payload = json.loads(sys.stdin.read())
        passphrase = payload["passphrase"]
    except (KeyError, TypeError, ValueError) as exc:
        raise DesktopBackupError("Backup passphrase input is invalid") from exc
    if not isinstance(passphrase, str):
        raise DesktopBackupError("Backup passphrase input is invalid")
    return passphrase


def _run_with_postgres(home: Path):
    postgres = EmbeddedPostgres(home)
    runtime = postgres.ensure_running()
    return postgres, runtime


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Vestry desktop backup helper")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("export", "restore"):
        subparser = subparsers.add_parser(command)
        subparser.add_argument("--home", type=Path, required=True)
        subparser.add_argument("--app-version", required=True)
        subparser.add_argument(
            "--output" if command == "export" else "--input",
            type=Path,
            required=True,
        )
    verify = subparsers.add_parser("verify")
    verify.add_argument("--input", type=Path, required=True)
    verify.add_argument("--app-version", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    passphrase = _read_passphrase()

    def report_progress(stage: str) -> None:
        print(json.dumps({"event": "backup-progress", "stage": stage}), flush=True)

    try:
        if args.command == "verify":
            manifest = verify_encrypted_backup(
                args.input,
                passphrase=passphrase,
                current_app_version=args.app_version,
            )
            print(json.dumps({"ok": True, "created_at": manifest["created_at"]}))
            return 0

        home: Path = args.home.expanduser().resolve()
        _secure_directory(home)
        postgres, runtime = _run_with_postgres(home)
        try:
            if args.command == "export":
                output = export_encrypted_backup(
                    home,
                    runtime,
                    args.output,
                    passphrase=passphrase,
                    app_version=args.app_version,
                    on_progress=report_progress,
                )
                print(json.dumps({"ok": True, "path": str(output)}))
            else:
                recovery = restore_encrypted_backup(
                    home,
                    postgres,
                    runtime,
                    args.input,
                    passphrase=passphrase,
                    app_version=args.app_version,
                    on_progress=report_progress,
                )
                print(json.dumps({"ok": True, "recovery": str(recovery)}))
        finally:
            postgres.stop()
        return 0
    except DesktopBackupError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
