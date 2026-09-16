"""Tests for the desktop launcher building blocks (no real PostgreSQL)."""

from __future__ import annotations

import inspect
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.desktop import serve
from vestry.desktop.embedded_pg import PostgresRuntime, pick_port
from vestry.desktop.sentry import scrub_sentry_event
from vestry.desktop.spa import mount_spa


def test_startup_stage_protocol_reports_elapsed_time(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(serve.time, "monotonic", lambda: 12.5)

    serve._announce_startup_stage("migrations_complete", started_at=10.0)

    assert capsys.readouterr().out.strip() == (
        "VESTRY_DESKTOP_STAGE stage=migrations_complete elapsed_ms=2500"
    )


def test_serve_import_does_not_materialize_settings() -> None:
    """Importing the sidecar must not freeze Settings before env export.

    ``vestry.config`` materializes at import time; if any module-scope import
    in ``vestry.desktop.serve`` reaches it, migrations run against the default
    Docker DSN (port 5434) instead of the embedded PostgreSQL DSN exported by
    ``_export_environment`` (regression: release smoke test v0.1.63).
    """
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import vestry.desktop.serve; "
            "sys.exit(1 if 'vestry.config' in sys.modules else 0)",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        "vestry.desktop.serve imported vestry.config at module scope\n"
        f"{result.stderr}"
    )


def test_sentry_scrubber_removes_local_and_free_form_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled",
        lambda: True,
    )
    event = {
        "message": "failed for Alice at /Users/alice/Documents/accounts.csv",
        "user": {"id": "installation-123", "email": "alice@example.com"},
        "request": {
            "url": "https://api.example.com/accounts/Alice-private-profile?token=secret",
            "data": {"account": "secret"},
            "headers": {"authorization": "Bearer secret"},
        },
        "exception": {
            "values": [
                {
                    "type": "RuntimeError",
                    "value": "Alice's file failed",
                    "stacktrace": {
                        "frames": [
                            {
                                "abs_path": "/Users/alice/Vestry/service.py",
                                "filename": "/Users/alice/Vestry/service.py",
                                "function": "run",
                                "lineno": 42,
                                "vars": {"customer": "Alice"},
                            }
                        ]
                    },
                }
            ]
        },
        "extra": {"payload": "secret"},
        "fingerprint": ["Alice private account"],
        "threads": {"values": [{"name": "Alice private thread"}]},
        "modules": {"private-package": "1.0"},
        "breadcrumbs": [{"message": "Alice opened accounts.csv", "category": "ui"}],
    }

    scrubbed = scrub_sentry_event(event, {})

    assert scrubbed is not None
    assert scrubbed["message"] == "Application error"
    assert scrubbed["user"] == {"id": "installation-123"}
    assert scrubbed["request"] == {"url": "https://api.example.com/accounts/{account_id}"}
    assert scrubbed["exception"]["values"][0]["value"] == "RuntimeError in run"
    frame = scrubbed["exception"]["values"][0]["stacktrace"]["frames"][0]
    assert frame == {
        "filename": "app:///service.py",
        "function": "run",
        "lineno": 42,
    }
    assert scrubbed["breadcrumbs"] == [{"category": "ui"}]
    assert "extra" not in scrubbed
    assert "fingerprint" not in scrubbed
    assert "threads" not in scrubbed
    assert "modules" not in scrubbed


def test_sentry_scrubber_labels_log_events_without_an_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled",
        lambda: True,
    )
    scrubbed = scrub_sentry_event(
        {
            "logentry": {
                "message": "Sensitive local failure details",
                "params": ["/Users/alice/private.csv"],
            }
        },
        {},
    )

    assert scrubbed is not None
    assert scrubbed["message"] == "Application error"
    assert "logentry" not in scrubbed


def test_sentry_init_disables_sessions_profiles_logs_and_client_reports() -> None:
    source = inspect.getsource(serve._init_sentry)

    assert "auto_session_tracking=False" in source
    assert "profiles_sample_rate=0" in source
    assert "enable_logs=False" in source
    assert "send_client_reports=False" in source


class TestParseArgs:
    def test_defaults(self) -> None:
        args = serve.parse_args([])
        assert args.port == serve.DEFAULT_API_PORT
        assert args.pg_port == serve.DEFAULT_PG_PORT
        assert args.no_embedded_pg is False
        assert args.no_spa is False

    def test_overrides(self, tmp_path: Path) -> None:
        args = serve.parse_args(
            [
                "--home",
                str(tmp_path),
                "--port",
                "9001",
                "--no-embedded-pg",
            ]
        )
        assert args.home == tmp_path
        assert args.port == 9001
        assert args.no_embedded_pg is True


