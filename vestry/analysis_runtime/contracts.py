"""Canonical contracts for Vestry's persistent analysis command runtime."""

from __future__ import annotations

import base64
import hashlib
import re
import sys
from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from vestry.canonical_json import canonical_json_bytes
from vestry.vql.sdk.ledger_client import diagnostic_message

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_PATTERN = r"^[a-f0-9]{64}$"
_DECIMAL_PATTERN = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
# Match the NAME tokens consumed by expression_variables, including Unicode.
ANALYSIS_VARIABLE_PATTERN = r"^[^\W\d]\w*$"
DEFAULT_ANALYSIS_OUTPUT_TOKENS = 10_000
# macOS /bin/sh is Bash 3.2: its heredocs ignore TMPDIR and fall back to
# the current directory. zsh supports an explicitly scoped TMPPREFIX.
DEFAULT_ANALYSIS_SHELL = "/bin/zsh" if sys.platform == "darwin" else "/bin/sh"


class AnalysisContract(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")


def sha256_hex(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def validate_identifier(value: str, *, label: str) -> str:
    if not _IDENTIFIER_PATTERN.fullmatch(value):
        raise ValueError(f"{label} contains unsupported characters")
    return value


def _validate_relative_path(value: str, *, label: str) -> str:
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or not path.parts
        or any(part in {"", ".", ".."} for part in path.parts)
        or "\\" in value
    ):
        raise ValueError(f"{label} must stay inside its workspace directory")
    return value


def analysis_session_scope_id(*, owner_id: str, session_id: str) -> str:
    owner = owner_id.strip()
    session = session_id.strip()
    if not owner or not session:
        raise RuntimeError("analysis workspace requires an owned session")
    digest = sha256_hex(
        canonical_json_bytes(["analysis-session-scope-v2", owner, session])
    )
    return f"analysis_session_{digest[:40]}"


class AnalysisWorkspaceScope(AnalysisContract):
    """Opaque owner/session/ledger scope for one persistent workspace."""

    workspace_id: str = Field(min_length=1, max_length=128)
    session_scope_id: str = Field(min_length=1, max_length=128)
    ledger_scope_id: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_scope(self) -> AnalysisWorkspaceScope:
        validate_identifier(self.workspace_id, label="workspace_id")
        validate_identifier(self.session_scope_id, label="session_scope_id")
        validate_identifier(self.ledger_scope_id, label="ledger_scope_id")
        return self


class AnalysisDataFile(AnalysisContract):
    """One immutable host-projected data file available to every later command."""

    source_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1)
    media_type: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)

    @classmethod
    def from_bytes(
        cls,
        *,
        source_id: str,
        relative_path: str,
        media_type: str,
        content: bytes,
        metadata: dict[str, JsonValue] | None = None,
    ) -> AnalysisDataFile:
        return cls(
            source_id=validate_identifier(source_id, label="source_id"),
            relative_path=_validate_relative_path(
                relative_path, label="data file path"
            ),
            media_type=media_type,
            content_base64=base64.b64encode(content).decode("ascii"),
            metadata={} if metadata is None else metadata,
            sha256=sha256_hex(content),
            byte_length=len(content),
        )

    @classmethod
    def from_json(
        cls,
        *,
        source_id: str,
        relative_path: str,
        data: JsonValue,
        metadata: dict[str, JsonValue] | None = None,
    ) -> AnalysisDataFile:
        return cls.from_bytes(
            source_id=source_id,
            relative_path=relative_path,
            media_type="application/json",
            content=canonical_json_bytes(data),
            metadata=metadata,
        )

    def content(self) -> bytes:
        return base64.b64decode(self.content_base64, validate=True)

    @model_validator(mode="after")
    def validate_content(self) -> AnalysisDataFile:
        validate_identifier(self.source_id, label="source_id")
        _validate_relative_path(self.relative_path, label="data file path")
        try:
            content = self.content()
        except (ValueError, TypeError) as exc:
            raise ValueError("analysis data content is not valid base64") from exc
        if len(content) != self.byte_length or sha256_hex(content) != self.sha256:
            raise ValueError("analysis data manifest does not match its content")
        return self


