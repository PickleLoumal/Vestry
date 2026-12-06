"""Desktop launcher: embedded PostgreSQL + migrations + uvicorn + SPA.

Run by the Electron main process as the single backend sidecar:

    python -m vestry.desktop.serve --home "~/Library/Application Support/Vestry"

Boot sequence:

1. Provision/start embedded PostgreSQL under ``<home>/pgdata``.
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
import base64
import hmac
import os
import secrets
import signal
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

# Only config-free vestry modules may be imported at module scope. Importing
# anything that reaches ``vestry.config`` here (e.g. ``vestry.infrastructure``
# re-exports the LLM clients) freezes Settings before ``_export_environment``
# runs, so migrations silently target the default Docker DSN (port 5434)
# instead of the embedded PostgreSQL.
from vestry.desktop.embedded_pg import (
    EmbeddedPostgres,
    EmbeddedPostgresError,
)
from vestry.desktop.sentry import enrich_sentry_event, structure_sentry_breadcrumb

_STARTUP_MONOTONIC_ENV = "VESTRY_DESKTOP_STARTED_AT_MONOTONIC"
DEFAULT_API_PORT = 8642
DEFAULT_PG_PORT = 5842
LEDGER_DB_NAME = "vestry_ledger"
RUNTIME_DB_NAME = "vestry_rag"
_STATIC_ROOT_ENV = "VESTRY_DESKTOP_STATIC_ROOT"
_NO_SPA_ENV = "VESTRY_DESKTOP_NO_SPA"
_PARENT_PIPE_ENV = "VESTRY_DESKTOP_PARENT_PIPE"
_PARENT_PIPE_SHUTDOWN_SECONDS = 25.0
_DESKTOP_STARTUP_COOKIE = "vestry_desktop_startup"


def _init_sentry() -> None:
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return
    import sentry_sdk

    # Packaged Uvicorn loads its factory in the launcher process. A spawned
    # reload worker starts with its own client.
    if sentry_sdk.is_initialized():
        return

    from sentry_sdk.integrations.logging import LoggingIntegration

    from vestry.infrastructure.sentry_event_policy import (
        ReportingHttpTransport,
        before_send,
    )
    from vestry.infrastructure.sentry_telemetry import (
        aggregate_sentry_metric,
        sample_runtime_trace,
    )

    sentry_sdk.init(
        dsn=dsn,
        transport=ReportingHttpTransport,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "beta"),
        release=os.environ.get("SENTRY_RELEASE") or None,
        # Warnings stay in breadcrumbs. The operation that ultimately fails logs ERROR.
        integrations=[LoggingIntegration(sentry_logs_level=None)],
        sample_rate=1.0,
        auto_session_tracking=False,
        enable_logs=False,
        profiles_sample_rate=0,
        send_client_reports=True,
        send_default_pii=False,
        traces_sampler=sample_runtime_trace,
        trace_propagation_targets=[],
        include_local_variables=False,
        attach_stacktrace=True,
        max_request_body_size="never",
        max_breadcrumbs=100,
        max_value_length=16384,
        before_send=before_send,
        before_breadcrumb=structure_sentry_breadcrumb,
        before_send_transaction=enrich_sentry_event,
        before_send_metric=aggregate_sentry_metric,
    )


def _capture_exception(exc: BaseException, *, stage: str) -> None:
    marker = ""
    try:
        import sentry_sdk
        from sentry_sdk.utils import event_from_exception

        from vestry.infrastructure.sentry_event_policy import DeliveryReceipt

        if sentry_sdk.is_initialized():
            receipt = DeliveryReceipt()
            event, hint = event_from_exception(
                exc, client_options=sentry_sdk.get_client().options
            )
            hint["vestry_delivery_receipt"] = receipt
            sentry_sdk.capture_event(event, hint=hint, tags={"stage": stage})
            sentry_sdk.flush(timeout=5)
            if receipt.confirmed():
                marker = " sentry_reported=1"
    except Exception:
        # Electron owns the fallback whenever delivery cannot be verified.
        pass
    message = " ".join(str(exc).splitlines())
    print(f"VESTRY_DESKTOP_FATAL stage={stage}{marker} error={message}", flush=True)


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
    runtime_dsn: str | None,
) -> None:
    env = os.environ
    cache_root = home / "cache"
    runtime_directories = {
        "VESTRY_USER_UPLOAD_ROOT": home / "uploads",
        "VESTRY_AUTOMATION_ROOT": home / "automations",
        "VESTRY_MEMORY_ROOT": home / "memory",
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
    if runtime_dsn:
        env["RUNTIME_DB_LOCAL_DSN"] = runtime_dsn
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
    # Executing revision scripts does not use autogeneration metadata.
    config.attributes["target_metadata"] = None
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
        request.state.desktop_startup_authenticated = True
        return await call_next(request)


def _start_parent_pipe_watchdog() -> None:
    """Shut down through Uvicorn when the owning Electron process disappears."""
    if os.environ.get(_PARENT_PIPE_ENV) != "1":
        return

    backend_pid = os.getpid()

    def force_exit_after_deadline() -> None:
        time.sleep(_PARENT_PIPE_SHUTDOWN_SECONDS)
        os.kill(backend_pid, signal.SIGKILL)

    def watch_parent_pipe() -> None:
        while os.read(sys.stdin.fileno(), 1):
            pass
        threading.Thread(
            target=force_exit_after_deadline,
            name="vestry-desktop-shutdown-deadline",
            daemon=True,
        ).start()
        os.kill(backend_pid, signal.SIGTERM)

    threading.Thread(
        target=watch_parent_pipe,
        name="vestry-desktop-parent-pipe",
        daemon=True,
    ).start()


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
    from vestry.desktop.lifecycle import install_runtime_admission
    from vestry.desktop.mobile_access import install_mobile_listener

    install_runtime_admission(app)
    install_mobile_listener(app)
    _start_parent_pipe_watchdog()
    return app


def main(argv: list[str] | None = None) -> int:
    from vestry.desktop.lifecycle import admission

    with ExitStack() as owners:
        if os.environ.get("VESTRY_DESKTOP_LIFECYCLE") == "1":
            # Before Uvicorn takes signal ownership, finish the current database
            # operation and unwind normally, including migration rollback.
            previous = signal.signal(
                signal.SIGTERM, lambda *_: admission.begin_shutdown()
            )
            owners.callback(signal.signal, signal.SIGTERM, previous)
        return _run(argv, owners)


def _run(argv: list[str] | None, owners: ExitStack) -> int:
    from vestry.desktop.lifecycle import admission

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
    runtime_dsn: str | None = None
    postgres: EmbeddedPostgres | None = None
    runtime: Any = None
    ledger_created = False
    existing_installation = (home / "pgdata" / "PG_VERSION").exists()

    if admission.draining:
        return 0
    if not args.no_embedded_pg:
        try:
            postgres = EmbeddedPostgres(home, preferred_port=args.pg_port)

            def stop_postgres():
                remaining = (
                    max(0.1, admission.deadline - time.monotonic())
                    if admission.deadline
                    else 5.0
                )
                postgres.stop(timeout_seconds=remaining, force=False)

            owners.callback(stop_postgres)
            runtime = postgres.ensure_running()
        except EmbeddedPostgresError as exc:
            _capture_exception(exc, stage="postgres")
            return 1
        if admission.draining:
            return 0

        ledger_created = postgres.ensure_database(runtime, LEDGER_DB_NAME)
        postgres.ensure_database(runtime, RUNTIME_DB_NAME)
        if not postgres.ensure_extension(runtime, RUNTIME_DB_NAME, "pgcrypto"):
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
        if not postgres.ensure_extension(runtime, RUNTIME_DB_NAME, "pg_trgm"):
            print(
                "VESTRY_DESKTOP_FATAL stage=postgres "
                "error=required extension pg_trgm is unavailable in vestry_rag",
                flush=True,
            )
            return 1

        ledger_dsn = runtime.dsn(LEDGER_DB_NAME)
        runtime_dsn = runtime.dsn(RUNTIME_DB_NAME)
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

    _export_environment(home, ledger_dsn, runtime_dsn)

    if admission.draining:
        return 0

    snapshot: Path | None = None
    migration_inspection = None
    if postgres is not None:
        try:
            from vestry.config import settings
            from vestry.desktop.backups import (
                backup_before_pending_migrations,
                inspect_migrations,
            )

            bootstrap = root / "ledger-bootstrap.sql"
            if (
                not existing_installation
                and ledger_created
                and settings.ledger_db_schema in (None, "public")
                and bootstrap.is_file()
            ):
                try:
                    postgres.install_ledger_bootstrap(
                        runtime, LEDGER_DB_NAME, bootstrap
                    )
                except Exception as exc:
                    _capture_exception(exc, stage="migrations")
                    return 1
                _announce_startup_stage(
                    "ledger_initialized", started_at=startup_started_at
                )
            migration_inspection = inspect_migrations(
                postgres, runtime, root, ledger_schema=settings.ledger_db_schema
            )
            snapshot = backup_before_pending_migrations(
                home,
                postgres,
                runtime,
                root,
                app_version=os.environ.get("VESTRY_DESKTOP_BUILD_ID", "development"),
                existing_installation=existing_installation,
                inspection=migration_inspection,
            )
            if snapshot is not None:
                _announce("VESTRY_DESKTOP_BACKUP_CREATED", file=snapshot.name)
            _announce_startup_stage("backup_checked", started_at=startup_started_at)
        except Exception as exc:
            _capture_exception(exc, stage="backup")
            return 1

    if admission.draining:
        return 0

    try:
        if migration_inspection is None or not migration_inspection.ledger_current:
            _run_migrations_with_rollback(
                root,
                home,
                postgres,
                runtime,
                snapshot,
            )
    except Exception as exc:  # pragma: no cover - surfaced to Electron
        _capture_exception(exc, stage="migrations")
        return 1
    _announce_startup_stage("migrations_complete", started_at=startup_started_at)

    if admission.draining:
        return 0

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
    if dev_reload:
        # Worker processes share only an access-token handoff. The wrapping
        # key lives for this supervisor's lifetime, independent of SDK refresh.
        os.environ["VESTRY_RELOAD_SESSION_DIR"] = owners.enter_context(
            tempfile.TemporaryDirectory(prefix="vestry-session-")
        )
        os.environ["VESTRY_RELOAD_SESSION_KEY"] = base64.b64encode(os.urandom(32)).decode()
    _announce_startup_stage("uvicorn_starting", started_at=startup_started_at)
    options = {
        "factory": True,
        "host": "127.0.0.1",
        "port": api_port,
        "log_level": "info",
        "timeout_graceful_shutdown": 5,
    }
    socket_path = os.environ.get("VESTRY_DESKTOP_SOCKET")
    if socket_path:
        options["uds"] = socket_path
    from vestry.desktop.server import DesktopServer

    config = uvicorn.Config(
        "vestry.desktop.serve:create_desktop_app",
        reload=dev_reload,
        reload_dirs=[str(root / "vestry")] if dev_reload else None,
        **options,
    )
    server = DesktopServer(config)
    try:
        if config.should_reload:
            from uvicorn.supervisors import ChangeReload

            # Use Uvicorn's own reload supervisor and socket hand-off. The
            # worker retains DesktopServer's listening/readiness boundary.
            sock = config.bind_socket()
            ChangeReload(config, target=server.run, sockets=[sock]).run()
        else:
            server.run()
    except KeyboardInterrupt:
        pass
    finally:
        if config.uds:
            Path(config.uds).unlink(missing_ok=True)
    if admission.shutdown_failed or (
        not config.should_reload and not server.started
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
