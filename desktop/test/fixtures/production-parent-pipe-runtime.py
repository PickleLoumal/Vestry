"""Exercise the production parent-pipe watchdog with a real analysis child."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import sys
from pathlib import Path


async def run(args: argparse.Namespace) -> None:
    sys.path.insert(0, str(args.backend_root.resolve(strict=True)))
    from vestry.analysis_runtime import (
        AnalysisExecRequest,
        AnalysisExecutionPolicy,
        AnalysisWorkspaceScope,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )
    from vestry.desktop.serve import _start_parent_pipe_watchdog

    shutdown_requested = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(
        signal.SIGTERM, shutdown_requested.set
    )
    os.environ["VESTRY_DESKTOP_PARENT_PIPE"] = "1"
    service = AnalysisWorkspaceService(
        args.workspace_root,
        execution_policy=AnalysisExecutionPolicy(wall_time_seconds=120),
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=AnalysisWorkspaceScope.create(
                    workspace_id="desktop-parent-pipe",
                    session_scope_id="desktop-parent-pipe-session",
                    ledger_scope_id="desktop-parent-pipe-ledger",
                ),
                command="echo $$; exec sleep 120",
                yield_time_ms=1000,
            )
        )
        if result.status != "running":
            raise RuntimeError(f"analysis process did not start: {result.stderr.text}")
        pid = int(result.stdout.text.strip())
        args.manifest.write_text(
            json.dumps(
                {
                    "backend_pid": os.getpid(),
                    "backend_ppid": os.getppid(),
                    "backend_pgid": os.getpgid(0),
                    "backend_sid": os.getsid(0),
                    "analysis_pid": pid,
                    "analysis_pgid": os.getpgid(pid),
                    "analysis_sid": os.getsid(pid),
                }
            )
        )
        _start_parent_pipe_watchdog()
        print("VESTRY_TEST_PARENT_PIPE_READY", flush=True)
        await shutdown_requested.wait()
    finally:
        await service.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend-root", type=Path, required=True)
    parser.add_argument("--workspace-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