class AnalysisDataBinding(AnalysisContract):
    """Runtime-owned immutable identity for a projected data file."""

    source_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1)
    media_type: str = Field(min_length=1, max_length=255)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)

    @classmethod
    def from_data_file(cls, value: AnalysisDataFile) -> AnalysisDataBinding:
        return cls(
            source_id=value.source_id,
            relative_path=value.relative_path,
            media_type=value.media_type,
            metadata=value.metadata,
            sha256=value.sha256,
            byte_length=value.byte_length,
        )

    @model_validator(mode="after")
    def validate_binding(self) -> AnalysisDataBinding:
        validate_identifier(self.source_id, label="source_id")
        _validate_relative_path(self.relative_path, label="data file path")
        return self


class AnalysisWorkspaceFile(AnalysisContract):
    """Content identity for one mutable workspace file at a receipt boundary."""

    relative_path: str = Field(min_length=1)
    file_type: Literal["file", "symlink"]
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)
    link_target: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def validate_file(self) -> AnalysisWorkspaceFile:
        _validate_relative_path(self.relative_path, label="workspace file path")
        if self.file_type == "symlink" and self.link_target is None:
            raise ValueError("workspace symlink requires its link target")
        if self.file_type == "file" and self.link_target is not None:
            raise ValueError("workspace regular file cannot have a link target")
        return self


def analysis_data_manifest_sha256(values: tuple[AnalysisDataBinding, ...]) -> str:
    ordered = sorted(
        (item.model_dump(mode="json") for item in values),
        key=lambda item: (str(item["relative_path"]), str(item["source_id"])),
    )
    return sha256_hex(canonical_json_bytes(ordered))


def analysis_workspace_manifest_sha256(
    values: tuple[AnalysisWorkspaceFile, ...],
) -> str:
    ordered = sorted(
        (item.model_dump(mode="json") for item in values),
        key=lambda item: str(item["relative_path"]),
    )
    return sha256_hex(canonical_json_bytes(ordered))


class AnalysisArtifactRegistration(AnalysisContract):
    artifact_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1)
    mime_type: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def validate_registration(self) -> AnalysisArtifactRegistration:
        validate_identifier(self.artifact_id, label="artifact_id")
        _validate_relative_path(self.relative_path, label="artifact path")
        return self


class AnalysisArtifact(AnalysisArtifactRegistration):
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)


class AnalysisStoredArtifact(AnalysisContract):
    """A published file, owned by a session independently of its scratch workspace."""

    workspace_id: str
    execution_id: str
    artifact: AnalysisArtifact


class AnalysisStructuredOutput(AnalysisContract):
    """Files selected by the author for publication after successful execution."""

    artifacts: tuple[AnalysisArtifactRegistration, ...] = ()

    @model_validator(mode="after")
    def validate_unique_outputs(self) -> AnalysisStructuredOutput:
        artifact_ids = [item.artifact_id for item in self.artifacts]
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError("analysis artifact IDs must be unique")
        return self


def analysis_published_output_sha256(
    *,
    artifacts: tuple[AnalysisArtifact, ...],
) -> str:
    """Hash the published artifact content identities."""

    return sha256_hex(
        canonical_json_bytes(
            {
                "artifacts": [item.model_dump(mode="json") for item in artifacts],
            }
        )
    )


class AnalysisLogSnapshot(AnalysisContract):
    """Only output not returned by an earlier exec/write call."""

    text: str = ""
    total_bytes: int = Field(default=0, ge=0)
    omitted_bytes: int = Field(default=0, ge=0)
    diagnostic_text: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def match_ledger_traceback(
        self, errors: tuple[dict[str, JsonValue], ...]
    ) -> AnalysisLogSnapshot:
        """Project independent stderr, retaining the raw execution transcript."""
        if not errors or self.omitted_bytes:
            return self
        prefix, marker, trace = self.text.rpartition(
            "Traceback (most recent call last):\n"
        )
        if not marker or (prefix and not prefix.endswith("\n")):
            return self
        failure = re.search(
            r"^(?:vestry\.vql\.sdk\.)?ledger_client\.VQLError: (.+)\Z",
            trace.rstrip("\n"),
            flags=re.MULTILINE | re.DOTALL,
        )
        if failure and any(
            diagnostic_message(error["message"], error.get("details") or {})
            == failure[1]
            for error in errors
            if isinstance(error.get("message"), str)
        ):
            return self.model_copy(update={"diagnostic_text": prefix})
        return self


