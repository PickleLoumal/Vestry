"""Shared PTY/piped process lifetime for analysis and internal memory workers.

Extracted from the existing unified analysis executor. Domain owners supply
launch policy and completion validation; process IO and cancellation are shared.
"""

from __future__ import annotations

import asyncio
import errno
import os
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vestry.analysis_runtime.buffers import IncrementalOutputBuffer
    from vestry.analysis_runtime.process_group import AnalysisProcessGroup


pending_command_input: ContextVar[asyncio.Event | None] = ContextVar(
    "pending_command_input", default=None
)


@contextmanager
def command_input_scope(activity: asyncio.Event) -> Iterator[None]:
    token = pending_command_input.set(activity)
    try:
        yield
    finally:
        pending_command_input.reset(token)


class ProcessError(RuntimeError):
    pass


class StdinWriteError(ProcessError):
    """Some input may have been consumed before stdin failed."""


async def _wait_io(descriptor: int, *, writing: bool = False) -> None:
    loop = asyncio.get_running_loop()
    ready = asyncio.Event()
    register = loop.add_writer if writing else loop.add_reader
    unregister = loop.remove_writer if writing else loop.remove_reader
    register(descriptor, ready.set)
    try:
        await ready.wait()
    finally:
        unregister(descriptor)


async def _read_output(
    descriptor: int,
    buffer: IncrementalOutputBuffer,
    notify: Callable[[], None],
) -> None:
    while True:
        try:
            chunk = os.read(descriptor, 64 * 1024)
        except BlockingIOError:
            await _wait_io(descriptor)
            continue
        except OSError as exc:
            if exc.errno == errno.EIO:  # PTY slave closed.
                return
            raise
        if not chunk:
            return
        buffer.append(chunk)
        notify()
        await asyncio.sleep(0)


@dataclass(slots=True, kw_only=True)
class ProcessSession:
    session_id: int
    process: subprocess.Popen[bytes]
    started_at: datetime
    stdout: IncrementalOutputBuffer
    stderr: IncrementalOutputBuffer
    pty_master: int | None
    readers: tuple[asyncio.Task[None], ...]
    process_group: AnalysisProcessGroup
    interaction_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    termination_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _stdin_closed: asyncio.Event = field(default_factory=asyncio.Event, init=False)
    _terminated: bool = field(default=False, init=False)
    output_ready: asyncio.Event = field(default_factory=asyncio.Event)
    done: asyncio.Event = field(default_factory=asyncio.Event)

    @classmethod
    def spawn(
        cls,
        *,
        argv: tuple[str, ...],
        cwd: Path,
        environment: dict[str, str],
        tty: bool,
        session_id: int,
        max_output_bytes: int,
        **domain,
    ):
        from vestry.analysis_runtime.buffers import IncrementalOutputBuffer
        from vestry.analysis_runtime.process_group import AnalysisProcessGroup

        stdout_buffer = IncrementalOutputBuffer(max_output_bytes)
        stderr_buffer = IncrementalOutputBuffer(max_output_bytes)
        pty_master: int | None = None
        output_ready = asyncio.Event()
        if tty:
            pty_master, pty_slave = os.openpty()
            try:
                process = subprocess.Popen(
                    argv,
                    cwd=cwd,
                    env=environment,
                    stdin=pty_slave,
                    stdout=pty_slave,
                    stderr=pty_slave,
                    start_new_session=True,
                    close_fds=True,
                )
            except BaseException:
                os.close(pty_master)
                raise
            finally:
                os.close(pty_slave)
            outputs = ((pty_master, stdout_buffer),)
        else:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                close_fds=True,
                bufsize=0,
            )
            assert process.stdout is not None and process.stderr is not None
            outputs = (
                (process.stdout.fileno(), stdout_buffer),
                (process.stderr.fileno(), stderr_buffer),
            )
        for descriptor, _buffer in outputs:
            os.set_blocking(descriptor, False)
        readers = tuple(
            asyncio.create_task(
                _read_output(descriptor, buffer, output_ready.set),
                name=f"analysis-output-{process.pid}-{descriptor}",
            )
            for descriptor, buffer in outputs
        )
        return cls(
            session_id=session_id,
            process=process,
            started_at=datetime.now(UTC),
            stdout=stdout_buffer,
            stderr=stderr_buffer,
            pty_master=pty_master,
            readers=readers,
            process_group=AnalysisProcessGroup(process.pid),
            output_ready=output_ready,
            **domain,
        )

    async def terminate(self, grace_seconds: float) -> None:
        # A PTY can report writable on hangup while a full write still returns
        # EAGAIN. End input before signalling, independently of output draining.
        self._stdin_closed.set()
        async with self.termination_lock:
            if self._terminated:
                return
            try:
                await asyncio.to_thread(self.process_group.signal, signal.SIGTERM)
                deadline = time.monotonic() + grace_seconds
                while time.monotonic() < deadline:
                    self.process.poll()
                    if not await asyncio.to_thread(self.process_group.members):
                        break
                    await asyncio.sleep(0.02)
            finally:
                # A discovery/TERM failure must not skip the final owned-group
                # kill. Preserve the error for the domain owner's terminal result.
                await asyncio.to_thread(self.process_group.signal, signal.SIGKILL)
                await asyncio.to_thread(self.process.wait)
            self._terminated = True

    async def finish_output(self, grace_seconds: float) -> None:
        # EOF can outlive the leader, including through a detached pipe owner.
        # Match Codex's abortable output readers: drain, then release on expiry.
        _done, pending = await asyncio.wait(
            self.readers,
            timeout=grace_seconds,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*self.readers, return_exceptions=True)

    async def write_stdin(self, value: bytes) -> None:
        if self._stdin_closed.is_set() or self.process.poll() is not None:
            raise ProcessError("command process has already exited")
        descriptor = self.pty_master
        if descriptor is None:
            raise ProcessError(
                "stdin is closed for non-interactive commands; "
                "use tty=true to send input"
            )
        remaining = memoryview(value)

        def delivery_error() -> StdinWriteError:
            return StdinWriteError(
                "command process stdin closed after accepting "
                f"{len(value) - len(remaining)} "
                "bytes; inspect process output and workspace state before sending more "
                "input. Do not resend the original payload blindly."
            )

        while remaining:
            if self._stdin_closed.is_set():
                raise delivery_error()
            try:
                written = os.write(descriptor, remaining)
            except BlockingIOError:
                writable = asyncio.create_task(_wait_io(descriptor, writing=True))
                closed = asyncio.create_task(self._stdin_closed.wait())
                try:
                    await asyncio.wait(
                        (writable, closed), return_when=asyncio.FIRST_COMPLETED
                    )
                finally:
                    writable.cancel()
                    closed.cancel()
                    await asyncio.gather(writable, closed, return_exceptions=True)
                continue
            except (BrokenPipeError, OSError) as exc:
                raise delivery_error() from exc
            remaining = remaining[written:]
            await asyncio.sleep(0)

    def close_streams(self) -> None:
        for stream in (self.process.stdout, self.process.stderr):
            if stream is not None:
                stream.close()
        if self.pty_master is not None:
            os.close(self.pty_master)