class TestSessionSecret:
    def test_created_once_and_stable(self, tmp_path: Path) -> None:
        first = serve._ensure_session_secret(tmp_path)
        second = serve._ensure_session_secret(tmp_path)
        assert first == second
        assert len(first) >= 32
        secret_file = tmp_path / "session_secret"
        assert secret_file.exists()
        assert (secret_file.stat().st_mode & 0o777) == 0o600


class TestExportEnvironment:
    def test_sets_local_app_env(self, tmp_path: Path, monkeypatch) -> None:
        for var in (
            "VESTRY_RUNTIME_MODE",
            "LEDGER_DB_LOCAL_DSN",
            "RAG_DB_LOCAL_DSN",
            "VESTRY_SESSION_SECRET",
            "VESTRY_USER_UPLOAD_ROOT",
            "VESTRY_SCOUT_MEMORY_ROOT",
            "MPLCONFIGDIR",
            "MPLBACKEND",
            "XDG_CACHE_HOME",
        ):
            monkeypatch.delenv(var, raising=False)

        import os

        serve._export_environment(
            tmp_path,
            "postgresql://u:p@127.0.0.1:5842/vestry_ledger",
            "postgresql://u:p@127.0.0.1:5842/vestry_rag",
        )
        assert os.environ["VESTRY_RUNTIME_MODE"] == "local_app"
        assert os.environ["LEDGER_DB_LOCAL_DSN"].endswith("/vestry_ledger")
        assert os.environ["RAG_DB_LOCAL_DSN"].endswith("/vestry_rag")
        assert os.environ["VESTRY_SESSION_SECRET"]
        assert os.environ["VESTRY_USER_UPLOAD_ROOT"] == str(tmp_path / "uploads")
        assert os.environ["VESTRY_SCOUT_MEMORY_ROOT"] == str(
            tmp_path / "scout-memory"
        )
        assert os.environ["MPLCONFIGDIR"] == str(tmp_path / "cache" / "matplotlib")
        assert os.environ["MPLBACKEND"] == "Agg"
        assert os.environ["XDG_CACHE_HOME"] == str(tmp_path / "cache" / "xdg")
        assert (tmp_path / "scout-memory").is_dir()
        assert (tmp_path / "cache" / "matplotlib").is_dir()
        assert (tmp_path / "cache" / "xdg").is_dir()