class AnalysisExecutionPolicy(AnalysisContract):
    """Process and workspace resource budgets owned by application composition."""

    terminate_grace_seconds: float = Field(default=0.5, gt=0.0, le=10.0)
    wall_time_seconds: float = Field(
        default=300.0,
        ge=1.0,
        le=3600.0,
        description=(
            "Wall time limit for noninteractive commands, "
            "excluding interactive session lifetime."
        ),
    )
    cpu_time_seconds: int = Field(default=240, ge=1, le=3600)
    memory_bytes: int = Field(default=2 * 1024**3, ge=128 * 1024**2)
    max_processes: int = Field(default=64, ge=1, le=256)
    max_open_files: int = Field(default=256, ge=32, le=4096)
    max_file_bytes: int = Field(default=256 * 1024**2, ge=1024**2)
    max_workspace_bytes: int = Field(default=1024**3, ge=16 * 1024**2)
    max_output_bytes: int = Field(default=1024**2, ge=4096, le=16 * 1024**2)
    workspace_ttl_seconds: int = Field(default=7 * 24 * 3600, ge=3600)


type AnalysisStatus = Literal["running", "succeeded", "failed", "cancelled"]
type AnalysisExecutionErrorCode = Literal[
    "command_execution_failed",
    "analysis_result_invalid",
    "analysis_timeout",
    "analysis_resource_limit",
    "analysis_runtime_prepare_failed",
    "analysis_launch_failed",
    "analysis_runtime_finalize_failed",
    "analysis_interrupted",
    "analysis_cancelled",
]

ANALYSIS_REPAIRABLE_FAILURE_CODES = frozenset(
    {"command_execution_failed", "analysis_result_invalid"}
)
ANALYSIS_DEPENDENCY_FAILURE_CODES = frozenset(
    {
        "analysis_timeout",
        "analysis_resource_limit",
        "analysis_runtime_prepare_failed",
        "analysis_launch_failed",
        "analysis_runtime_finalize_failed",
        "analysis_interrupted",
    }
)
ANALYSIS_FAILURE_ERROR_CODES = (
    ANALYSIS_REPAIRABLE_FAILURE_CODES | ANALYSIS_DEPENDENCY_FAILURE_CODES
)


class AnalysisExecutionReceipt(AnalysisContract):
    """Host-authored provenance receipt for one completed command."""

    schema_version: Literal[1] = 1
    execution_id: str = Field(min_length=1, max_length=128)
    workspace_scope: AnalysisWorkspaceScope
    command: str = Field(min_length=1, max_length=1024 * 1024)
    request_sha256: str = Field(pattern=_SHA256_PATTERN)
    shell: str = Field(min_length=1, max_length=1024)
    workdir: str = Field(min_length=1)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataBinding, ...] = ()
    data_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    workspace_input_files: tuple[AnalysisWorkspaceFile, ...] = ()
    workspace_input_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    workspace_output_files: tuple[AnalysisWorkspaceFile, ...] = ()
    workspace_output_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    published_output_sha256: str = Field(pattern=_SHA256_PATTERN)
    runner_version: str = Field(min_length=1, max_length=64)
    runtime_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    sandbox_policy_sha256: str = Field(pattern=_SHA256_PATTERN)
    dependency_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    started_at: datetime
    finished_at: datetime
    duration_ms: int = Field(ge=0)
    exit_code: int
    receipt_sha256: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(cls, **values: object) -> AnalysisExecutionReceipt:
        payload = dict(values)
        payload.pop("receipt_sha256", None)
        provisional = cls.model_construct(receipt_sha256="0" * 64, **payload)
        hash_payload = provisional.model_dump(mode="json", exclude={"receipt_sha256"})
        return cls(
            **payload,
            receipt_sha256=sha256_hex(canonical_json_bytes(hash_payload)),
        )

    @model_validator(mode="after")
    def validate_receipt(self) -> AnalysisExecutionReceipt:
        validate_identifier(self.execution_id, label="execution_id")
        return self


