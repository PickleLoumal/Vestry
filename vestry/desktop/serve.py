"""Desktop launcher: embedded PostgreSQL + migrations + uvicorn + SPA.

Run by the Electron main process as the single backend sidecar:

    python -m vestry.desktop.serve --home "~/Library/Application Support/Vestry"

Boot sequence:

1. Provision/start embedded PostgreSQL (pgvector) under ``<home>/pgdata``.
2. Create ``vestry_ledger`` / ``vestry_rag`` databases + extensions.
3. Export the environment expected by ``vestry.config.Settings``
   (``VESTRY_RUNTIME_MODE=local_app``, local DSNs, session secret, ...).
4. Apply Alembic migrations to the ledger database.
5. Create the FastAPI app, mount the built SPA, and serve on 127.0.0.1.

Environment must be fully exported *before* any ``vestry.*`` import —
``Settings`` is materialized at import time — hence the local imports.

Stdout protocol (consumed by the Electron main process):

    VESTRY_DESKTOP_PG_READY port=<pg_port>
    VESTRY_DESKTOP_READY port=<api_port>
"""

from __future__ import annotations

import argparse
import atexit
import os
import secrets
import sys
from pathlib import Path

from vestry.desktop.embedded_pg import (
    EmbeddedPostgres,
    EmbeddedPostgresError,
    pick_port,
)

DEFAULT_API_PORT = 8642
DEFAULT_PG_PORT = 5842
LEDGER_DB_NAME = "vestry_ledger"
RAG_DB_NAME = "vestry_rag"


def default_home() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Vestry"
    return Path.home() / ".vestry"


def backend_root() -> Path:
    """Directory containing the ``vestry`` package, ``alembic/``, etc."""
    return Path(__file__).resolve().parents[2]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Vestry desktop backend sidecar")
    parser.add_argument(
        "--home",
        type=Path,
        default=default_home(),
        help="Writable data directory (pgdata, uploads, secrets).",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_API_PORT)
    parser.add_argument("--pg-port", type=int, default=DEFAULT_PG_PORT)
    parser.add_argument(
        "--static",
        type=Path,
        default=None,
        help="Built frontend directory (defaults to <repo>/frontend/dist).",
    )
    parser.add_argument(
        "--no-embedded-pg",
        action="store_true",
        help=(
            "Skip embedded PostgreSQL and use the DSNs already present in "
            "the environment (dev escape hatch for the Docker database)."
        ),
    )
    parser.add_argument(
        "--no-spa",
        action="store_true",
        help="Do not mount the static frontend (API only).",
    )
    return parser.parse_args(argv)


def _ensure_session_secret(home: Path) -> str:
    """Stable per-install secret so session cookies survive restarts."""
    secret_file = home / "session_secret"
    if secret_file.exists():
        secret = secret_file.read_text(encoding="utf-8").strip()
        if secret:
            return secret
    secret = secrets.token_urlsafe(48)
    secret_file.write_text(secret + "\n", encoding="utf-8")
    secret_file.chmod(0o600)
    return secret


def _export_environment(
    home: Path,
    ledger_dsn: str | None,
    rag_dsn: str | None,
) -> None:
    env = os.environ
    env["VESTRY_RUNTIME_MODE"] = "local_app"
    if ledger_dsn:
        env["LEDGER_DB_LOCAL_DSN"] = ledger_dsn
    if rag_dsn:
        env["RAG_DB_LOCAL_DSN"] = rag_dsn
    env.setdefault("VESTRY_SESSION_SECRET", _ensure_session_secret(home))
    env.setdefault("VESTRY_USER_UPLOAD_ROOT", str(home / "uploads"))
    env.setdefault("VESTRY_AUTOMATION_ROOT", str(home / "automations"))
    # Desktop runs without Jaeger; silence the OTLP exporter by default.
    env.setdefault("OTEL_EXPORTER_OTLP_ENDPOINT", "")


def _run_migrations(root: Path) -> None:
    from alembic.config import Config as AlembicConfig

    from alembic import command

    config = AlembicConfig(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(config, "head")


def _announce(tag: str, **fields: object) -> None:
    payload = " ".join(f"{key}={value}" for key, value in fields.items())
    print(f"{tag} {payload}".strip(), flush=True)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    home: Path = args.home.expanduser()
    home.mkdir(parents=True, exist_ok=True)
    root = backend_root()
    os.chdir(root)

    ledger_dsn: str | None = None
    rag_dsn: str | None = None
    postgres: EmbeddedPostgres | None = None

    if not args.no_embedded_pg:
        try:
            postgres = EmbeddedPostgres(home, preferred_port=args.pg_port)
            runtime = postgres.ensure_running()
        except EmbeddedPostgresError as exc:
            print(f"VESTRY_DESKTOP_FATAL stage=postgres error={exc}", flush=True)
            return 1
        atexit.register(postgres.stop)

        postgres.ensure_database(runtime, LEDGER_DB_NAME)
        postgres.ensure_database(runtime, RAG_DB_NAME)
        postgres.ensure_extension(runtime, RAG_DB_NAME, "vector")
        postgres.ensure_extension(runtime, RAG_DB_NAME, "pgcrypto")

        ledger_dsn = runtime.dsn(LEDGER_DB_NAME)
        rag_dsn = runtime.dsn(RAG_DB_NAME)
        _announce(
            "VESTRY_DESKTOP_PG_READY",
            port=runtime.port,
            reused=str(runtime.reused_existing).lower(),
        )

    _export_environment(home, ledger_dsn, rag_dsn)

    try:
        _run_migrations(root)
    except Exception as exc:  # pragma: no cover - surfaced to Electron
        print(f"VESTRY_DESKTOP_FATAL stage=migrations error={exc}", flush=True)
        return 1

    # Environment is final — safe to materialize Settings now.
    import uvicorn

    from vestry.desktop.spa import mount_spa
    from vestry.presentation.app import create_app

    app = create_app()

    if not args.no_spa:
        static_root = args.static or (root / "frontend" / "dist")
        try:
            mount_spa(app, static_root)
        except FileNotFoundError as exc:
            print(f"VESTRY_DESKTOP_WARN stage=spa error={exc}", flush=True)

    api_port = pick_port(args.port)
    _announce("VESTRY_DESKTOP_READY", port=api_port)

    uvicorn.run(app, host="127.0.0.1", port=api_port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
