"""Canonical contracts for Vestry's persistent analysis command runtime."""

from __future__ import annotations

import base64
import hashlib
import re
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from vestry.canonical_json import canonical_json_bytes
from vestry.ledger.currencies import normalize_currency_code

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_PATTERN = r"^[a-f0-9]{64}$"
_DECIMAL_PATTERN = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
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
    scope_sha256: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(
        cls,
        *,
        workspace_id: str,
        session_scope_id: str,
        ledger_scope_id: str,
    ) -> AnalysisWorkspaceScope:
        payload = {
            "workspace_id": workspace_id,
            "session_scope_id": session_scope_id,
            "ledger_scope_id": ledger_scope_id,
        }
        return cls(**payload, scope_sha256=sha256_hex(canonical_json_bytes(payload)))

    @model_validator(mode="after")
    def validate_scope(self) -> AnalysisWorkspaceScope:
        validate_identifier(self.workspace_id, label="workspace_id")
        validate_identifier(self.session_scope_id, label="session_scope_id")
        validate_identifier(self.ledger_scope_id, label="ledger_scope_id")
        expected = sha256_hex(
            canonical_json_bytes(
                {
                    "workspace_id": self.workspace_id,
                    "session_scope_id": self.session_scope_id,
                    "ledger_scope_id": self.ledger_scope_id,
                }
            )
        )
        if self.scope_sha256 != expected:
            raise ValueError("analysis workspace scope hash is invalid")
        return self


class AnalysisDataFile(AnalysisContract):
    """One immutable host-projected data file available to every later command."""

    source_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1, max_length=512)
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
    relative_path: str = Field(min_length=1, max_length=512)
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

    relative_path: str = Field(min_length=1, max_length=512)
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


class AnalysisValue(AnalysisContract):
    """A numeric program output with financial semantics but no provenance claims."""

    key: str = Field(min_length=1, max_length=128)
    label: str | None = Field(default=None, min_length=1, max_length=256)
    value: str
    unit: str | None = Field(default=None, min_length=1, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    kind: Literal["derived", "simulation", "observation"] = "derived"
    measure: str = Field(min_length=1, max_length=128)
    calculation_method: str = Field(min_length=1, max_length=256)
    entity_id: str | None = Field(default=None, min_length=1, max_length=256)
    period_id: str | None = Field(default=None, min_length=1, max_length=256)
    temporal_scope: str | None = Field(default=None, min_length=1, max_length=512)
    entity_scope: str | None = Field(default=None, min_length=1, max_length=512)
    aggregation: str | None = Field(default=None, min_length=1, max_length=128)
    scenario_id: str | None = Field(default=None, min_length=1, max_length=256)
    per_unit: str | None = Field(default=None, min_length=1, max_length=128)
    group: str | None = Field(default=None, min_length=1, max_length=128)
    precision: int | None = Field(default=None, ge=0, le=28)
    rounding: str | None = Field(default=None, min_length=1, max_length=64)
    scope_relation: Literal["same_scope", "comparison"] = "same_scope"

    @model_validator(mode="after")
    def validate_numeric_value(self) -> AnalysisValue:
        if not _DECIMAL_PATTERN.fullmatch(self.value):
            raise ValueError("analysis value is not a canonical decimal string")
        try:
            decimal_value = Decimal(self.value)
        except InvalidOperation as exc:
            raise ValueError("analysis value is not a decimal number") from exc
        if not decimal_value.is_finite():
            raise ValueError("analysis values must be finite")
        if decimal_value.is_zero() and self.value.startswith("-"):
            raise ValueError("analysis value cannot use negative zero")
        fractional_digits = (
            len(self.value.rsplit(".", 1)[1]) if "." in self.value else 0
        )
        if self.precision is not None and fractional_digits != self.precision:
            raise ValueError("analysis value does not match its declared precision")
        if self.currency is not None:
            if normalize_currency_code(self.currency) != self.currency:
                raise ValueError(
                    "analysis value currency must be a canonical ISO 4217 code"
                )
            if self.unit is not None:
                raise ValueError("analysis value must use currency or unit, not both")
            if self.measure.casefold() in {
                "percentage", "percent", "ratio", "count", "record_count"
            }:
                raise ValueError(
                    f"analysis measure {self.measure!r} is non-monetary; remove "
                    "currency and declare unit=percent, scalar, or count as appropriate"
                )
        elif self.unit is None:
            raise ValueError("analysis value must declare currency or unit")
        return self


class AnalysisArtifactRegistration(AnalysisContract):
    artifact_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1, max_length=512)
    mime_type: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def validate_registration(self) -> AnalysisArtifactRegistration:
        validate_identifier(self.artifact_id, label="artifact_id")
        _validate_relative_path(self.relative_path, label="artifact path")
        return self


