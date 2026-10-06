"""Real subprocess checks for the memory worker's command lifetime."""

from __future__ import annotations

import asyncio
import shlex
import sys
from pathlib import Path

import pytest

from vestry.memories.worker import ConsolidationCommands


def _background_command(*, keep_leader: bool, inherit_output: bool) -> str:
    child = "\n".join(
        (
            "import signal, time",
            "from pathlib import Path",
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)",
            "Path('child-ready').touch()",
            "while not Path('release-child').exists():",
            "    time.sleep(0.01)",
            "Path('late-write').write_text('must not be published')",
        )
    )
    redirect = "" if inherit_output else " >/dev/null 2>&1"
    return (
        f"{shlex.quote(sys.executable)} -c {shlex.quote(child)}{redirect} &\n"
        "child=$!\n"
        "while [ ! -e child-ready ]; do sleep 0.01; done\n"
        + ('wait "$child"' if keep_leader else "exit 0")
    )


async def _wait_for_file(path: Path) -> None:
    async with asyncio.timeout(5):
        while not path.exists():
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
@pytest.mark.parametrize("inherit_output", [False, True])
async def test_leader_completion_stops_background_writes(tmp_path, tty, inherit_output):
    commands = ConsolidationCommands(tmp_path, parent_policy="disabled")
    # Yield immediately so the test can keep the process identity after the
    # completed command has been removed from the worker's session registry.
    result = await commands.exec(
        {
            "cmd": _background_command(
                keep_leader=False, inherit_output=inherit_output
            ),
            "shell": "/bin/sh",
            "login": False,
            "tty": tty,
            "yield_time_ms": 0,
        }
    )
    session = commands.sessions[result["session_id"]]
    try:
        result = await commands.stdin(
            {"session_id": session.session_id, "yield_time_ms": 5000}
        )
        assert result.get("exit_code") == 0, result
        assert "session_id" not in result
        assert (tmp_path / "child-ready").exists()
        (tmp_path / "release-child").touch()
        await asyncio.sleep(0.15)
        assert not (tmp_path / "late-write").exists()
        assert not session.process_group.members()
        assert all(reader.done() for reader in session.readers)
        assert not commands.sessions
    finally:
        # Also reap the background process when checking the unfixed worker.
        await session.terminate(0.1)
        await commands.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
async def test_cancelled_owner_stops_running_command_and_background_writes(
    tmp_path, tty
):
    commands = ConsolidationCommands(tmp_path, parent_policy="disabled")

    async def run_owner():
        # This is the same ownership boundary as consolidate(): even when its
        # awaited execution is cancelled, the worker must close its commands.
        try:
            await commands.exec(
                {
                    "cmd": _background_command(
                        keep_leader=True, inherit_output=False
                    ),
                    "shell": "/bin/sh",
                    "login": False,
                    "tty": tty,
                    "yield_time_ms": 30000,
                }
            )
        finally:
            await commands.close()

    owner = asyncio.create_task(run_owner())
    try:
        await _wait_for_file(tmp_path / "child-ready")
        (session,) = commands.sessions.values()
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(owner, 5)
        (tmp_path / "release-child").touch()
        await asyncio.sleep(0.15)
        assert not (tmp_path / "late-write").exists()
        assert session.process.poll() is not None
        assert not session.process_group.members()
        assert all(reader.done() for reader in session.readers)
        assert not commands.sessions
        assert not commands.monitors
    finally:
        if not owner.done():
            owner.cancel()
        await asyncio.gather(owner, return_exceptions=True)
        await commands.close()