def test_desktop_startup_guard_rejects_requests_without_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", "desktop-secret")
    app = FastAPI()
    serve.install_desktop_startup_guard(app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready() -> dict[str, str]:
        return {"status": "ready"}

    @app.get("/accounts")
    async def accounts() -> dict[str, str]:
        return {"status": "private"}

    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/accounts").status_code == 403
    assert (
        client.get(
            "/accounts",
            cookies={"vestry_desktop_startup": "desktop-secret"},
        ).status_code
        == 200
    )


def test_desktop_app_factory_reuses_the_module_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The desktop factory must not build the full FastAPI graph twice."""
    application = FastAPI()
    presentation_app = ModuleType("vestry.presentation.app")
    presentation_app.app = application

    monkeypatch.setitem(sys.modules, "vestry.presentation.app", presentation_app)
    monkeypatch.setattr(serve, "_init_sentry", lambda: None)
    monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", "desktop-secret")
    monkeypatch.setenv(serve._NO_SPA_ENV, "1")

    assert serve.create_desktop_app() is application


def test_failed_migration_restores_pre_migration_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = tmp_path / "pre-migration.vestrysnapshot"
    snapshot.write_bytes(b"snapshot")
    restored: list[Path] = []

    monkeypatch.setattr(
        serve,
        "_run_migrations",
        lambda _root: (_ for _ in ()).throw(RuntimeError("migration failed")),
    )
    monkeypatch.setattr(
        "vestry.desktop.backups.restore_snapshot",
        lambda _home, _postgres, _runtime, source: restored.append(source),
    )

    with pytest.raises(RuntimeError, match="migration failed"):
        serve._run_migrations_with_rollback(
            tmp_path,
            tmp_path,
            object(),
            object(),
            snapshot,
        )

    assert restored == [snapshot]


class TestPostgresRuntime:
    def test_dsn_shape(self) -> None:
        runtime = PostgresRuntime(
            host="127.0.0.1",
            port=5842,
            user="postgres",
            password="pw",
            bin_dir=Path("/tmp"),
            pgdata=Path("/tmp/pgdata"),
            reused_existing=False,
        )
        assert (
            runtime.dsn("vestry_ledger")
            == "postgresql://postgres:pw@127.0.0.1:5842/vestry_ledger"
        )


class TestPickPort:
    def test_returns_a_bindable_port(self) -> None:
        port = pick_port(38_431)
        assert 38_431 <= port < 38_451


class TestResolvePgBinDir:
    def test_pgembed_wheel_when_installed(self) -> None:
        pytest.importorskip("pgembed")
        from vestry.desktop.embedded_pg import resolve_pg_bin_dir

        bin_dir = resolve_pg_bin_dir()
        assert (bin_dir / "initdb").exists()
        assert (bin_dir / "postgres").exists()


class TestSpaMount:
    @pytest.fixture()
    def spa_app(self, tmp_path: Path) -> FastAPI:
        (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
        assets = tmp_path / "assets"
        assets.mkdir()
        (assets / "app.js").write_text("console.log('hi')", encoding="utf-8")

        app = FastAPI()

        @app.get("/health")
        async def health() -> dict[str, str]:
            return {"status": "ok"}

        mount_spa(app, tmp_path)
        return app

    def test_api_routes_win(self, spa_app: FastAPI) -> None:
        client = TestClient(spa_app)
        assert client.get("/health").json() == {"status": "ok"}

    def test_browser_navigation_wins_over_colliding_api_route(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
        app = FastAPI()

        @app.get("/accounts/{account_id}")
        async def account(account_id: str) -> dict[str, str]:
            return {"id": account_id}

        mount_spa(app, tmp_path)
        client = TestClient(app)

        response = client.get(
            "/accounts/account-123",
            headers={"accept": "text/html,application/xhtml+xml"},
        )

        assert response.status_code == 200
        assert "SPA" in response.text

    def test_json_api_request_wins_over_colliding_spa_route(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
        app = FastAPI()

        @app.get("/accounts/{account_id}")
        async def account(account_id: str) -> dict[str, str]:
            return {"id": account_id}

        mount_spa(app, tmp_path)
        response = TestClient(app).get(
            "/accounts/account-123",
            headers={"accept": "application/json"},
        )

        assert response.json() == {"id": "account-123"}

    def test_startup_guard_still_wraps_spa_navigation(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
        monkeypatch.setenv("VESTRY_DESKTOP_STARTUP_TOKEN", "desktop-secret")
        app = FastAPI()
        mount_spa(app, tmp_path)
        serve.install_desktop_startup_guard(app)

        response = TestClient(app).get(
            "/accounts/account-123",
            headers={"accept": "text/html"},
        )

        assert response.status_code == 403

    def test_index_served_at_root(self, spa_app: FastAPI) -> None:
        client = TestClient(spa_app)
        response = client.get("/")
        assert response.status_code == 200
        assert "SPA" in response.text

    def test_browser_router_paths_fall_back_to_index(self, spa_app: FastAPI) -> None:
        client = TestClient(spa_app)
        response = client.get("/transactions")
        assert response.status_code == 200
        assert "SPA" in response.text

    def test_index_response_survives_runtime_bundle_path_disappearing(
        self,
        tmp_path: Path,
        spa_app: FastAPI,
    ) -> None:
        (tmp_path / "index.html").unlink()

        response = TestClient(spa_app).get("/transactions")

        assert response.status_code == 200
        assert "SPA" in response.text

    def test_real_asset_served(self, spa_app: FastAPI) -> None:
        client = TestClient(spa_app)
        response = client.get("/assets/app.js")
        assert response.status_code == 200
        assert "console.log" in response.text

    def test_iframe_navigation_serves_its_html_document(
        self, tmp_path: Path, spa_app: FastAPI
    ) -> None:
        welcome = tmp_path / "codex-migration" / "renderer.html"
        welcome.parent.mkdir()
        welcome.write_text('<html><div id="preview">Welcome</div></html>')

        response = TestClient(spa_app).get(
            "/codex-migration/renderer.html?revision=vestry-welcome-15",
            headers={
                "accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                ),
                "sec-fetch-dest": "iframe",
            },
        )

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert response.text == welcome.read_text()

    def test_missing_iframe_document_404s_instead_of_booting_the_spa(
        self, spa_app: FastAPI
    ) -> None:
        response = TestClient(spa_app).get(
            "/codex-migration/missing.html",
            headers={"accept": "text/html", "sec-fetch-dest": "iframe"},
        )

        assert response.status_code == 404

    def test_missing_asset_404s(self, spa_app: FastAPI) -> None:
        client = TestClient(spa_app)
        assert client.get("/assets/missing-hash.js").status_code == 404

    def test_traversal_blocked(self, tmp_path: Path, spa_app: FastAPI) -> None:
        secret = tmp_path.parent / "outside.txt"
        secret.write_text("secret", encoding="utf-8")
        client = TestClient(spa_app)
        response = client.get("/../outside.txt")
        assert "secret" not in response.text

    def test_missing_build_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            mount_spa(FastAPI(), tmp_path / "does-not-exist")
