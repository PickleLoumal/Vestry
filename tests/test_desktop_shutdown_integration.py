"""Isolated real Uvicorn + PostgreSQL shutdown, without user data or Electron UI."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

import pytest

from vestry.desktop.embedded_pg import EmbeddedPostgres, resolve_pg_bin_dir


def test_busy_runtime_shutdown_preserves_committed_data_and_rolls_back_open_transaction(
    tmp_path,
):
    bundled = Path(__file__).resolve().parents[1] / "desktop/resources/pg/bin"
    try:
        pg_bin = bundled if (bundled / "postgres").is_file() else resolve_pg_bin_dir()
    except RuntimeError as exc:
        pytest.skip(str(exc))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        pg_port = sock.getsockname()[1]
    script = r"""
import asyncio, os
from pathlib import Path
import asyncpg, uvicorn
from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.desktop.lifecycle import RuntimeAdmissionMiddleware
from vestry.desktop.server import DesktopServer
home = Path(os.environ['QUIT_PROBE_HOME'])
def record(value):
    with (home / 'order').open('a') as stream: stream.write(value + '\n')
pg = EmbeddedPostgres(home, preferred_port=int(os.environ['QUIT_PROBE_PG_PORT']),
                      bin_dir=Path(os.environ['QUIT_PROBE_PG_BIN']))
runtime = pg.ensure_running()
async def app(scope, receive, send):
    global connection
    if scope['type'] == 'lifespan':
        while True:
            event = await receive()
            if event['type'] == 'lifespan.startup':
                connection = await asyncpg.connect(host=runtime.host, port=runtime.port,
                    user=runtime.user, password=runtime.password, database='postgres')
                await connection.execute(
                    'CREATE TABLE shutdown_probe (id integer PRIMARY KEY)')
                await connection.execute('INSERT INTO shutdown_probe VALUES (1)')
                await connection.execute('BEGIN')
                await connection.execute('INSERT INTO shutdown_probe VALUES (2)')
                # Intentionally leave this transaction open for PG fast rollback.
                await send({'type': 'lifespan.startup.complete'})
            else:
                record('services_closed')
                await send({'type': 'lifespan.shutdown.complete'})
                return
    elif scope['path'] == '/busy':
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        await send({'type': 'http.response.body', 'body': b'begin', 'more_body': True})
        record('busy_started')
        try: await asyncio.Event().wait()
        finally: record('busy_cancelled')
    else:
        await send({'type': 'http.response.start', 'status': 200, 'headers': []})
        await send({'type': 'http.response.body', 'body': b'ok'})
class ProbeServer(DesktopServer):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        record('ready')
try:
    ProbeServer(uvicorn.Config(RuntimeAdmissionMiddleware(app, token='probe-token'),
        host='127.0.0.1', port=int(os.environ['QUIT_PROBE_PORT']),
        timeout_graceful_shutdown=0.1, log_level='error')).run()
finally:
    pg.stop(timeout_seconds=3, force=False)
    record('database_closed')
"""
    stderr = (tmp_path / "stderr").open("w")
    child = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.DEVNULL,
        stderr=stderr,
        env={
            **os.environ,
            "QUIT_PROBE_HOME": str(tmp_path),
            "QUIT_PROBE_PORT": str(port),
            "QUIT_PROBE_PG_PORT": str(pg_port),
            "QUIT_PROBE_PG_BIN": str(pg_bin),
            "VESTRY_DESKTOP_LIFECYCLE": "1",
        },
    )
    database = EmbeddedPostgres(tmp_path, preferred_port=pg_port, bin_dir=pg_bin)
    busy = None
    try:
        order = tmp_path / "order"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if order.exists() and "ready" in order.read_text():
                break
            assert child.poll() is None, (tmp_path / "stderr").read_text()
            time.sleep(0.02)
        assert order.exists() and "ready" in order.read_text()
        busy = urlopen(f"http://127.0.0.1:{port}/busy", timeout=3)
        assert busy.read(5) == b"begin"
        request = Request(
            f"http://127.0.0.1:{port}/_desktop/lifecycle/shutdown",
            method="POST",
            headers={
                "X-Vestry-Startup-Token": "probe-token",
                "X-Vestry-Deadline-Ms": "5000",
            },
        )
        with urlopen(request, timeout=1) as response:
            assert response.status == 200
            assert json.load(response) == {"stopping": True}
        started = time.monotonic()
        child.send_signal(signal.SIGTERM)
        assert child.wait(timeout=7) == 0, (tmp_path / "stderr").read_text()
        assert time.monotonic() - started < 5
        assert order.read_text().splitlines() == [
            "ready",
            "busy_started",
            "busy_cancelled",
            "services_closed",
            "database_closed",
        ]
        runtime = database.ensure_running()
        assert not runtime.reused_existing, "old database must have exited"
        assert (
            database._run_psql(
                runtime, "postgres", "SELECT id FROM shutdown_probe ORDER BY id"
            ).strip()
            == "1"
        )

    finally:
        if busy is not None:
            busy.close()
        if child.poll() is None:
            child.send_signal(signal.SIGTERM)
            try:
                child.wait(timeout=7)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        database.stop(timeout_seconds=5, force=False)
        # Also clean up the isolated cluster if the launcher failed before finally.
        if (tmp_path / "pgdata/postmaster.pid").exists():
            subprocess.run(
                [
                    str(pg_bin / "pg_ctl"),
                    "-D",
                    str(tmp_path / "pgdata"),
                    "stop",
                    "-m",
                    "fast",
                    "-w",
                    "-t",
                    "5",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=7,
                check=False,
            )
        stderr.close()
