"""Exercise the release script's wait failures without a real backend or secrets."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "timeout,exit_early,expected",
    [
        ("1", False, "budget 1s"),
        ("300", True, "sidecar exited before becoming healthy"),
        ("0", False, "must be a positive integer"),
    ],
)
def test_smoke_wait_fails_bounded_and_reports_cause(
    tmp_path, timeout, exit_early, expected
):
    resources = tmp_path / "resources"
    (resources / "backend/vestry").mkdir(parents=True)
    (resources / "backend/alembic.ini").touch()
    for relative, body in (
        ("pg/bin/initdb", "exit 0"),
        ("python/bin/python3", "exit 7" if exit_early else "exec sleep 30"),
    ):
        path = resources / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
    commands = tmp_path / "commands"
    commands.mkdir()
    curl = commands / "curl"
    curl.write_text("#!/bin/sh\nexit 7\n")
    curl.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{commands}:{os.environ['PATH']}",
        "TMPDIR": str(tmp_path),
        "SMOKE_READY_TIMEOUT_SECONDS": timeout,
        **dict.fromkeys(
            (
                "SMOKE_EMAIL",
                "SMOKE_PASSWORD",
                "SMOKE_SUPABASE_URL",
                "SMOKE_SUPABASE_KEY",
            ),
            "unused",
        ),
    }
    result = subprocess.run(
        [
            "bash",
            str(ROOT / "desktop/scripts/smoke-packaged.sh"),
            "--resources",
            str(resources),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == (2 if timeout == "0" else 1)
    assert expected in result.stderr
    assert "supabase password grant" not in result.stdout
    assert not list(tmp_path.glob("vestry-smoke.*"))
