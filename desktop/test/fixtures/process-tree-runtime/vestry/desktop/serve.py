"""Process-topology fixture matching the packaged analysis runtime."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path


def _argument(name: str) -> str:
    index = sys.argv.index(name)
    return sys.argv[index + 1]


def _stop_descendant(descendant: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(descendant.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 0.2
    while descendant.poll() is None and time.monotonic() < deadline:
        time.sleep(0.01)
    if descendant.poll() is None:
        with suppress(ProcessLookupError):
            os.killpg(descendant.pid, signal.SIGKILL)
    with suppress(subprocess.TimeoutExpired):
        descendant.wait(timeout=1)


def main() -> int:
    port = int(_argument("--port"))
    manifest_path = Path(os.environ["VESTRY_TEST_DESCENDANT_PID_FILE"])
    ready_path = manifest_path.with_suffix(".ready")
    signal.signal(signal.SIGTERM, lambda *_args: None)
    descendant = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import pathlib,signal,sys,time;"
                "signal.signal(signal.SIGTERM,lambda *_:None);"
                "pathlib.Path(sys.argv[1]).write_text('ready');"
                "time.sleep(300)"
            ),
            str(ready_path),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        process_group=0,
    )
    deadline = time.monotonic() + 2
    while not ready_path.exists() and time.monotonic() < deadline:
        if descendant.poll() is not None:
            return 3
        time.sleep(0.01)
    if not ready_path.exists():
        return 4

    manifest_path.write_text(
        json.dumps(
            {
                "backend_pid": os.getpid(),
                "backend_ppid": os.getppid(),
                "backend_pgid": os.getpgid(0),
                "backend_sid": os.getsid(0),
                "descendant_pid": descendant.pid,
                "descendant_pgid": os.getpgid(descendant.pid),
                "descendant_sid": os.getsid(descendant.pid),
            }
        )
    )
    print(f"VESTRY_DESKTOP_READY port={port}", flush=True)
    if os.environ.get("VESTRY_DESKTOP_PARENT_PIPE") == "1":
        try:
            while sys.stdin.buffer.read(1):
                pass
        finally:
            _stop_descendant(descendant)
        return 0
    while True:
        signal.pause()


if __name__ == "__main__":
    raise SystemExit(main())
