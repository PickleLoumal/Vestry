"""Codex-style unified command sessions over Vestry's persistent data workspace."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import importlib.metadata
import importlib.util
import io
import os
import secrets
import shutil
import signal
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from pydantic import JsonValue, ValidationError

from vestry.analysis_runtime.contracts import (
    AnalysisArtifact,
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionErrorCode,
    AnalysisExecutionPolicy,
    AnalysisExecutionReceipt,
    AnalysisExecutionResult,
    AnalysisLogSnapshot,
    AnalysisStatus,
    AnalysisStoredArtifact,
    AnalysisWorkspaceFile,
    AnalysisWorkspaceScope,
    AnalysisWriteRequest,
    analysis_data_manifest_sha256,
    analysis_published_output_sha256,
    analysis_request_hash,
    analysis_runtime_fingerprint,
    analysis_session_scope_id,
    analysis_workspace_manifest_sha256,
    sha256_hex,
)
from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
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
from vestry.runtime.command_process import (
    ProcessError,
    ProcessSession,
    StdinWriteError,
    pending_command_input,
)

_RUNNER_VERSION = "analysis-unified-exec-v4"


class AnalysisUnknownExecutionError(ProcessError):
    pass


class AnalysisServiceClosedError(ProcessError):
    pass


class AnalysisRuntimePreparationError(ProcessError):
    pass


class AnalysisWorkspaceExecutor(Protocol):
    async def read_spreadsheet(
        self, *, owner_id: str, session_id: str, request: dict
    ) -> dict: ...

    async def view_image(
        self,
        *,
        owner_id: str,
        session_id: str,
        workspace_scope: AnalysisWorkspaceScope,
        request: dict,
    ) -> dict: ...

    @property
    def execution_policy(self) -> AnalysisExecutionPolicy: ...

    async def analysis_exec(
        self, request: AnalysisExecRequest
    ) -> AnalysisExecutionResult: ...

    async def analysis_write(
        self, request: AnalysisWriteRequest
    ) -> AnalysisExecutionResult: ...

    def resolve_artifact(
        self,
        workspace_id: str,
        execution_id: str,
        artifact_id: str,
        *,
        expected_session_scope_id: str,
    ) -> tuple[AnalysisArtifact, BinaryIO]: ...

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


@dataclass(slots=True, kw_only=True)
class _ManagedExecution(ProcessSession):
    request: AnalysisExecRequest
    execution_id: str
    layout: WorkspaceLayout
    data_files: tuple[AnalysisDataBinding, ...]
    workspace_input_files: tuple[AnalysisWorkspaceFile, ...]
    sandbox_policy_sha256: str
    ledger_bridge: LedgerExecutionBridge | None = None
    ledger_result_cursor: int = 0
    ledger_error_cursor: int = 0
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
        read_roots: Callable[[], tuple[Path, ...]] | None = None,
        domain_query=None,
        domain_catalog=None,
    ) -> None:
        self.root = root
        self._read_roots = read_roots
        self._domain_query = domain_query
        self._domain_catalog = domain_catalog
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
                await asyncio.to_thread(self.store.migrate_published_artifacts)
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
        ledger_bridge = None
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
                        raise ProcessError(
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
                spreadsheet_sdk = Path(__file__).resolve().parent / "sdk"
                environment = {"PYTHONPATH": str(spreadsheet_sdk)}
                ledger_socket = None
                read_roots = (
                    layout.receipts_dir,
                    spreadsheet_sdk,
                    *(self._read_roots() if self._read_roots else ()),
                )
                if self._domain_query is not None:
                    sdk_root = Path(__file__).resolve().parents[1] / "vql" / "sdk"
                    library_roots = tuple(
                        dict.fromkeys(
                            Path(importlib.util.find_spec(name).origin).parent.parent
                            for name in ("pyarrow", "ibis")
                        )
                    )
                    read_roots = (*read_roots, sdk_root, *library_roots)
                    ledger_bridge = LedgerExecutionBridge(
                        domain_query=self._domain_query,
                        domain_catalog=self._domain_catalog,
                    )
                    ledger_socket = Path(await ledger_bridge.start())
                    read_roots = (*read_roots, ledger_socket.parent)
                    environment["VESTRY_LEDGER_SOCKET"] = str(ledger_socket)
                    environment["PYTHONPATH"] = os.pathsep.join(
                        map(str, (spreadsheet_sdk, sdk_root, *library_roots))
                    )
                from vestry.analysis_runtime.native_runtime import native_root

                if pdf_root := native_root():
                    read_roots = (*read_roots, pdf_root)
                from vestry.analysis_runtime.sdk.spreadsheet_client import (
                    native_root as spreadsheet_native_root,
                )

                if spreadsheet_root := spreadsheet_native_root():
                    read_roots = (*read_roots, spreadsheet_root)
                    environment["VESTRY_SPREADSHEET_RUNTIME"] = str(spreadsheet_root)
                sandbox_layout = SandboxLayout(
                    work_dir=layout.work_dir,
                    data_dir=layout.data_dir,
                    outputs_dir=layout.outputs_dir,
                    home_dir=layout.home_dir,
                    tmp_dir=layout.tmp_dir,
                    results_path=layout.results_path,
                    read_only_roots=read_roots,
                    network=request.unlimited,
                    ledger_socket=ledger_socket,
                )
                launch = sandbox.builder(
                    sandbox_layout,
                    SandboxCommand(
                        shell=shell,
                        command=request.command,
                        login=request.login,
                        workdir=workdir,
                        tty=request.tty,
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
                    raise ProcessError("analysis process capacity is exhausted")
                execution = self._spawn(
                    request=request,
                    execution_id=execution_id,
                    layout=layout,
                    data_files=data_files,
                    workspace_input_files=workspace_input_files,
                    sandbox_policy_sha256=launch.sandbox_policy_sha256,
                    launcher_argv=launch.argv,
                    environment={**launch.env, **environment},
                    cwd=workdir,
                )
                execution.ledger_bridge = ledger_bridge
                ledger_bridge = None  # The process monitor now owns the open listener.
                self.executions[execution.session_id] = execution
                self.active_workspaces[request.workspace_scope.workspace_id] = (
                    execution.session_id
                )
        except (AnalysisWorkspaceError, OSError, ValueError) as exc:
            raise AnalysisRuntimePreparationError(str(exc)) from exc
        finally:
            if ledger_bridge is not None:
                await ledger_bridge.close()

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
            await self._stop(execution, "analysis_interrupted")
            await execution.done.wait()
            raise

    async def analysis_write(
        self, request: AnalysisWriteRequest
    ) -> AnalysisExecutionResult:
        self._require_initialized()
        if request.execution_id is not None:
            execution = next(
                (
                    item
                    for item in self.executions.values()
                    if item.execution_id == request.execution_id
                ),
                None,
            )
            if execution is None:
                receipt = await self.archived_execution(
                    request.workspace_id,
                    request.execution_id,
                    session_scope_id=request.session_scope_id,
                )
                if receipt is not None:
                    if request.chars and not request.terminate:
                        raise ProcessError(
                            "Cannot write stdin to a finished analysis command"
                        )
                    # The archived receipt has no live cursor. Return its status
                    # without publishing old output or ledger proofs again.
                    return receipt.model_copy(
                        update={
                            "stdout": AnalysisLogSnapshot(),
                            "stderr": AnalysisLogSnapshot(),
                            "ledger_results": (),
                            "ledger_errors": (),
                        }
                    )
        else:
            execution = self.executions.get(request.session_id)
        if execution is None:
            raise AnalysisUnknownExecutionError(
                f"unknown analysis session: "
                f"{request.execution_id or request.session_id}"
            )
        if (
            execution.request.workspace_scope.session_scope_id
            != request.session_scope_id
            or (
                request.workspace_id is not None
                and execution.request.workspace_scope.workspace_id
                != request.workspace_id
            )
        ):
            raise PermissionError("analysis session belongs to another Chat session")

        # Termination must wake a blocked writer before waiting for its
        # interaction lock; cancellation cannot queue behind pipe backpressure.
        if request.terminate and not execution.done.is_set():
            await self._stop(execution, "analysis_cancelled")
        async with execution.interaction_lock:
            try:
                if request.chars and not request.terminate:
                    if not execution.request.tty and request.chars == "\x03":
                        await asyncio.to_thread(
                            execution.process_group.signal, signal.SIGINT
                        )
                    else:
                        await execution.write_stdin(request.chars.encode("utf-8"))
                return await self._wait_snapshot(
                    execution,
                    yield_time_ms=request.yield_time_ms,
                    max_output_tokens=request.max_output_tokens,
                    return_on_output=True,
                )
            except asyncio.CancelledError:
                await self._stop(execution, "analysis_interrupted")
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
        selected_source_ids: frozenset[str] = frozenset(),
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
            selected_source_ids=selected_source_ids,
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

    async def session_file_catalog(
        self,
        *,
        owner_id: str,
        session_id: str,
    ) -> tuple[tuple[AnalysisDataBinding, ...], tuple[AnalysisStoredArtifact, ...]]:
        self._require_initialized()
        scope = analysis_session_scope_id(owner_id=owner_id, session_id=session_id)
        bindings, artifacts = await asyncio.gather(
            asyncio.to_thread(self.store.session_data_bindings, scope),
            asyncio.to_thread(self.store.published_artifacts, scope),
        )
        return bindings, artifacts

    async def open_session_data_file(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_id: str,
    ) -> tuple[AnalysisDataBinding, BinaryIO] | None:
        self._require_initialized()
        return await asyncio.to_thread(
            self.store.open_session_data_file,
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
        return f"data:{data_file.media_type};base64,{data_file.content_base64}"

    async def _open_document_source(
        self, *, owner_id: str, session_id: str, source_id: str
    ):
        if not source_id.startswith("artifact:"):
            return await self.open_session_data_file(
                owner_id=owner_id,
                session_id=session_id,
                source_id=source_id,
            )
        _, artifacts = await self.session_file_catalog(
            owner_id=owner_id, session_id=session_id
        )
        scope = analysis_session_scope_id(owner_id=owner_id, session_id=session_id)
        for stored in artifacts:
            artifact = stored.artifact
            identity = hashlib.sha256(
                f"{stored.workspace_id}:{stored.execution_id}:{artifact.artifact_id}".encode()
            ).hexdigest()
            if source_id not in {
                f"artifact:{identity}",
                f"artifact:{stored.execution_id}:{artifact.artifact_id}",
            }:
                continue
            _, handle = self.resolve_artifact(
                stored.workspace_id,
                stored.execution_id,
                artifact.artifact_id,
                expected_session_scope_id=scope,
            )
            return AnalysisDataBinding(
                source_id=source_id,
                relative_path=artifact.relative_path,
                media_type=artifact.mime_type,
                sha256=artifact.sha256,
                byte_length=artifact.byte_length,
                metadata={"name": Path(artifact.relative_path).name},
            ), handle
        return None

    async def read_spreadsheet(
        self, *, owner_id: str, session_id: str, request: dict
    ) -> dict:
        from vestry.analysis_runtime.spreadsheets import (
            SpreadsheetRequest,
            read_spreadsheet,
        )

        selection = SpreadsheetRequest.model_validate(request)
        opened = await self._open_document_source(
            owner_id=owner_id, session_id=session_id, source_id=selection.source_id
        )
        if opened is None:
            raise FileNotFoundError("Workbook does not exist in this session")
        binding, handle = opened

        def extract():
            with handle:
                content = handle.read()
            if hashlib.sha256(content).hexdigest() != binding.sha256:
                raise AnalysisWorkspaceError("Workbook source identity changed")
            return read_spreadsheet(
                content,
                str(
                    binding.metadata.get("name")
                    or binding.metadata.get("filename")
                    or Path(binding.relative_path).name
                ),
                selection,
            )

        return await asyncio.to_thread(extract)

    async def view_image(
        self,
        *,
        owner_id: str,
        session_id: str,
        workspace_scope: AnalysisWorkspaceScope,
        request: dict,
    ) -> dict:
        from vestry.analysis_runtime.images import ViewImageRequest, prepare_image

        self._require_initialized()
        selection = ViewImageRequest.model_validate(request)
        session_scope = analysis_session_scope_id(
            owner_id=owner_id, session_id=session_id
        )
        if workspace_scope.session_scope_id != session_scope:
            raise AnalysisWorkspaceError("Image workspace belongs to another session")
        metadata: dict[str, JsonValue] = {"kind": "tool_image"}
        if selection.source_id is not None:
            opened = await self._open_document_source(
                owner_id=owner_id, session_id=session_id, source_id=selection.source_id
            )
            if opened is None:
                raise FileNotFoundError("Image source does not exist in this session")
            binding, handle = opened
            metadata["origin_source_id"] = binding.source_id
            metadata["origin_sha256"] = binding.sha256
        else:

            def open_workspace_image():
                if (
                    workspace_scope.workspace_id
                    not in self.store.workspaces_for_session(session_scope)
                ):
                    raise FileNotFoundError(
                        "Image workspace does not exist in this session"
                    )
                root = self.store.root / workspace_scope.workspace_id
                path = Path(selection.path)
                candidate = (
                    path if path.is_absolute() else root / "work" / path
                ).resolve()
                if not candidate.is_relative_to(root):
                    raise AnalysisWorkspaceError("Image path escapes its workspace")
                metadata["origin_workspace_path"] = str(candidate)
                return self.store.open_generated_file(
                    root, str(candidate.relative_to(root))
                )

            handle = await asyncio.to_thread(open_workspace_image)
            binding = None

        def prepare():
            with handle:
                content = handle.read()
            if (
                binding is not None
                and hashlib.sha256(content).hexdigest() != binding.sha256
            ):
                raise AnalysisWorkspaceError("Image source identity changed")
            return prepare_image(content)

        content, media_type, width, height = await asyncio.to_thread(prepare)
        name = (binding.metadata.get("name") or binding.metadata.get("filename") or Path(binding.relative_path).name
                if binding is not None else Path(selection.path).name)
        metadata["name"] = name
        source_id = f"view-image-{uuid.uuid4().hex}"
        staged = await self.stage_session_data_file(
            owner_id=owner_id,
            session_id=session_id,
            source_id=source_id,
            relative_path=f"images/{source_id}.{media_type.split('/')[-1]}",
            media_type=media_type,
            handle=io.BytesIO(content),
            metadata=metadata,
        )
        try:
            await self.commit_staged_session_data_files(
                owner_id=owner_id,
                session_id=session_id,
                source_ids=frozenset({source_id}),
            )
        except BaseException:
            await self.discard_staged_session_data_files(
                owner_id=owner_id,
                session_id=session_id,
                source_ids=frozenset({source_id}),
            )
            raise
        return {
            "image": {
                "source_id": staged.source_id,
                "name": name,
                "sha256": staged.sha256,
                "byte_length": staged.byte_length,
                "media_type": staged.media_type,
                "width": width,
                "height": height,
            },
            "detail": selection.detail,
        }

    async def archived_execution(self, workspace_id, execution_id, *, session_scope_id):
        result = await asyncio.to_thread(
            self.store.terminal_result, workspace_id, execution_id
        )
        if (
            result is None
            or result.workspace_scope.session_scope_id != session_scope_id
            or result.workspace_id != workspace_id
            or result.execution_id != execution_id
            or not result.terminal
        ):
            return None
        return result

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
            await self._stop(execution, "analysis_cancelled")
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
                await self._stop(execution, "analysis_cancelled")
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
        session_id = secrets.randbelow(99_000) + 1_000
        while session_id in self.executions:
            session_id = secrets.randbelow(99_000) + 1_000
        return _ManagedExecution.spawn(
            argv=argv,
            cwd=cwd,
            environment=environment,
            tty=request.tty,
            session_id=session_id,
            max_output_bytes=self.execution_policy.max_output_bytes,
            request=request,
            execution_id=execution_id,
            layout=layout,
            data_files=data_files,
            workspace_input_files=workspace_input_files,
            sandbox_policy_sha256=sandbox_policy_sha256,
        )

    async def _monitor(self, execution: _ManagedExecution) -> None:
        try:
            try:
                started = time.monotonic()
                while execution.process.poll() is None:
                    if (
                        not execution.request.tty
                        and time.monotonic() - started
                        > self.execution_policy.wall_time_seconds
                    ):
                        execution.forced_error = (
                            execution.forced_error or "analysis_timeout"
                        )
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
                        execution.forced_error = (
                            execution.forced_error or "analysis_resource_limit"
                        )
                        break
                    await asyncio.sleep(0.1)
                # A completed command owns no background jobs. Retain the cached
                # group identity after leader exit and stop descendants before
                # accepting any generated files.
                await execution.terminate(self.execution_policy.terminate_grace_seconds)
                await execution.finish_output(
                    self.execution_policy.terminate_grace_seconds
                )
            finally:
                if execution.ledger_bridge is not None:
                    await execution.ledger_bridge.close()
            result = (
                await self._final_result(execution)
                if execution.forced_error is None
                else None
            )
            # Match Codex CellState::commit_completion: cancellation can win
            # through all async finalization work, up to this no-await commit.
            if execution.forced_error is not None:
                result = self._base_result(
                    execution,
                    status=(
                        "cancelled"
                        if execution.forced_error == "analysis_cancelled"
                        else "failed"
                    ),
                    finished_at=_utc_now(),
                    exit_code=_normalized_exit_code(execution.process.returncode or 0),
                    error_code=execution.forced_error,
                )
            assert result is not None
            execution.result = result
            await asyncio.to_thread(self.store.persist_terminal, result)
        except Exception as exc:
            errors = [f"{type(exc).__name__}: {exc}"]
            # Cleanup is fallible too. Preserve the original failure and commit
            # a terminal result before waking callers, even if cleanup fails.
            for cleanup in (execution.terminate, execution.finish_output):
                try:
                    await cleanup(self.execution_policy.terminate_grace_seconds)
                except Exception as cleanup_error:
                    errors.append(
                        f"{cleanup.__name__}: {type(cleanup_error).__name__}: "
                        f"{cleanup_error}"
                    )
            finished_at = _utc_now()
            execution.result = self._base_result(
                execution,
                status="failed",
                finished_at=finished_at,
                exit_code=_normalized_exit_code(
                    execution.process.returncode
                    if execution.process.returncode is not None
                    else 1
                ),
                error_code="analysis_runtime_finalize_failed",
                error_message="; ".join(errors)[:32_768],
            )
            with contextlib.suppress(OSError, ValueError):
                await asyncio.to_thread(
                    self.store.persist_terminal,
                    execution.result,
                )
        finally:
            execution.done.set()
            execution.close_streams()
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
        if return_code != 0:
            result = self._base_result(
                execution,
                status="failed",
                finished_at=finished_at,
                exit_code=return_code,
                error_code="command_execution_failed",
            )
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
            return result

        published_output_hash = analysis_published_output_sha256(
            artifacts=artifacts,
        )
        request_hash = analysis_request_hash(execution.request)
        shell = str(_resolve_shell(execution.request.shell))
        receipt = AnalysisExecutionReceipt.create(
            execution_id=execution.execution_id,
            workspace_scope=execution.request.workspace_scope,
            command=execution.request.command,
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
            artifacts=artifacts,
            receipt=receipt,
        )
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
        artifacts: tuple[AnalysisArtifact, ...] = (),
        receipt: AnalysisExecutionReceipt | None = None,
    ) -> AnalysisExecutionResult:
        request = execution.request
        return AnalysisExecutionResult(
            vql_activity=tuple(execution.ledger_bridge.activity)
            if execution.ledger_bridge is not None
            else (),
            ledger_results=tuple(execution.ledger_bridge.results)
            if execution.ledger_bridge is not None
            else (),
            ledger_errors=tuple(execution.ledger_bridge.errors)
            if execution.ledger_bridge is not None
            else (),
            unlimited=request.unlimited,
            workspace_id=request.workspace_scope.workspace_id,
            workspace_scope=request.workspace_scope,
            session_id=execution.session_id,
            execution_id=execution.execution_id,
            status=status,
            command=request.command,
            request_sha256=analysis_request_hash(request),
            shell=str(_resolve_shell(request.shell)),
            workdir=request.workdir,
            tty=request.tty,
            login=request.login,
            data_files=execution.data_files,
            data_manifest_sha256=analysis_data_manifest_sha256(execution.data_files),
            artifacts=artifacts,
            receipt=receipt,
            stdout=execution.stdout.transcript(),
            stderr=execution.stderr.transcript(),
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
        if not return_on_output or not (
            execution.stdout.has_pending() or execution.stderr.has_pending()
        ):
            waiters = [asyncio.create_task(execution.done.wait())]
            activity = pending_command_input.get()
            if activity is not None:
                waiters.append(asyncio.create_task(activity.wait()))
            if return_on_output:
                # The pipe readers append and signal on this event loop. No
                # await separates the buffer check from clearing the signal.
                execution.output_ready.clear()
                waiters.append(asyncio.create_task(execution.output_ready.wait()))
            try:
                await asyncio.wait(
                    waiters,
                    timeout=yield_time_ms / 1000,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for waiter in waiters:
                    if not waiter.done():
                        waiter.cancel()
                await asyncio.gather(*waiters, return_exceptions=True)
        base = (
            execution.result
            if execution.done.is_set()
            else self._base_result(execution, status="running")
        )
        assert base is not None
        # A completed VQL call owns its proof independently of the shell lifetime.
        # Like stdout, deliver each completed result once; the terminal archive
        # retains all results for the execution.
        ledger_results = base.ledger_results[execution.ledger_result_cursor :]
        execution.ledger_result_cursor = len(base.ledger_results)
        ledger_errors = base.ledger_errors[execution.ledger_error_cursor :]
        execution.ledger_error_cursor = len(base.ledger_errors)
        # One call has one model-output budget, shared across both streams.
        output_bytes = max_output_tokens * 4
        stdout_bytes = min(
            execution.stdout.pending_bytes,
            max(output_bytes // 2, output_bytes - execution.stderr.pending_bytes),
        )
        return base.model_copy(
            update={
                "ledger_results": ledger_results,
                "ledger_errors": ledger_errors,
                "stdout": execution.stdout.drain_bytes(stdout_bytes),
                "stderr": execution.stderr.drain_bytes(
                    output_bytes - stdout_bytes
                ).match_ledger_traceback(base.ledger_errors),
            }
        )

    async def _stop(
        self, execution: _ManagedExecution, reason: AnalysisExecutionErrorCode
    ) -> None:
        if execution.result is not None:
            return  # Completion already committed; persistence may still be running.
        execution.forced_error = execution.forced_error or reason
        await execution.terminate(self.execution_policy.terminate_grace_seconds)

    @staticmethod
    def _workdir(layout: WorkspaceLayout, relative_path: str) -> Path:
        workdir = layout.work_dir.joinpath(*Path(relative_path).parts).resolve()
        if not workdir.is_relative_to(layout.work_dir.resolve()):
            raise AnalysisRuntimePreparationError("analysis workdir escapes workspace")
        if not workdir.is_dir():
            raise AnalysisRuntimePreparationError("analysis workdir does not exist")
        return workdir


__all__ = [
    "AnalysisRuntimePreparationError",
    "AnalysisServiceClosedError",
    "AnalysisUnknownExecutionError",
    "AnalysisWorkspaceExecutor",
    "AnalysisWorkspaceService",
    "ProcessError",
    "StdinWriteError",
]