class AnalysisArtifact(AnalysisArtifactRegistration):
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)


class AnalysisStructuredOutput(AnalysisContract):
    """Optional structured values and artifacts emitted by the program."""

    values: tuple[AnalysisValue, ...] = ()
    artifacts: tuple[AnalysisArtifactRegistration, ...] = ()

    @model_validator(mode="after")
    def validate_unique_outputs(self) -> AnalysisStructuredOutput:
        value_keys = [item.key for item in self.values]
        artifact_ids = [item.artifact_id for item in self.artifacts]
        if len(value_keys) != len(set(value_keys)):
            raise ValueError("analysis value keys must be unique")
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError("analysis artifact IDs must be unique")
        return self


def analysis_published_output_sha256(
    *,
    values: tuple[AnalysisValue, ...],
    artifacts: tuple[AnalysisArtifact, ...],
) -> str:
    """Hash the runtime-materialized values and artifact content identities."""

    return sha256_hex(
        canonical_json_bytes(
            {
                "values": [item.model_dump(mode="json") for item in values],
                "artifacts": [item.model_dump(mode="json") for item in artifacts],
            }
        )
    )


class AnalysisLogSnapshot(AnalysisContract):
    """Only output not returned by an earlier exec/write call."""

    text: str = ""
    total_bytes: int = Field(default=0, ge=0)
    omitted_bytes: int = Field(default=0, ge=0)


class AnalysisExecutionPolicy(AnalysisContract):
    """Process and workspace resource budgets owned by application composition."""

    terminate_grace_seconds: float = Field(default=0.5, gt=0.0, le=10.0)
    wall_time_seconds: float = Field(default=300.0, ge=1.0, le=3600.0)
    cpu_time_seconds: int = Field(default=240, ge=1, le=3600)
    memory_bytes: int = Field(default=2 * 1024**3, ge=128 * 1024**2)
    max_processes: int = Field(default=64, ge=1, le=256)
    max_open_files: int = Field(default=256, ge=32, le=4096)
    max_file_bytes: int = Field(default=256 * 1024**2, ge=1024**2)
    max_workspace_bytes: int = Field(default=1024**3, ge=16 * 1024**2)
    max_output_bytes: int = Field(default=1024**2, ge=4096, le=16 * 1024**2)
    max_output_tokens: int = Field(default=10_000, ge=1, le=262_144)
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
    command_sha256: str = Field(pattern=_SHA256_PATTERN)
    request_sha256: str = Field(pattern=_SHA256_PATTERN)
    shell: str = Field(min_length=1, max_length=1024)
    workdir: str = Field(min_length=1, max_length=512)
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
        if sha256_hex(self.command.encode("utf-8")) != self.command_sha256:
            raise ValueError("analysis receipt command hash is invalid")
        if analysis_data_manifest_sha256(self.data_files) != self.data_manifest_sha256:
            raise ValueError("analysis receipt data manifest hash is invalid")
        if (
            analysis_workspace_manifest_sha256(self.workspace_input_files)
            != self.workspace_input_manifest_sha256
        ):
            raise ValueError(
                "analysis receipt workspace input manifest hash is invalid"
            )
        if (
            analysis_workspace_manifest_sha256(self.workspace_output_files)
            != self.workspace_output_manifest_sha256
        ):
            raise ValueError(
                "analysis receipt workspace output manifest hash is invalid"
            )
        payload = self.model_dump(mode="json", exclude={"receipt_sha256"})
        if sha256_hex(canonical_json_bytes(payload)) != self.receipt_sha256:
            raise ValueError("analysis execution receipt hash is invalid")
        return self


