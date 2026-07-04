"""One-shot import: copy the web-dev Docker databases into the desktop app's
embedded PostgreSQL.

    python scripts/desktop_import_webdev.py [--home PATH] [--yes]

Copies, in order:

1. ``vestry_ledger``  from Docker container ``vestry-ledger-db``  (port 5434)
2. ``vestry_rag``     from Docker container ``vestry-pgvector``   (port 5433)
3. ``data/user_uploads/`` (avatars) -> ``<home>/uploads/``

The destination databases are DROPPED and recreated, so anything already in
the desktop app's local databases is replaced by the web-dev state.

Quit the Vestry desktop app first: the script refuses to touch an embedded
PostgreSQL instance it did not start itself (the sidecar owns it while the
app is running, and a live backend would fight the restore).

``CREATE EXTENSION pgcrypto`` lines are stripped from the dumps — the
embedded pgembed PostgreSQL 17 does not ship pgcrypto, and gen_random_uuid()
is core since PG13 so nothing in the schema actually needs it.
"""

from __future__ import annotations

import argparse
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NoReturn

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from vestry.desktop.embedded_pg import (  # noqa: E402
    EmbeddedPostgres,
    EmbeddedPostgresError,
    PostgresRuntime,
)

SOURCES = (
    # (docker container, database name)
    ("vestry-ledger-db", "vestry_ledger"),
    ("vestry-pgvector", "vestry_rag"),
)

VERIFY_TABLES = {
    "vestry_ledger": ("user_profiles", "accounts", "transactions"),
    "vestry_rag": ("rag_conversations",),
}


def default_home() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
        return base / "Vestry-Dev"
    return Path.home() / ".vestry-dev"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--home",
        type=Path,
        default=default_home(),
        help="Desktop data home (default: the dev-run home, Vestry-Dev).",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation prompt.",
    )
    return parser.parse_args()


def fail(message: str) -> NoReturn:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def check_docker_container(name: str) -> None:
    result = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", name],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or result.stdout.strip() != "true":
        fail(
            f"Docker container '{name}' is not running. "
            "Start the web-dev databases first (just docker-start)."
        )


def dump_database(container: str, database: str, out_path: Path) -> None:
    """docker exec pg_dump -> plain SQL file with pgcrypto lines stripped."""
    with out_path.open("w", encoding="utf-8") as out:
        process = subprocess.Popen(
            [
                "docker",
                "exec",
                container,
                "pg_dump",
                "-U",
                "vestry",
                "--no-owner",
                "--no-privileges",
                database,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert process.stdout is not None
        for line in process.stdout:
            # Embedded PG has no pgcrypto; gen_random_uuid() is core in PG17.
            if "EXTENSION" in line and "pgcrypto" in line:
                continue
            out.write(line)
        stderr = process.communicate()[1]
        if process.returncode != 0:
            fail(f"pg_dump of {database} failed: {stderr.strip()}")


def run_psql(
    runtime: PostgresRuntime,
    database: str,
    *,
    sql: str | None = None,
    sql_file: Path | None = None,
    single_transaction: bool = False,
) -> str:
    cmd = [
        str(runtime.bin_dir / "psql"),
        "-h",
        runtime.host,
        "-p",
        str(runtime.port),
        "-U",
        runtime.user,
        "-d",
        database,
        "-v",
        "ON_ERROR_STOP=1",
        "-q",
        "-At",
    ]
    if single_transaction:
        cmd.append("--single-transaction")
    if sql is not None:
        cmd += ["-c", sql]
    if sql_file is not None:
        cmd += ["-f", str(sql_file)]
    env = dict(os.environ)
    if runtime.password:
        env["PGPASSWORD"] = runtime.password
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        fail(f"psql failed on {database}: {result.stderr.strip()[:2000]}")
    return result.stdout.strip()


def import_database(
    runtime: PostgresRuntime,
    container: str,
    database: str,
    scratch: Path,
) -> None:
    dump_path = scratch / f"{database}.sql"
    print(f"-> dumping {database} from {container} ...")
    dump_database(container, database, dump_path)
    size_mb = dump_path.stat().st_size / (1024 * 1024)
    print(f"   dump ready ({size_mb:.1f} MB)")

    print(f"-> recreating {database} on embedded PostgreSQL ...")
    run_psql(runtime, "postgres", sql=f'DROP DATABASE IF EXISTS "{database}"')
    run_psql(runtime, "postgres", sql=f'CREATE DATABASE "{database}"')

    print(f"-> restoring {database} ...")
    run_psql(runtime, database, sql_file=dump_path, single_transaction=True)

    for table in VERIFY_TABLES.get(database, ()):
        count = run_psql(runtime, database, sql=f'SELECT COUNT(*) FROM "{table}"')
        print(f"   {database}.{table}: {count} rows")


def copy_uploads(home: Path) -> None:
    source = REPO_ROOT / "data" / "user_uploads"
    if not source.is_dir():
        print("-> no web-dev uploads directory, skipping avatars")
        return
    target = home / "uploads"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, dirs_exist_ok=True)
    print(f"-> uploads copied to {target}")


def main() -> int:
    args = parse_args()
    home: Path = args.home.expanduser()

    for container, _ in SOURCES:
        check_docker_container(container)

    if not args.yes:
        print(
            "This REPLACES the desktop app databases in\n"
            f"  {home}\n"
            "with the current web-dev Docker data. Quit the Vestry desktop "
            "app before continuing."
        )
        answer = input("Proceed? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("Aborted.")
            return 1

    try:
        postgres = EmbeddedPostgres(home)
        runtime = postgres.ensure_running()
    except EmbeddedPostgresError as exc:
        fail(str(exc))

    if runtime.reused_existing:
        fail(
            "The embedded PostgreSQL is already running — the desktop app "
            "still owns it. Quit the Vestry app (Cmd+Q) and rerun."
        )
    atexit.register(postgres.stop)

    with tempfile.TemporaryDirectory(prefix="vestry-import-") as scratch_dir:
        scratch = Path(scratch_dir)
        for container, database in SOURCES:
            import_database(runtime, container, database, scratch)

    copy_uploads(home)

    print(
        "\nDone. Start the app with 'just vestry' and log in with the same "
        "Supabase account — your web profile and data will be there."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
