"""Embedded PostgreSQL lifecycle for the desktop app.

Runs a private PostgreSQL instance (with pg_trgm and pgcrypto)
out of the user's application-support directory. Binaries are resolved from, in
order: the ``VESTRY_PG_BIN`` env var (packaged app ships them in
Resources/pgbin), the ``pgembed`` wheel, or a system/Homebrew install as a
development fallback.

Only the Python standard library is used here so the module can run
before any project dependency is importable.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

_HOMEBREW_PG_GLOBS = (
    "/opt/homebrew/opt/postgresql@*/bin",
    "/usr/local/opt/postgresql@*/bin",
)


class EmbeddedPostgresError(RuntimeError):
    """Raised when the embedded PostgreSQL instance cannot be provisioned."""

    sqlstate: str | None = None


@dataclass(frozen=True, slots=True)
class PostgresRuntime:
    """Connection facts for the running embedded instance."""

    host: str
    port: int
    user: str
    password: str
    bin_dir: Path
    pgdata: Path
    reused_existing: bool

    def dsn(self, database: str) -> str:
        return (
            f"postgresql://{self.user}:{self.password}"
            f"@{self.host}:{self.port}/{database}"
        )


def _pgembed_bin_dir() -> Path | None:
    """Resolve PostgreSQL ``bin`` from the supported pgembed wheel."""
    try:
        import pgembed
    except ImportError:
        return None

    module_file = getattr(pgembed, "__file__", None)
    if module_file:
        candidate = Path(module_file).resolve().parent / "pginstall" / "bin"
        if (candidate / "initdb").exists():
            return candidate

    return None


def resolve_pg_bin_dir() -> Path:
    """Locate a PostgreSQL ``bin`` directory containing initdb/postgres."""
    override = os.environ.get("VESTRY_PG_BIN")
    if override:
        candidate = Path(override)
        if (candidate / "initdb").exists():
            return candidate
        raise EmbeddedPostgresError(
            f"VESTRY_PG_BIN={override} does not contain an initdb binary"
        )

    wheel_bin = _pgembed_bin_dir()
    if wheel_bin is not None:
        return wheel_bin

    which_initdb = shutil.which("initdb")
    if which_initdb:
        return Path(which_initdb).parent

    import glob

    for pattern in _HOMEBREW_PG_GLOBS:
        for match in sorted(glob.glob(pattern), reverse=True):
            if (Path(match) / "initdb").exists():
                return Path(match)

    raise EmbeddedPostgresError(
        "No PostgreSQL binaries found. Install the 'pgembed' package in the "
        "locked desktop environment, set VESTRY_PG_BIN, or install PostgreSQL "
        "via Homebrew."
    )


def _port_is_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def pick_port(preferred: int, attempts: int = 20) -> int:
    for offset in range(attempts):
        candidate = preferred + offset
        if _port_is_free(candidate):
            return candidate
    raise EmbeddedPostgresError(
        f"No free TCP port in range {preferred}..{preferred + attempts - 1}"
    )


class EmbeddedPostgres:
    """initdb + start/stop + database provisioning for one local instance."""

    def __init__(
        self,
        home: Path,
        *,
        preferred_port: int = 5842,
        bin_dir: Path | None = None,
    ) -> None:
        self.home = home
        self.pgdata = home / "pgdata"
        self.password_file = home / "pg_password"
        self.log_file = home / "postgres.log"
        self.preferred_port = preferred_port
        self.bin_dir = bin_dir or resolve_pg_bin_dir()
        self._process: subprocess.Popen[bytes] | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def ensure_running(self) -> PostgresRuntime:
        """Idempotently bring up the instance and return connection facts."""
        self.home.mkdir(parents=True, exist_ok=True)

        password = self._ensure_initdb()

        existing_port = self._detect_running_instance()
        if existing_port is not None:
            return PostgresRuntime(
                host="127.0.0.1",
                port=existing_port,
                user="postgres",
                password=password,
                bin_dir=self.bin_dir,
                pgdata=self.pgdata,
                reused_existing=True,
            )

        port = pick_port(self.preferred_port)
        self._spawn_postgres(port)
        self._wait_ready(port)
        return PostgresRuntime(
            host="127.0.0.1",
            port=port,
            user="postgres",
            password=password,
            bin_dir=self.bin_dir,
            pgdata=self.pgdata,
            reused_existing=False,
        )

    def stop(self, timeout_seconds: float = 20.0, *, force: bool = True) -> None:
        """Terminate the postgres child process if this launcher owns one."""
        process = self._process
        if process is None or process.poll() is not None:
            return
        if force:
            process.terminate()
        else:
            # PostgreSQL fast shutdown closes remaining clients and rolls back
            # their transactions; unlike SIGKILL it preserves WAL integrity.
            process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            if not force:
                raise EmbeddedPostgresError(
                    "PostgreSQL did not complete orderly shutdown"
                ) from None
            process.kill()
            process.wait(timeout=5.0)

    def ensure_database(self, runtime: PostgresRuntime, database: str) -> bool:
        exists = self._run_psql(
            runtime,
            "postgres",
            f"SELECT 1 FROM pg_database WHERE datname = '{database}'",
        )
        if "1" in exists:
            return False
        self._run_psql(runtime, "postgres", f'CREATE DATABASE "{database}"')
        return True

    def install_ledger_bootstrap(
        self, runtime: PostgresRuntime, database: str, bootstrap: Path
    ) -> None:
        subprocess.run(
            [
                self.bin_dir / "psql",
                "-Xq",
                "--single-transaction",
                "-v",
                "ON_ERROR_STOP=1",
                "-h",
                runtime.host,
                "-p",
                str(runtime.port),
                "-U",
                runtime.user,
                "-d",
                database,
                "-f",
                bootstrap,
            ],
            env={**os.environ, "PGPASSWORD": runtime.password},
            stdout=subprocess.DEVNULL,
            check=True,
        )

    def ensure_extension(
        self,
        runtime: PostgresRuntime,
        database: str,
        extension: str,
    ) -> bool:
        """Best-effort CREATE EXTENSION; returns False when unavailable."""
        try:
            self._run_psql(
                runtime,
                database,
                f'CREATE EXTENSION IF NOT EXISTS "{extension}"',
            )
        except EmbeddedPostgresError as exc:
            print(
                f"[embedded-pg] extension {extension} unavailable in {database}: {exc}",
                file=sys.stderr,
            )
            return False
        return True

    def execute_sql(
        self,
        runtime: PostgresRuntime,
        database: str,
        sql: str,
    ) -> str:
        """Execute trusted launcher-owned SQL and return unaligned output."""
        return self._run_psql(runtime, database, sql)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _ensure_initdb(self) -> str:
        if (self.pgdata / "PG_VERSION").exists():
            if self.password_file.exists():
                return self.password_file.read_text(encoding="utf-8").strip()
            # Data dir predates password tracking (or trust-auth cluster).
            return ""

        password = secrets.token_hex(24)
        self.pgdata.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as pwfile:
            pwfile.write(password + "\n")
            pwfile_path = Path(pwfile.name)
        try:
            self._run(
                [
                    str(self.bin_dir / "initdb"),
                    "-D",
                    str(self.pgdata),
                    "-U",
                    "postgres",
                    "-E",
                    "UTF8",
                    "--locale=C",
                    "--auth-local=trust",
                    "--auth-host=scram-sha-256",
                    f"--pwfile={pwfile_path}",
                ]
            )
        finally:
            pwfile_path.unlink(missing_ok=True)

        self.password_file.write_text(password + "\n", encoding="utf-8")
        self.password_file.chmod(0o600)
        return password

    def _detect_running_instance(self) -> int | None:
        """Reuse a live postmaster for this pgdata (e.g. after a hard quit)."""
        pid_file = self.pgdata / "postmaster.pid"
        if not pid_file.exists():
            return None
        try:
            lines = pid_file.read_text(encoding="utf-8").splitlines()
            pid = int(lines[0].strip())
            port = int(lines[3].strip())
        except (ValueError, IndexError, OSError):
            return None
        if not _pid_alive(pid):
            return None
        if self._is_ready(port):
            return port
        return None

    def _spawn_postgres(self, port: int) -> None:
        log_handle = self.log_file.open("ab")
        self._process = subprocess.Popen(
            [
                str(self.bin_dir / "postgres"),
                "-D",
                str(self.pgdata),
                "-p",
                str(port),
                "-c",
                "listen_addresses=127.0.0.1",
                "-c",
                # Every desktop connection uses authenticated TCP on loopback.
                # Disabling unused Unix sockets avoids PostgreSQL's 103-byte
                # macOS socket-path limit for long Application Support paths.
                "unix_socket_directories=",
            ],
            stdout=log_handle,
            stderr=log_handle,
        )

    def _is_ready(self, port: int) -> bool:
        pg_isready = self.bin_dir / "pg_isready"
        result = subprocess.run(
            [str(pg_isready), "-h", "127.0.0.1", "-p", str(port)],
            capture_output=True,
        )
        return result.returncode == 0

    def _wait_ready(self, port: int, timeout_seconds: float = 60.0) -> None:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                raise EmbeddedPostgresError(
                    "postgres exited during startup; see "
                    f"{self.log_file} (exit code {self._process.returncode})"
                )
            if self._is_ready(port):
                return
            # Match pg_ctl's ten readiness checks per second.
            time.sleep(0.1)
        raise EmbeddedPostgresError(
            f"postgres did not become ready on 127.0.0.1:{port} "
            f"within {timeout_seconds:.0f}s; see {self.log_file}"
        )

    def _run_psql(self, runtime: PostgresRuntime, database: str, sql: str) -> str:
        env = dict(os.environ)
        if runtime.password:
            env["PGPASSWORD"] = runtime.password
        result = subprocess.run(
            [
                str(self.bin_dir / "psql"),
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
                "-v",
                "VERBOSITY=verbose",
                "-At",
                "-c",
                sql,
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        if result.returncode != 0:
            # Keep the native diagnostic line for local startup errors. psql may
            # echo SQL, bound values or a partial result on the following lines.
            lines = result.stderr.strip().splitlines()
            reason = next(
                (
                    line
                    for line in lines
                    if line.startswith(("ERROR:", "FATAL:", "PANIC:"))
                ),
                lines[0] if lines else "No diagnostic from psql",
            )
            error = EmbeddedPostgresError(
                f"psql exited {result.returncode}: {reason[:512]}"
            )
            if match := re.match(r"(?:ERROR|FATAL|PANIC):\s+([A-Z0-9]{5}):", reason):
                error.sqlstate = match[1]
            raise error
        return result.stdout.strip()

    def _run(self, cmd: list[str]) -> None:
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise EmbeddedPostgresError(
                f"{Path(cmd[0]).name} failed: {result.stderr.strip()}"
            )


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
