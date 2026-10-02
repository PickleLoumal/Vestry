"""Telemetry must work before another module happens to import SDK submodules."""

import subprocess
import sys
from pathlib import Path


def test_runtime_telemetry_loads_logger_in_fresh_interpreter():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sentry_sdk; "
            "from vestry.infrastructure.sentry_telemetry import emit_diagnostic_log; "
            "sentry_sdk.init(dsn=None, enable_logs=True); "
            "emit_diagnostic_log('info', {'event': 'runtime.import_test'})",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
