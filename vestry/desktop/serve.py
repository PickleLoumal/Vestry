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
    VESTRY_DESKTOP_READY port=<api_port>  # emitted after FastAPI startup
"""

from __future__ import annotations

import argparse
import atexit
import base64
import hmac
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

# Only config-free vestry modules may be imported at module scope. Importing
# anything that reaches ``vestry.config`` here (e.g. ``vestry.infrastructure``
# re-exports the LLM clients) freezes Settings before ``_export_environment``
# runs, so migrations silently target the default Docker DSN (port 5434)
# instead of the embedded PostgreSQL.
from vestry.desktop.embedded_pg import (
    EmbeddedPostgres,
    EmbeddedPostgresError,
)

_STARTUP_MONOTONIC_ENV = "VESTRY_DESKTOP_STARTED_AT_MONOTONIC"
DEFAULT_API_PORT = 8642
DEFAULT_PG_PORT = 5842
LEDGER_DB_NAME = "vestry_ledger"
RAG_DB_NAME = "vestry_rag"
_STATIC_ROOT_ENV = "VESTRY_DESKTOP_STATIC_ROOT"
_NO_SPA_ENV = "VESTRY_DESKTOP_NO_SPA"
_DESKTOP_STARTUP_COOKIE = "vestry_desktop_startup"

_SAFE_URL_PATH_SEGMENTS = {
    "accounts",
    "admin",
    "agents",
    "approve",
    "approve-all",
    "auth",
    "automation-runs",
    "automations",
    "budgets",
    "categories",
    "context",
    "feedback",
    "goals",
    "health",
    "history",
    "installments",
    "interactions",
    "items",
    "landing",
    "ledgers",
    "market",
    "me",
    "memory",
    "onboarding",
    "proposal-groups",
    "quant",
    "read-state",
    "reject",
    "sessions",
    "subscriptions",
    "transactions",
    "uploads",
    "user",
    "users",
}
_SAFE_CONTEXT_FIELDS = {
    "app": {"app_build", "app_identifier", "app_name", "app_version"},
    "device": {"arch", "brand", "family", "model"},
    "os": {"build", "kernel_version", "name", "version"},
    "runtime": {"name", "version"},
}
_SAFE_TAGS = {
    "app_version",
    "architecture",
    "build_sha",
    "error_code",
    "exit_code",
    "platform",
    "reason",
    "stage",
}


def _scrub_url(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        segments: list[str] = []
        for segment in filter(None, parsed.path.split("/")):
            safe_segment = (
                segment if segment.lower() in _SAFE_URL_PATH_SEGMENTS else ":id"
            )
            if safe_segment != ":id" or not segments or segments[-1] != ":id":
                segments.append(safe_segment)
        path = f"/{'/'.join(segments)}" if segments else "/"
        return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
    except ValueError:
        return None


def _scrub_file_reference(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    if value.startswith(("http://", "https://")):
        return _scrub_url(value)
    filename = value.replace("\\", "/").rsplit("/", 1)[-1]
    return f"app:///{filename}" if filename else None


def _safe_scalar_record(
    value: object,
    allowed_fields: set[str],
) -> dict[str, str | int | float | bool]:
    if not isinstance(value, dict):
        return {}
    return {
        key: field
        for key, field in value.items()
        if key in allowed_fields and isinstance(field, (str, int, float, bool))
    }


def _scrub_sentry_event(
    event: dict[str, Any], _hint: dict[str, Any]
) -> dict[str, Any] | None:
    """Reduce a Sentry event to a small, explicitly permitted crash schema."""
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled

    if not crash_reports_enabled():
        return None
    user = event.get("user")
    event["user"] = (
        {"id": user["id"]}
        if isinstance(user, dict) and isinstance(user.get("id"), str)
        else None
    )

    request = event.get("request")
    request_url = _scrub_url(request.get("url")) if isinstance(request, dict) else None
    event["request"] = {"url": request_url} if request_url else None

    safe_breadcrumbs: list[dict[str, Any]] = []
    breadcrumbs = event.get("breadcrumbs")
    if isinstance(breadcrumbs, list):
        for breadcrumb in breadcrumbs:
            if not isinstance(breadcrumb, dict):
                continue
            safe = {
                key: breadcrumb[key]
                for key in ("category", "level", "timestamp")
                if isinstance(breadcrumb.get(key), (str, int, float))
            }
            safe_breadcrumbs.append(safe)
    event["breadcrumbs"] = safe_breadcrumbs or None

    contexts = event.get("contexts")
    event["contexts"] = (
        {
            name: safe
            for name, fields in _SAFE_CONTEXT_FIELDS.items()
            if (safe := _safe_scalar_record(contexts.get(name), fields))
        }
        if isinstance(contexts, dict)
        else None
    )
    event["tags"] = _safe_scalar_record(event.get("tags"), _SAFE_TAGS) or None

    safe_values: list[dict[str, Any]] = []
    exception = event.get("exception")
    values = exception.get("values") if isinstance(exception, dict) else None
    if isinstance(values, list):
        for value in values:
            if not isinstance(value, dict):
                continue
            exception_type = value.get("type")
            safe_value: dict[str, Any] = {
                "type": exception_type if isinstance(exception_type, str) else "Error",
                "value": "Application error",
            }
            stacktrace = value.get("stacktrace")
            frames = stacktrace.get("frames") if isinstance(stacktrace, dict) else None
            if isinstance(frames, list):
                safe_frames: list[dict[str, Any]] = []
                for frame in frames:
                    if not isinstance(frame, dict):
                        continue
                    safe_frame: dict[str, Any] = {}
                    filename = _scrub_file_reference(
                        frame.get("filename") or frame.get("abs_path")
                    )
                    if filename:
                        safe_frame["filename"] = filename
                    for key in ("function", "module", "lineno", "colno", "in_app"):
                        field = frame.get(key)
                        if isinstance(field, (str, int, bool)):
                            safe_frame[key] = field
                    safe_frames.append(safe_frame)
                safe_value["stacktrace"] = {"frames": safe_frames}
            safe_values.append(safe_value)
    event["exception"] = {"values": safe_values} if safe_values else None

    if event.get("message") or isinstance(event.get("logentry"), dict):
        event["message"] = "Application error"
    for key in (
        "extra",
        "fingerprint",
        "logentry",
        "logger",
        "modules",
        "server_name",
        "threads",
        "transaction",
    ):
        event.pop(key, None)
    return event


def _init_sentry() -> None:
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return
    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "beta"),
        release=os.environ.get("SENTRY_RELEASE") or None,
        auto_session_tracking=False,
        enable_logs=False,
        profiles_sample_rate=0,
        send_client_reports=False,
        send_default_pii=False,
        traces_sample_rate=0,
        include_local_variables=False,
        before_send=_scrub_sentry_event,
    )


def _capture_exception(exc: BaseException, *, stage: str) -> None:
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled

    if not crash_reports_enabled() or not os.environ.get("SENTRY_DSN", "").strip():
        return
    import sentry_sdk

    with sentry_sdk.push_scope() as scope:
        scope.set_tag("stage", stage)
        sentry_sdk.capture_exception(exc)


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


def _ensure_provider_credential_key(home: Path) -> str:
    """Stable installation key for encrypting user-owned provider credentials."""
    key_file = home / "provider_credential_key"
    if key_file.exists():
        value = key_file.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    key_file.write_text(value + "\n", encoding="utf-8")
    key_file.chmod(0o600)
    return value


def _export_environment(
    home: Path,
    ledger_dsn: str | None,
    rag_dsn: str | None,
) -> None:
    env = os.environ
    cache_root = home / "cache"
    runtime_directories = {
        "VESTRY_USER_UPLOAD_ROOT": home / "uploads",
        "VESTRY_AUTOMATION_ROOT": home / "automations",
        "VESTRY_SCOUT_MEMORY_ROOT": home / "scout-memory",
        "MPLCONFIGDIR": cache_root / "matplotlib",
        "XDG_CACHE_HOME": cache_root / "xdg",
        "NUMBA_CACHE_DIR": cache_root / "numba",
        "JOBLIB_TEMP_FOLDER": cache_root / "joblib",
    }
    for directory in runtime_directories.values():
        directory.mkdir(parents=True, exist_ok=True)

    env["VESTRY_RUNTIME_MODE"] = "local_app"
    env.setdefault("VESTRY_DATA_HOME", str(home))
    if ledger_dsn:
        env["LEDGER_DB_LOCAL_DSN"] = ledger_dsn
    if rag_dsn:
        env["RAG_DB_LOCAL_DSN"] = rag_dsn
    env.setdefault("VESTRY_SESSION_SECRET", _ensure_session_secret(home))
    env.setdefault(
        "VESTRY_PROVIDER_CREDENTIAL_KEY",
        _ensure_provider_credential_key(home),
    )
    for variable, directory in runtime_directories.items():
        env.setdefault(variable, str(directory))
    # The Python sidecar is headless. Explicitly selecting the non-interactive
    # backend avoids probing or importing the bundled Tk GUI stack.
    env.setdefault("MPLBACKEND", "Agg")
    # Desktop runs without Jaeger; silence the OTLP exporter by default.
    env.setdefault("OTEL_EXPORTER_OTLP_ENDPOINT", "")


def _run_migrations(root: Path) -> None:
    from alembic.config import Config as AlembicConfig

    from alembic import command

    config = AlembicConfig(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    command.upgrade(config, "head")


def _run_migrations_with_rollback(
    root: Path,
    home: Path,
    postgres: Any,
    runtime: Any,
    snapshot: Path | None,
) -> None:
    try:
        _run_migrations(root)
    except Exception as migration_error:
        if snapshot is not None:
            try:
                from vestry.desktop.backups import restore_snapshot

                restore_snapshot(home, postgres, runtime, snapshot)
                _announce(
                    "VESTRY_DESKTOP_MIGRATION_ROLLED_BACK",
                    file=snapshot.name,
                )
            except Exception as rollback_error:
                raise RuntimeError(
                    "Database migration failed and the automatic snapshot "
                    "could not be restored"
                ) from rollback_error
        raise migration_error


def _announce(tag: str, **fields: object) -> None:
    payload = " ".join(f"{key}={value}" for key, value in fields.items())
    print(f"{tag} {payload}".strip(), flush=True)


def _announce_startup_stage(stage: str, *, started_at: float) -> None:
    elapsed_ms = max(0, round((time.monotonic() - started_at) * 1000))
    _announce(
        "VESTRY_DESKTOP_STAGE",
        stage=stage,
        elapsed_ms=elapsed_ms,
    )


def install_desktop_startup_guard(app: Any) -> None:
    """Require the Electron-issued session token for every non-probe request."""
    from fastapi import Request
    from fastapi.responses import JSONResponse

    expected = os.environ.get("VESTRY_DESKTOP_STARTUP_TOKEN", "")
    if not expected:
        raise RuntimeError("VESTRY_DESKTOP_STARTUP_TOKEN is required in local app mode")

    @app.middleware("http")
    async def require_desktop_startup_token(request: Request, call_next: Any) -> Any:
        if request.url.path in {"/health", "/ready"}:
            return await call_next(request)
        supplied = request.cookies.get(_DESKTOP_STARTUP_COOKIE, "")
        if not supplied or not hmac.compare_digest(supplied, expected):
            from vestry.desktop.mobile_access import (
                authenticate_device,
                device_token_allowed,
            )

            if (
                device_token_allowed(request.method, request.url.path)
                and authenticate_device(request.headers.get("authorization"))
                is not None
            ):
                return await call_next(request)
            return JSONResponse(
                status_code=403,
                content={"detail": "Desktop startup authorization required"},
            )
        return await call_next(request)


def create_desktop_app():
    """Create the API in the Uvicorn worker after the parent exports its env."""
    from vestry.desktop.spa import mount_spa

    _init_sentry()
    from vestry.presentation.app import app

    if os.environ.get(_NO_SPA_ENV) != "1":
        static_root = Path(
            os.environ.get(_STATIC_ROOT_ENV, backend_root() / "frontend" / "dist")
        )
        try:
            mount_spa(app, static_root)
        except FileNotFoundError as exc:
            print(f"VESTRY_DESKTOP_WARN stage=spa error={exc}", flush=True)
    # Install this last so it remains the outer authorization boundary even
    # when SPA navigation middleware serves index.html before API routing.
    install_desktop_startup_guard(app)
    from vestry.desktop.mobile_access import install_mobile_listener

    install_mobile_listener(app)
    return app


def main(argv: list[str] | None = None) -> int:
    startup_started_at = time.monotonic()
    os.environ[_STARTUP_MONOTONIC_ENV] = str(startup_started_at)
    args = parse_args(argv)
    home: Path = args.home.expanduser()
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    home.chmod(0o700)
    root = backend_root()
    os.chdir(root)
    _init_sentry()

    ledger_dsn: str | None = None
    rag_dsn: str | None = None
    postgres: EmbeddedPostgres | None = None
    existing_installation = (home / "pgdata" / "PG_VERSION").exists()

    if not args.no_embedded_pg:
        try:
            postgres = EmbeddedPostgres(home, preferred_port=args.pg_port)
            runtime = postgres.ensure_running()
        except EmbeddedPostgresError as exc:
            _capture_exception(exc, stage="postgres")
            print(f"VESTRY_DESKTOP_FATAL stage=postgres error={exc}", flush=True)
            return 1
        atexit.register(postgres.stop)

        postgres.ensure_database(runtime, LEDGER_DB_NAME)
        postgres.ensure_database(runtime, RAG_DB_NAME)
        postgres.ensure_extension(runtime, RAG_DB_NAME, "vector")
        if not postgres.ensure_extension(runtime, RAG_DB_NAME, "pgcrypto"):
            print(
                "VESTRY_DESKTOP_FATAL stage=postgres "
                "error=required extension pgcrypto is unavailable in vestry_rag",
                flush=True,
            )
            return 1
        if not postgres.ensure_extension(runtime, LEDGER_DB_NAME, "pg_trgm"):
            print(
                "VESTRY_DESKTOP_FATAL stage=postgres "
                "error=required extension pg_trgm is unavailable in vestry_ledger",
                flush=True,
            )
            return 1
        if not postgres.ensure_extension(runtime, RAG_DB_NAME, "pg_trgm"):
            print(
                "VESTRY_DESKTOP_FATAL stage=postgres "
                "error=required extension pg_trgm is unavailable in vestry_rag",
                flush=True,
            )
            return 1

        ledger_dsn = runtime.dsn(LEDGER_DB_NAME)
        rag_dsn = runtime.dsn(RAG_DB_NAME)
        _announce(
            "VESTRY_DESKTOP_PG_READY",
            port=runtime.port,
            reused=str(runtime.reused_existing).lower(),
        )
        _announce_startup_stage("postgres_ready", started_at=startup_started_at)

    if "vestry.config" in sys.modules:
        # Settings materialized before the local DSNs were exported: migrations
        # would silently target the wrong database. Fail loudly instead.
        print(
            "VESTRY_DESKTOP_FATAL stage=env "
            "error=vestry.config imported before environment export; "
            "a module-scope import in vestry.desktop.serve reaches Settings",
            flush=True,
        )
        return 1

    _export_environment(home, ledger_dsn, rag_dsn)

    snapshot: Path | None = None
    if postgres is not None:
        try:
            from vestry.desktop.backups import backup_before_pending_migrations

            snapshot = backup_before_pending_migrations(
                home,
                postgres,
                runtime,
                root,
                app_version=os.environ.get("VESTRY_DESKTOP_BUILD_ID", "development"),
                existing_installation=existing_installation,
            )
            if snapshot is not None:
                _announce("VESTRY_DESKTOP_BACKUP_CREATED", file=snapshot.name)
            _announce_startup_stage("backup_checked", started_at=startup_started_at)
        except Exception as exc:
            _capture_exception(exc, stage="backup")
            print(f"VESTRY_DESKTOP_FATAL stage=backup error={exc}", flush=True)
            return 1

    try:
        _run_migrations_with_rollback(
            root,
            home,
            postgres,
            runtime,
            snapshot,
        )
    except Exception as exc:  # pragma: no cover - surfaced to Electron
        _capture_exception(exc, stage="migrations")
        print(f"VESTRY_DESKTOP_FATAL stage=migrations error={exc}", flush=True)
        return 1
    _announce_startup_stage("migrations_complete", started_at=startup_started_at)

    # Environment is final — safe to materialize Settings now.
    import uvicorn

    os.environ[_STATIC_ROOT_ENV] = str(args.static or (root / "frontend" / "dist"))
    os.environ[_NO_SPA_ENV] = "1" if args.no_spa else "0"

    # The renderer proxy and Electron main process share one fixed API-port
    # contract. Silently drifting to the next free port leaves the UI talking
    # to an obsolete listener and produces a permanent white screen. Port
    # ownership/replacement is handled by SidecarManager before this process
    # starts, so a bind conflict must fail visibly instead of changing ports.
    api_port = args.port
    os.environ["VESTRY_DESKTOP_API_PORT"] = str(api_port)

    dev_reload = os.environ.get("VESTRY_DESKTOP_DEV") == "1"
    _announce_startup_stage("uvicorn_starting", started_at=startup_started_at)
    uvicorn.run(
        "vestry.desktop.serve:create_desktop_app",
        factory=True,
        host="127.0.0.1",
        port=api_port,
        log_level="info",
        reload=dev_reload,
        reload_dirs=(
            [str(root / "vestry"), str(root / "scripts")] if dev_reload else None
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
