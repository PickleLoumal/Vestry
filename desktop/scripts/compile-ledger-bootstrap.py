"""Compile the desktop's empty ledger from its actual Alembic history."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.desktop.serve import LEDGER_DB_NAME, _export_environment, _run_migrations


def compile_bootstrap(root: Path, working_dir: Path) -> None:
    with tempfile.TemporaryDirectory(dir=working_dir) as tmp:
        home = Path(tmp)
        postgres = EmbeddedPostgres(home, preferred_port=28143)
        runtime = postgres.ensure_running()
        try:
            postgres.ensure_database(runtime, LEDGER_DB_NAME)
            dsn = runtime.dsn(LEDGER_DB_NAME)
            _export_environment(home, dsn, None)
            from vestry.config import settings

            if settings.ledger_db_dsn != dsn or settings.ledger_db_schema not in (
                None,
                "public",
            ):
                raise ValueError(
                    "The bootstrap compiler requires its isolated public schema"
                )
            _run_migrations(root)
            args = [
                "-h",
                runtime.host,
                "-p",
                str(runtime.port),
                "-U",
                runtime.user,
                "-d",
                LEDGER_DB_NAME,
            ]
            env = {**os.environ, "PGPASSWORD": runtime.password, "PGTZ": "UTC"}

            def sql(query: str) -> list[str]:
                return subprocess.check_output(
                    [
                        runtime.bin_dir / "psql",
                        *args,
                        "-XAt",
                        "-v",
                        "ON_ERROR_STOP=1",
                        "-c",
                        query,
                    ],
                    env=env,
                    text=True,
                ).splitlines()

            # Preserve the schema and its seed rows. Allocate ledger and FX IDs
            # at installation time.
            identities = sql("SELECT id FROM ledgers ORDER BY id") + sql(
                "SELECT id FROM fx_rates ORDER BY base_currency, quote_currency"
            )
            timestamps = sql(
                "SELECT created_at::text FROM ledgers "
                "UNION SELECT created_at::text FROM fx_rates"
            )
            bindings = {
                f"'{value}'": f"current_setting('vestry.seed_{i}')::uuid"
                for i, value in enumerate(identities)
            }
            bindings.update(
                {f"'{value}'": "transaction_timestamp()" for value in timestamps}
            )
            dump = subprocess.check_output(
                [
                    runtime.bin_dir / "pg_dump",
                    *args,
                    "--inserts",
                ],
                env=env,
                text=True,
            )
            # Database dumps refer to cluster roles in grants and row-security
            # policies. initdb already created the owner with a per-install password.
            roles = subprocess.check_output(
                [
                    runtime.bin_dir / "pg_dumpall",
                    *args[:-2],
                    "--roles-only",
                    "--no-role-passwords",
                ],
                env=env,
                text=True,
            )
            lines = [
                line
                for line in roles.splitlines()
                if line != f"CREATE ROLE {runtime.user};"
                and not line.startswith(f"ALTER ROLE {runtime.user} WITH ")
            ]
            lines += [
                f"SELECT set_config('vestry.seed_{i}', gen_random_uuid()::text, true);"
                for i in range(len(identities))
            ]
            replaced = set()
            for line in dump.splitlines():
                if line.startswith("INSERT INTO "):
                    for literal, expression in bindings.items():
                        if literal in line:
                            line = line.replace(literal, expression)
                            replaced.add(literal)
                lines.append(line)
            if replaced != bindings.keys():
                raise ValueError(
                    "Unresolved installation-specific values in the ledger snapshot"
                )
            (root / "ledger-bootstrap.sql").write_text(
                "\n".join(lines) + "\n", encoding="utf-8"
            )
        finally:
            postgres.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", type=Path)
    parser.add_argument("working_dir", type=Path)
    args = parser.parse_args()
    compile_bootstrap(args.backend.resolve(), args.working_dir)