class AnalysisExecutionResult(AnalysisContract):
    workspace_id: str = Field(min_length=1, max_length=128)
    workspace_scope: AnalysisWorkspaceScope
    session_id: int = Field(ge=1)
    execution_id: str = Field(min_length=1, max_length=128)
    status: AnalysisStatus
    command: str = Field(min_length=1, max_length=1024 * 1024)
    command_sha256: str = Field(pattern=_SHA256_PATTERN)
    request_sha256: str = Field(pattern=_SHA256_PATTERN)
    shell: str = Field(min_length=1, max_length=1024)
    workdir: str = Field(min_length=1, max_length=512)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataBinding, ...] = ()
    data_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    stdout: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    stderr: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    values: tuple[AnalysisValue, ...] = ()
    artifacts: tuple[AnalysisArtifact, ...] = ()
    receipt: AnalysisExecutionReceipt | None = None
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    exit_code: int | None = None
    error_code: AnalysisExecutionErrorCode | None = None
    error_message: str | None = Field(default=None, min_length=1, max_length=32_768)

    @property
    def terminal(self) -> bool:
        return self.status != "running"

    @model_validator(mode="after")
    def validate_result(self) -> AnalysisExecutionResult:
        validate_identifier(self.workspace_id, label="workspace_id")
        validate_identifier(self.execution_id, label="execution_id")
        if self.workspace_scope.workspace_id != self.workspace_id:
            raise ValueError("execution workspace scope identity is invalid")
        if sha256_hex(self.command.encode("utf-8")) != self.command_sha256:
            raise ValueError("execution command hash is invalid")
        if analysis_data_manifest_sha256(self.data_files) != self.data_manifest_sha256:
            raise ValueError("execution data manifest hash is invalid")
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
                "command_sha256": self.command_sha256,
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
            published_output_sha256 = analysis_published_output_sha256(
                values=self.values,
                artifacts=self.artifacts,
            )
            if published_output_sha256 != self.receipt.published_output_sha256:
                raise ValueError(
                    "execution receipt structured output does not match its result"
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
            if self.values or self.artifacts or self.receipt is not None:
                raise ValueError("unsuccessful execution cannot publish outputs")
        return self


class AnalysisExecRequest(AnalysisContract):
    workspace_scope: AnalysisWorkspaceScope
    command: str = Field(min_length=1, max_length=1024 * 1024)
    shell: str = Field(default=DEFAULT_ANALYSIS_SHELL, min_length=1, max_length=1024)
    workdir: str = Field(default=".", min_length=1, max_length=512)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataFile, ...] = ()
    yield_time_ms: int = Field(default=10_000, ge=250, le=30_000)
    max_output_tokens: int = Field(default=10_000, ge=1, le=262_144)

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
    session_id: int = Field(ge=1)
    chars: str = Field(default="", max_length=1024 * 1024)
    yield_time_ms: int = Field(default=5_000, ge=250, le=300_000)
    max_output_tokens: int = Field(default=10_000, ge=1, le=262_144)
    terminate: bool = False

    @model_validator(mode="after")
    def validate_request(self) -> AnalysisWriteRequest:
        validate_identifier(self.session_scope_id, label="session_scope_id")
        if self.terminate and self.chars:
            raise ValueError("terminate cannot be combined with stdin characters")
        if not self.chars and not self.terminate and self.yield_time_ms < 5_000:
            raise ValueError("empty analysis polls require at least 5000 ms")
        return self


def analysis_request_hash(request: AnalysisExecRequest) -> str:
    payload = {
        "workspace_scope_sha256": request.workspace_scope.scope_sha256,
        "command_sha256": sha256_hex(request.command.encode("utf-8")),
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
    "AnalysisValue",
    "AnalysisWorkspaceScope",
    "AnalysisWriteRequest",
    "analysis_data_manifest_sha256",
    "analysis_published_output_sha256",
    "analysis_request_hash",
    "analysis_runtime_fingerprint",
    "analysis_session_scope_id",
    "sha256_hex",
]