class AnalysisVqlOperation(AnalysisContract):
    """Actual native operations reached by a command, independent of its code."""

    operation: Literal["catalog", "query", "write"]
    completed: bool | None = Field(default=None, exclude_if=lambda value: value is None)
    targets: tuple[str, ...] = ()
    queries: tuple[dict[str, JsonValue], ...] = ()
    views: tuple[dict[str, JsonValue], ...] = ()
    joins: tuple[dict[str, JsonValue], ...] = ()
    outputs: tuple[str, ...] = ()


class AnalysisExecutionResult(AnalysisContract):
    vql_activity: tuple[AnalysisVqlOperation, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # Historical execution archives retain raw authored documents. This field
    # has no live producer or answer-publication consumer.
    answer: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    ledger_results: tuple[dict[str, JsonValue], ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    ledger_errors: tuple[dict[str, JsonValue], ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    unlimited: bool = Field(default=False, exclude_if=lambda value: not value)
    workspace_id: str = Field(min_length=1, max_length=128)
    workspace_scope: AnalysisWorkspaceScope
    session_id: int = Field(ge=1)
    execution_id: str = Field(min_length=1, max_length=128)
    status: AnalysisStatus
    command: str = Field(min_length=1, max_length=1024 * 1024)
    request_sha256: str = Field(pattern=_SHA256_PATTERN)
    shell: str = Field(min_length=1, max_length=1024)
    workdir: str = Field(min_length=1)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataBinding, ...] = ()
    data_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    stdout: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    stderr: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    artifacts: tuple[AnalysisArtifact, ...] = ()
    receipt: AnalysisExecutionReceipt | None = None
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    exit_code: int | None = None
    error_code: AnalysisExecutionErrorCode | None = None
    error_message: str | None = Field(default=None, min_length=1)

    @property
    def terminal(self) -> bool:
        return self.status != "running"

    @model_validator(mode="after")
    def validate_result(self) -> AnalysisExecutionResult:
        validate_identifier(self.workspace_id, label="workspace_id")
        validate_identifier(self.execution_id, label="execution_id")
        if self.workspace_scope.workspace_id != self.workspace_id:
            raise ValueError("execution workspace scope identity is invalid")
        if self.terminal:
            if (
                self.finished_at is None
                or self.duration_ms is None
                or self.exit_code is None
            ):
                raise ValueError("terminal execution requires completion fields")
        elif any(
            value is not None
            for value in (self.finished_at, self.duration_ms, self.exit_code)
        ):
            raise ValueError("running execution cannot include completion fields")
        if self.status == "succeeded":
            if (
                self.error_code is not None
                or self.error_message is not None
                or self.receipt is None
            ):
                raise ValueError("successful execution requires its receipt only")
            if self.receipt.execution_id != self.execution_id:
                raise ValueError("execution receipt identity is invalid")
            receipt_fields = {
                "workspace_scope": self.workspace_scope,
                "command": self.command,
                "request_sha256": self.request_sha256,
                "shell": self.shell,
                "workdir": self.workdir,
                "tty": self.tty,
                "login": self.login,
                "data_files": self.data_files,
                "data_manifest_sha256": self.data_manifest_sha256,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "duration_ms": self.duration_ms,
                "exit_code": self.exit_code,
            }
            for field_name, expected in receipt_fields.items():
                if getattr(self.receipt, field_name) != expected:
                    raise ValueError(
                        f"execution receipt {field_name} does not match its result"
                    )
        elif self.status == "running":
            if (
                self.error_code is not None
                or self.error_message is not None
                or self.receipt is not None
            ):
                raise ValueError("running execution cannot publish receipt or error")
        else:
            if self.status == "cancelled" and self.error_code != "analysis_cancelled":
                raise ValueError("cancelled execution requires analysis_cancelled")
            if (
                self.status == "failed"
                and self.error_code not in ANALYSIS_FAILURE_ERROR_CODES
            ):
                raise ValueError("failed execution requires a canonical failure code")
            if self.artifacts or self.receipt is not None:
                raise ValueError("unsuccessful execution cannot publish outputs")
        return self


class AnalysisExecRequest(AnalysisContract):
    # Set by the admitted turn, never by generated command arguments.
    unlimited: bool = False
    workspace_scope: AnalysisWorkspaceScope
    command: str = Field(min_length=1, max_length=1024 * 1024)
    shell: str = Field(default=DEFAULT_ANALYSIS_SHELL, min_length=1, max_length=1024)
    workdir: str = Field(default=".", min_length=1)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataFile, ...] = ()
    yield_time_ms: int = Field(default=10_000, ge=250, le=30_000)
    max_output_tokens: int = Field(
        default=DEFAULT_ANALYSIS_OUTPUT_TOKENS, ge=1, le=262_144
    )

    @model_validator(mode="after")
    def validate_request(self) -> AnalysisExecRequest:
        workdir = PurePosixPath(self.workdir)
        if workdir.is_absolute() or ".." in workdir.parts or "\\" in self.workdir:
            raise ValueError(
                "analysis workdir must stay inside its workspace directory"
            )
        paths = [item.relative_path for item in self.data_files]
        sources = [item.source_id for item in self.data_files]
        if len(paths) != len(set(paths)) or len(sources) != len(set(sources)):
            raise ValueError("analysis data paths and source IDs must be unique")
        return self


class AnalysisWriteRequest(AnalysisContract):
    session_scope_id: str = Field(min_length=1, max_length=128)
    workspace_id: str | None = None
    execution_id: str | None = None
    session_id: int | None = Field(default=None, ge=1)
    chars: str = Field(default="", max_length=1024 * 1024)
    yield_time_ms: int = Field(default=5_000, ge=250, le=300_000)
    max_output_tokens: int = Field(
        default=DEFAULT_ANALYSIS_OUTPUT_TOKENS, ge=1, le=262_144
    )
    terminate: bool = False

    @model_validator(mode="after")
    def validate_request(self) -> AnalysisWriteRequest:
        validate_identifier(self.session_scope_id, label="session_scope_id")
        if (self.execution_id is None) == (self.session_id is None):
            raise ValueError("Supply exactly one execution handle")
        if self.execution_id is not None:
            validate_identifier(self.execution_id, label="execution_id")
            if self.workspace_id is None:
                raise ValueError("An execution ID requires its workspace scope")
        return self


def analysis_request_hash(request: AnalysisExecRequest) -> str:
    payload = {
        "workspace_scope": request.workspace_scope.model_dump(mode="json"),
        "command": request.command,
        "shell": request.shell,
        "workdir": request.workdir,
        "tty": request.tty,
        "login": request.login,
        "data_files": [
            AnalysisDataBinding.from_data_file(item).model_dump(mode="json")
            for item in request.data_files
        ],
    }
    return sha256_hex(canonical_json_bytes(payload))


def analysis_runtime_fingerprint(*, shell: str, runner_version: str) -> str:
    return sha256_hex(
        canonical_json_bytes({"shell": shell, "runner_version": runner_version})
    )


__all__ = [
    "ANALYSIS_DEPENDENCY_FAILURE_CODES",
    "ANALYSIS_FAILURE_ERROR_CODES",
    "ANALYSIS_REPAIRABLE_FAILURE_CODES",
    "AnalysisArtifact",
    "AnalysisArtifactRegistration",
    "AnalysisDataBinding",
    "AnalysisDataFile",
    "AnalysisExecRequest",
    "AnalysisExecutionErrorCode",
    "AnalysisExecutionPolicy",
    "AnalysisExecutionReceipt",
    "AnalysisExecutionResult",
    "AnalysisLogSnapshot",
    "AnalysisStatus",
    "AnalysisStructuredOutput",
    "AnalysisWorkspaceScope",
    "AnalysisWriteRequest",
    "analysis_data_manifest_sha256",
    "analysis_published_output_sha256",
    "analysis_request_hash",
    "analysis_runtime_fingerprint",
    "analysis_session_scope_id",
    "sha256_hex",
]
