"""Attach acceptance to the existing Electron with private local credentials."""

import os
import subprocess
import time
from pathlib import Path

from itsdangerous import URLSafeTimedSerializer

ROOT = Path(__file__).resolve().parents[1]
home = Path.home() / "Library/Application Support/Vestry-Dev"
cookie = URLSafeTimedSerializer(
    (home / "session_secret").read_text().strip(), salt="vestry.user.session.v1"
).dumps({"sub": "d3f2cf12-6237-45d7-8224-03781e59cb80", "iat": int(time.time())})
with (ROOT / "artifacts/vql-implementation/electron.log").open("w") as log:
    completed = subprocess.run(
        [
            "node",
            str(ROOT / "scripts/vql_electron_acceptance.cjs"),
        ],
        cwd=ROOT,
        env={
            **os.environ,
            "VESTRY_E2E_COOKIE": cookie,
            "VESTRY_E2E_STARTUP": (home / "desktop_startup_token").read_text().strip(),
        },
        stdout=log,
        stderr=subprocess.STDOUT,
        check=False,
    )
raise SystemExit(completed.returncode)
