"""Codex-style unified command sessions over Vestry's persistent data workspace."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import importlib.metadata
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from pydantic import JsonValue, ValidationError

from vestry.analysis_runtime.buffers import IncrementalOutputBuffer
from vestry.analysis_runtime.contracts import (
    AnalysisArtifact,
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionErrorCode,
    AnalysisExecutionPolicy,
    AnalysisExecutionReceipt,
    AnalysisExecutionResult,
    AnalysisStatus,
    AnalysisValue,
    AnalysisWorkspaceFile,
    AnalysisWriteRequest,
    analysis_data_manifest_sha256,
    analysis_published_output_sha256,
    analysis_request_hash,
    analysis_runtime_fingerprint,
    analysis_session_scope_id,
    analysis_workspace_manifest_sha256,
    sha256_hex,
)
from vestry.analysis_runtime.media import provider_image_data_url
from vestry.analysis_runtime.process_group import AnalysisProcessGroup
from vestry.analysis_runtime.sandbox import (
    ResolvedNativeSandbox,
    SandboxCommand,
    SandboxLayout,
)
from vestry.analysis_runtime.workspace_store import (
    AnalysisWorkspaceError,
    AnalysisWorkspaceResourceLimitError,
    AnalysisWorkspaceStore,
    WorkspaceLayout,
)
from vestry.canonical_json import canonical_json_bytes

_RUNNER_VERSION = "analysis-unified-exec-v3"


class AnalysisProcessError(RuntimeError):
    pass


class AnalysisStdinWriteError(AnalysisProcessError):
    """Stdin delivery failed after it began; some input may have been consumed."""


class AnalysisUnknownExecutionError(AnalysisProcessError):
    pass


class AnalysisServiceClosedError(AnalysisProcessError):
    pass


class AnalysisRuntimePreparationError(AnalysisProcessError):
    pass


class AnalysisWorkspaceExecutor(Protocol):
    @property
    def execution_policy(self) -> AnalysisExecutionPolicy: ...

    async def analysis_exec(
        self, request: AnalysisExecRequest
    ) -> AnalysisExecutionResult: ...

    async def analysis_write(
        self, request: AnalysisWriteRequest
    ) -> AnalysisExecutionResult: ...

    async def cancel_session(self, *, owner_id: str, session_id: str) -> None: ...

    async def prepare_session_deletion(
        self, *, owner_id: str, session_id: str
    ) -> tuple[str, ...]: ...

    async def commit_session_deletion(
        self, *, workspace_ids: tuple[str, ...]
    ) -> tuple[str, ...]: ...

    async def aclose(self) -> None: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _duration_ms(started_at: datetime, finished_at: datetime) -> int:
    return max(0, int((finished_at - started_at).total_seconds() * 1000))


def _normalized_exit_code(return_code: int) -> int:
    return 128 + abs(return_code) if return_code < 0 else return_code


def _resolve_shell(value: str) -> Path:
    candidate = Path(value).expanduser()
    resolved_value = str(candidate) if candidate.is_absolute() else shutil.which(value)
    if resolved_value is None:
        raise AnalysisRuntimePreparationError(f"analysis shell is unavailable: {value}")
    shell = Path(resolved_value).resolve(strict=True)
    if not shell.is_file() or not os.access(shell, os.X_OK):
        raise AnalysisRuntimePreparationError(
            f"analysis shell is not executable: {value}"
        )
    return shell


@lru_cache(maxsize=1)
def _dependency_fingerprint() -> str:
    distributions = sorted(
        (
            (distribution.metadata.get("Name") or "").strip().lower(),
            distribution.version,
        )
        for distribution in importlib.metadata.distributions()
        if (distribution.metadata.get("Name") or "").strip()
    )
    return sha256_hex(canonical_json_bytes(distributions))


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


@dataclass(slots=True)
class _ManagedExecution:
    request: AnalysisExecRequest
    execution_id: str
    session_id: int
    process: subprocess.Popen[bytes]
    layout: WorkspaceLayout
    data_files: tuple[AnalysisDataBinding, ...]
    workspace_input_files: tuple[AnalysisWorkspaceFile, ...]
    sandbox_policy_sha256: str
    started_at: datetime
    stdout: IncrementalOutputBuffer
    stderr: IncrementalOutputBuffer
    stdin: BinaryIO | None
    pty_master: int | None
    readers: tuple[asyncio.Task[None], ...]
    process_group: AnalysisProcessGroup
    interaction_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    termination_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    output_ready: asyncio.Event = field(default_factory=asyncio.Event)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    result: AnalysisExecutionResult | None = None
    forced_error: AnalysisExecutionErrorCode | None = None
    monitor_task: asyncio.Task[None] | None = None


class AnalysisWorkspaceService:
    """Own the session workspaces, child processes, and their async lifetime."""

    def __init__(
        self,
        root: Path,
        *,
        execution_policy: AnalysisExecutionPolicy,
    ) -> None:
        self.root = root
        self.execution_policy = execution_policy
        self.sandbox: ResolvedNativeSandbox | None = None
        self._lifecycle_lock = asyncio.Lock()
        self.store = AnalysisWorkspaceStore(root, policy=execution_policy)
        self.executions: dict[int, _ManagedExecution] = {}
        self.workspace_locks: dict[str, asyncio.Lock] = {}
        self.active_workspaces: dict[str, int] = {}
        self.closed = False

    async def initialize(self, sandbox: ResolvedNativeSandbox) -> None:
        async with self._lifecycle_lock:
            if self.closed:
                raise AnalysisServiceClosedError("analysis service is closed")
            if self.sandbox is None:
                await asyncio.to_thread(self.store.prune_expired)
                self.sandbox = sandbox

    def _require_initialized(self) -> ResolvedNativeSandbox:
        if self.closed:
            raise AnalysisServiceClosedError("analysis service is closed")
        if self.sandbox is None:
            raise AnalysisServiceClosedError("analysis service is not initialized")
        return self.sandbox

    async def analysis_exec(
        self, request: AnalysisExecRequest
    ) -> AnalysisExecutionResult:
        sandbox = self._require_initialized()
        self._prune_terminal_executions()
        execution_id = f"exec_{uuid.uuid4().hex}"
        workspace_lock = self.workspace_locks.setdefault(
            request.workspace_scope.workspace_id,
            asyncio.Lock(),
        )
        try:
            async with workspace_lock:
                active_session_id = self.active_workspaces.get(
                    request.workspace_scope.workspace_id
                )
                if active_session_id is not None:
                    active_execution = self.executions.get(active_session_id)
                    if (
                        active_execution is not None
                        and not active_execution.done.is_set()
                    ):
                        raise AnalysisProcessError(
                            "analysis workspace already has a running process; "
                            "continue it with analysis_write"
                        )
                    self.active_workspaces.pop(
                        request.workspace_scope.workspace_id,
                        None,
                    )
                layout, data_files, workspace_input_files = await asyncio.to_thread(
                    self.store.prepare,
                    request.workspace_scope,
                    execution_id=execution_id,
                    data_files=request.data_files,
                )
                shell = _resolve_shell(request.shell)
                workdir = self._workdir(layout, request.workdir)
                sandbox_layout = SandboxLayout(
                    work_dir=layout.work_dir,
                    data_dir=layout.data_dir,
                    outputs_dir=layout.outputs_dir,
                    home_dir=layout.home_dir,
                    tmp_dir=layout.tmp_dir,
                    results_path=layout.results_path,
                )
                launch = sandbox.builder(
                    sandbox_layout,
                    SandboxCommand(
                        shell=shell,
                        command=request.command,
                        login=request.login,
                        workdir=workdir,
                    ),
                )
                # Check immediately before synchronous spawn/registration:
                # preparing separate workspaces may yield concurrently.
                active = sum(
                    not item.done.is_set() for item in self.executions.values()
                )
                if self.closed:
                    raise AnalysisServiceClosedError("analysis service is closed")
                if active >= self.execution_policy.max_processes:
                    raise AnalysisProcessError("analysis process capacity is exhausted")
                execution = self._spawn(
                    request=request,
                    execution_id=execution_id,
                    layout=layout,
                    data_files=data_files,
                    workspace_input_files=workspace_input_files,
                    sandbox_policy_sha256=launch.sandbox_policy_sha256,
                    launcher_argv=launch.argv,
                    environment=dict(launch.env),
                    cwd=workdir,
                )
                self.executions[execution.session_id] = execution
                self.active_workspaces[request.workspace_scope.workspace_id] = (
                    execution.session_id
                )
        except (AnalysisWorkspaceError, OSError, ValueError) as exc:
            raise AnalysisRuntimePreparationError(str(exc)) from exc

        execution.monitor_task = asyncio.create_task(
            self._monitor(execution),
            name=f"analysis-{execution.session_id}",
        )
        try:
            return await self._wait_snapshot(
                execution,
                yield_time_ms=request.yield_time_ms,
                max_output_tokens=request.max_output_tokens,
                return_on_output=False,
            )
        except asyncio.CancelledError:
            execution.forced_error = "analysis_interrupted"
            await self._terminate(execution)
            await execution.done.wait()
            raise

    async def analysis_write(
        self, request: AnalysisWriteRequest
    ) -> AnalysisExecutionResult:
        self._require_initialized()
        execution = self.executions.get(request.session_id)
        if execution is None:
            raise AnalysisUnknownExecutionError(
                f"unknown analysis session: {request.session_id}"
            )
        if (
            execution.request.workspace_scope.session_scope_id
            != request.session_scope_id
        ):
            raise PermissionError("analysis session belongs to another Chat session")

        # Termination must wake a blocked writer before waiting for its
        # interaction lock; cancellation cannot queue behind pipe backpressure.
        if request.terminate and not execution.done.is_set():
            execution.forced_error = "analysis_cancelled"
            await self._terminate(execution)
        async with execution.interaction_lock:
            try:
                if request.chars and not request.terminate:
                    await self._write_stdin(execution, request.chars.encode("utf-8"))
                return await self._wait_snapshot(
                    execution,
                    yield_time_ms=request.yield_time_ms,
                    max_output_tokens=request.max_output_tokens,
                    return_on_output=True,
                )
            except asyncio.CancelledError:
                execution.forced_error = "analysis_interrupted"
                await self._terminate(execution)
                await execution.done.wait()
                raise

    async def stage_session_data_file(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_id: str,
        relative_path: str,
        media_type: str,
        handle: BinaryIO,
        metadata: dict[str, JsonValue],
    ) -> AnalysisDataBinding:
        self._require_initialized()
        return await asyncio.to_thread(
            self.store.stage_session_data_file,
            analysis_session_scope_id(owner_id=owner_id, session_id=session_id),
            source_id=source_id,
            relative_path=relative_path,
            media_type=media_type,
            handle=handle,
            metadata=metadata,
        )

    async def commit_staged_session_data_files(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_ids: frozenset[str],
    ) -> tuple[str, ...]:
        self._require_initialized()
        return await asyncio.to_thread(
            self.store.commit_staged_session_data_files,
            analysis_session_scope_id(owner_id=owner_id, session_id=session_id),
            source_ids=source_ids,
        )

    async def rollback_session_data_files(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_ids: frozenset[str],
    ) -> None:
        self._require_initialized()
        await asyncio.to_thread(
            self.store.rollback_session_data_files,
            analysis_session_scope_id(owner_id=owner_id, session_id=session_id),
            source_ids=source_ids,
        )

    async def discard_staged_session_data_files(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_ids: frozenset[str],
    ) -> tuple[str, ...]:
        self._require_initialized()
        return await asyncio.to_thread(
            self.store.discard_staged_session_data_files,
            analysis_session_scope_id(owner_id=owner_id, session_id=session_id),
            source_ids=source_ids,
        )

    async def clone_session_data_files(
        self,
        *,
        owner_id: str,
        source_session_id: str,
        target_session_id: str,
        source_ids: frozenset[str],
    ) -> tuple[AnalysisDataBinding, ...]:
        self._require_initialized()
        return await asyncio.to_thread(
            self.store.clone_session_data_files,
            source_session_scope_id=analysis_session_scope_id(
                owner_id=owner_id,
                session_id=source_session_id,
            ),
            target_session_scope_id=analysis_session_scope_id(
                owner_id=owner_id,
                session_id=target_session_id,
            ),
            source_ids=source_ids,
        )

    async def session_data_binding(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_id: str,
    ) -> AnalysisDataBinding | None:
        self._require_initialized()
        return await asyncio.to_thread(
            self.store.session_data_binding,
            analysis_session_scope_id(owner_id=owner_id, session_id=session_id),
            source_id,
        )

    async def session_data_file(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_id: str,
    ) -> AnalysisDataFile | None:
        self._require_initialized()
        return await asyncio.to_thread(
            self.store.session_data_file,
            analysis_session_scope_id(owner_id=owner_id, session_id=session_id),
            source_id,
        )

    async def provider_image_data_url(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_id: str,
        detail: str,
        sha256: str,
        byte_length: int,
        media_type: str,
    ) -> str:
        self._require_initialized()
        data_file = await self.session_data_file(
            owner_id=owner_id,
            session_id=session_id,
            source_id=source_id,
        )
        if data_file is None:
            raise FileNotFoundError("Chat image attachment does not exist")
        if (
            data_file.sha256 != sha256
            or data_file.byte_length != byte_length
            or data_file.media_type != media_type
        ):
            raise AnalysisWorkspaceError("Chat image attachment identity changed")
        return await asyncio.to_thread(
            provider_image_data_url,
            data_file,
            detail=detail,
        )

    async def cancel_session(self, *, owner_id: str, session_id: str) -> None:
        self._require_initialized()
        session_scope_id = analysis_session_scope_id(
            owner_id=owner_id,
            session_id=session_id,
        )
        matching = [
            execution
            for execution in self.executions.values()
            if execution.request.workspace_scope.session_scope_id == session_scope_id
            and not execution.done.is_set()
        ]
        for execution in matching:
            execution.forced_error = "analysis_cancelled"
            await self._terminate(execution)
        if matching:
            await asyncio.gather(*(execution.done.wait() for execution in matching))

    async def prepare_session_deletion(
        self, *, owner_id: str, session_id: str
    ) -> tuple[str, ...]:
        await self.cancel_session(owner_id=owner_id, session_id=session_id)
        session_scope_id = analysis_session_scope_id(
            owner_id=owner_id, session_id=session_id
        )
        return await asyncio.to_thread(
            self.store.workspaces_for_session,
            session_scope_id,
        )

    async def commit_session_deletion(
        self, *, workspace_ids: tuple[str, ...]
    ) -> tuple[str, ...]:
        self._require_initialized()
        return await asyncio.to_thread(self.store.delete_workspaces, workspace_ids)

    async def delete_session_data(self, *, owner_id: str, session_id: str) -> None:
        self._require_initialized()
        workspace_ids = await self.prepare_session_deletion(
            owner_id=owner_id,
            session_id=session_id,
        )
        await self.commit_session_deletion(workspace_ids=workspace_ids)

    def resolve_artifact(
        self,
        workspace_id: str,
        execution_id: str,
        artifact_id: str,
        *,
        expected_session_scope_id: str,
    ) -> tuple[AnalysisArtifact, BinaryIO]:
        self._require_initialized()
        return self.store.resolve_artifact(
            workspace_id,
            execution_id,
            artifact_id,
            expected_session_scope_id=expected_session_scope_id,
        )

    async def aclose(self) -> None:
        async with self._lifecycle_lock:
            if self.closed:
                return
            self.closed = True
            running = [
                execution
                for execution in self.executions.values()
                if not execution.done.is_set()
            ]
            for execution in running:
                execution.forced_error = "analysis_cancelled"
                await self._terminate(execution)
            if running:
                await asyncio.gather(*(execution.done.wait() for execution in running))

    def _spawn(
        self,
        *,
        request: AnalysisExecRequest,
        execution_id: str,
        layout: WorkspaceLayout,
        data_files: tuple[AnalysisDataBinding, ...],
        workspace_input_files: tuple[AnalysisWorkspaceFile, ...],
        sandbox_policy_sha256: str,
        launcher_argv: tuple[str, ...],
        environment: dict[str, str],
        cwd: Path,
    ) -> _ManagedExecution:
        resource_launcher = Path(__file__).with_name("resource_launcher.py")
        argv = (
            sys.executable,
            str(resource_launcher),
            "--cpu-seconds",
            str(self.execution_policy.cpu_time_seconds),
            "--memory-bytes",
            str(self.execution_policy.memory_bytes),
            "--open-files",
            str(self.execution_policy.max_open_files),
            "--file-bytes",
            str(self.execution_policy.max_file_bytes),
            "--",
            *launcher_argv,
        )
        stdout_buffer = IncrementalOutputBuffer(self.execution_policy.max_output_bytes)
        stderr_buffer = IncrementalOutputBuffer(self.execution_policy.max_output_bytes)
        pty_master: int | None = None
        stdin: BinaryIO | None = None
        output_ready = asyncio.Event()
        if request.tty:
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
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                close_fds=True,
                bufsize=0,
            )
            stdin = process.stdin
            assert stdin is not None
            assert process.stdout is not None and process.stderr is not None
            os.set_blocking(stdin.fileno(), False)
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
        return _ManagedExecution(
            request=request,
            execution_id=execution_id,
            session_id=process.pid,
            process=process,
            layout=layout,
            data_files=data_files,
            workspace_input_files=workspace_input_files,
            sandbox_policy_sha256=sandbox_policy_sha256,
            started_at=_utc_now(),
            stdout=stdout_buffer,
            stderr=stderr_buffer,
            stdin=stdin,
            pty_master=pty_master,
            readers=readers,
            process_group=AnalysisProcessGroup(process.pid),
            output_ready=output_ready,
        )

    async def _monitor(self, execution: _ManagedExecution) -> None:
        try:
            started = time.monotonic()
            while execution.process.poll() is None:
                if time.monotonic() - started > self.execution_policy.wall_time_seconds:
                    execution.forced_error = "analysis_timeout"
                    await self._terminate(execution)
                    break
                usage = await asyncio.to_thread(execution.process_group.usage)
                if (
                    usage.processes > self.execution_policy.max_processes
                    or usage.memory_bytes > self.execution_policy.memory_bytes
                    or usage.cpu_seconds > self.execution_policy.cpu_time_seconds
                    or await asyncio.to_thread(
                        self.store.workspace_size_exceeded,
                        execution.request.workspace_scope.workspace_id,
                    )
                ):
                    execution.forced_error = "analysis_resource_limit"
                    await self._terminate(execution)
                    break
                await asyncio.sleep(0.1)
            # A completed command owns no background jobs. Retain the cached
            # group identity after leader exit and stop descendants before
            # accepting any generated files.
            await self._terminate(execution)
            await self._finish_output(execution)
            execution.result = await self._final_result(execution)
        except Exception:
            await self._terminate(execution)
            await self._finish_output(execution)
            finished_at = _utc_now()
            execution.result = self._base_result(
                execution,
                status="failed",
                finished_at=finished_at,
                exit_code=_normalized_exit_code(execution.process.returncode or 1),
                error_code="analysis_runtime_finalize_failed",
            )
            with contextlib.suppress(OSError, ValueError):
                await asyncio.to_thread(
                    self.store.persist_terminal,
                    execution.result,
                )
        finally:
            execution.done.set()
            # Wake an input operation waiting on pipe backpressure before its
            # descriptor is closed. Output tasks have already relinquished it.
            await asyncio.sleep(0)
            for stream in (
                execution.stdin,
                execution.process.stdout,
                execution.process.stderr,
            ):
                if stream is not None:
                    stream.close()
            if execution.pty_master is not None:
                os.close(execution.pty_master)
            workspace_id = execution.request.workspace_scope.workspace_id
            if self.active_workspaces.get(workspace_id) == execution.session_id:
                self.active_workspaces.pop(workspace_id, None)
            self._prune_terminal_executions()

    def _prune_terminal_executions(self) -> None:
        terminal = [
            execution
            for execution in self.executions.values()
            if execution.done.is_set()
        ]
        excess = len(terminal) - self.execution_policy.max_processes
        if excess <= 0:
            return
        for execution in sorted(terminal, key=lambda item: item.started_at)[:excess]:
            self.executions.pop(execution.session_id, None)

    async def _final_result(
        self, execution: _ManagedExecution
    ) -> AnalysisExecutionResult:
        finished_at = _utc_now()
        return_code = _normalized_exit_code(execution.process.returncode or 0)
        if execution.forced_error is not None:
            status: AnalysisStatus = (
                "cancelled"
                if execution.forced_error == "analysis_cancelled"
                else "failed"
            )
            result = self._base_result(
                execution,
                status=status,
                finished_at=finished_at,
                exit_code=return_code,
                error_code=execution.forced_error,
            )
            await asyncio.to_thread(self.store.persist_terminal, result)
            return result
        if return_code != 0:
            result = self._base_result(
                execution,
                status="failed",
                finished_at=finished_at,
                exit_code=return_code,
                error_code="command_execution_failed",
            )
            await asyncio.to_thread(self.store.persist_terminal, result)
            return result

        try:
            structured = await asyncio.to_thread(
                self.store.read_structured_output,
                execution.layout,
            )
            artifacts = await asyncio.to_thread(
                self.store.materialize_artifacts,
                execution.layout,
                structured.artifacts,
            )
            workspace_output_files = await asyncio.to_thread(
                self.store.workspace_files,
                execution.layout.work_dir,
            )
            await asyncio.to_thread(
                self.store.enforce_workspace_limit,
                execution.request.workspace_scope.workspace_id,
            )
        except AnalysisWorkspaceResourceLimitError as exc:
            result = self._base_result(
                execution,
                status="failed",
                finished_at=finished_at,
                exit_code=return_code,
                error_code="analysis_resource_limit",
                error_message=str(exc),
            )
            await asyncio.to_thread(self.store.persist_terminal, result)
            return result
        except (OSError, ValueError, ValidationError, AnalysisWorkspaceError) as exc:
            result = self._base_result(
                execution,
                status="failed",
                finished_at=finished_at,
                exit_code=return_code,
                error_code="analysis_result_invalid",
                error_message=str(exc),
            )
            await asyncio.to_thread(self.store.persist_terminal, result)
            return result

        published_output_hash = analysis_published_output_sha256(
            values=structured.values,
            artifacts=artifacts,
        )
        request_hash = analysis_request_hash(execution.request)
        shell = str(_resolve_shell(execution.request.shell))
        receipt = AnalysisExecutionReceipt.create(
            execution_id=execution.execution_id,
            workspace_scope=execution.request.workspace_scope,
            command=execution.request.command,
            command_sha256=sha256_hex(execution.request.command.encode("utf-8")),
            request_sha256=request_hash,
            shell=shell,
            workdir=execution.request.workdir,
            tty=execution.request.tty,
            login=execution.request.login,
            data_files=execution.data_files,
            data_manifest_sha256=analysis_data_manifest_sha256(execution.data_files),
            workspace_input_files=execution.workspace_input_files,
            workspace_input_manifest_sha256=analysis_workspace_manifest_sha256(
                execution.workspace_input_files
            ),
            workspace_output_files=workspace_output_files,
            workspace_output_manifest_sha256=analysis_workspace_manifest_sha256(
                workspace_output_files
            ),
            published_output_sha256=published_output_hash,
            runner_version=_RUNNER_VERSION,
            runtime_fingerprint=analysis_runtime_fingerprint(
                shell=shell,
                runner_version=_RUNNER_VERSION,
            ),
            sandbox_policy_sha256=execution.sandbox_policy_sha256,
            dependency_fingerprint=_dependency_fingerprint(),
            started_at=execution.started_at,
            finished_at=finished_at,
            duration_ms=_duration_ms(execution.started_at, finished_at),
            exit_code=return_code,
        )
        result = self._base_result(
            execution,
            status="succeeded",
            finished_at=finished_at,
            exit_code=return_code,
            values=structured.values,
            artifacts=artifacts,
            receipt=receipt,
        )
        await asyncio.to_thread(self.store.persist_terminal, result)
        return result

    def _base_result(
        self,
        execution: _ManagedExecution,
        *,
        status: AnalysisStatus,
        finished_at: datetime | None = None,
        exit_code: int | None = None,
        error_code: AnalysisExecutionErrorCode | None = None,
        error_message: str | None = None,
        values: tuple[AnalysisValue, ...] = (),
        artifacts: tuple[AnalysisArtifact, ...] = (),
        receipt: AnalysisExecutionReceipt | None = None,
    ) -> AnalysisExecutionResult:
        request = execution.request
        return AnalysisExecutionResult(
            workspace_id=request.workspace_scope.workspace_id,
            workspace_scope=request.workspace_scope,
            session_id=execution.session_id,
            execution_id=execution.execution_id,
            status=status,
            command=request.command,
            command_sha256=sha256_hex(request.command.encode("utf-8")),
            request_sha256=analysis_request_hash(request),
            shell=str(_resolve_shell(request.shell)),
            workdir=request.workdir,
            tty=request.tty,
            login=request.login,
            data_files=execution.data_files,
            data_manifest_sha256=analysis_data_manifest_sha256(execution.data_files),
            values=values,
            artifacts=artifacts,
            receipt=receipt,
            started_at=execution.started_at,
            finished_at=finished_at,
            duration_ms=(
                _duration_ms(execution.started_at, finished_at)
                if finished_at is not None
                else None
            ),
            exit_code=exit_code,
            error_code=error_code,
            error_message=error_message,
        )

    async def _wait_snapshot(
        self,
        execution: _ManagedExecution,
        *,
        yield_time_ms: int,
        max_output_tokens: int,
        return_on_output: bool,
    ) -> AnalysisExecutionResult:
        output_pending = (
            execution.stdout.has_pending() or execution.stderr.has_pending()
        )
        if not (return_on_output and output_pending):
            execution.output_ready.clear()
            output_pending = (
                execution.stdout.has_pending() or execution.stderr.has_pending()
            )
            if not (return_on_output and output_pending):
                waiters = [asyncio.create_task(execution.done.wait())]
                if return_on_output:
                    waiters.append(asyncio.create_task(execution.output_ready.wait()))
                _finished, pending = await asyncio.wait(
                    waiters,
                    timeout=yield_time_ms / 1000,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for waiter in pending:
                    waiter.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
        base = execution.result or self._base_result(execution, status="running")
        output_tokens = min(max_output_tokens, self.execution_policy.max_output_tokens)
        return base.model_copy(
            update={
                "stdout": execution.stdout.drain(output_tokens),
                "stderr": execution.stderr.drain(output_tokens),
            }
        )

    async def _terminate(self, execution: _ManagedExecution) -> None:
        async with execution.termination_lock:
            await asyncio.to_thread(execution.process_group.signal, signal.SIGTERM)
            deadline = time.monotonic() + self.execution_policy.terminate_grace_seconds
            while time.monotonic() < deadline:
                execution.process.poll()
                if not await asyncio.to_thread(execution.process_group.members):
                    break
                await asyncio.sleep(0.02)
            await asyncio.to_thread(execution.process_group.signal, signal.SIGKILL)
            await asyncio.to_thread(execution.process.wait)

    async def _finish_output(self, execution: _ManagedExecution) -> None:
        # EOF can outlive the leader, including through a detached pipe owner.
        # Match Codex's abortable output readers: drain, then release on expiry.
        _done, pending = await asyncio.wait(
            execution.readers,
            timeout=self.execution_policy.terminate_grace_seconds,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*execution.readers, return_exceptions=True)

    @staticmethod
    async def _write_stdin(execution: _ManagedExecution, value: bytes) -> None:
        if execution.done.is_set() or execution.process.poll() is not None:
            raise AnalysisProcessError("analysis process has already exited")
        descriptor = execution.pty_master
        if descriptor is None:
            if execution.stdin is None:
                raise AnalysisProcessError("analysis process stdin is unavailable")
            descriptor = execution.stdin.fileno()
        remaining = memoryview(value)

        def delivery_error() -> AnalysisStdinWriteError:
            return AnalysisStdinWriteError(
                "analysis process stdin closed after accepting "
                f"{len(value) - len(remaining)} "
                "bytes; inspect process output and workspace state before sending more "
                "input. Do not resend the original payload blindly."
            )

        while remaining:
            if execution.done.is_set():
                raise delivery_error()
            try:
                written = os.write(descriptor, remaining)
            except BlockingIOError:
                writable = asyncio.create_task(_wait_io(descriptor, writing=True))
                closed = asyncio.create_task(execution.done.wait())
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

    @staticmethod
    def _workdir(layout: WorkspaceLayout, relative_path: str) -> Path:
        workdir = layout.work_dir.joinpath(*Path(relative_path).parts).resolve()
        if not workdir.is_relative_to(layout.work_dir.resolve()):
            raise AnalysisRuntimePreparationError("analysis workdir escapes workspace")
        if not workdir.is_dir():
            raise AnalysisRuntimePreparationError("analysis workdir does not exist")
        return workdir


__all__ = [
    "AnalysisProcessError",
    "AnalysisRuntimePreparationError",
    "AnalysisServiceClosedError",
    "AnalysisStdinWriteError",
    "AnalysisUnknownExecutionError",
    "AnalysisWorkspaceExecutor",
    "AnalysisWorkspaceService",
]
