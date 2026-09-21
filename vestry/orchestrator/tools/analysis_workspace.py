"""Provider-neutral unified exec tools backed by Vestry's data workspace."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import PurePosixPath
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from vestry.analysis_runtime import (
    AnalysisArtifact,
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionErrorCode,
    AnalysisExecutionReceipt,
    AnalysisExecutionResult,
    AnalysisLogSnapshot,
    AnalysisProcessError,
    AnalysisRuntimePreparationError,
    AnalysisSandboxUnavailableError,
    AnalysisServiceClosedError,
    AnalysisStdinWriteError,
    AnalysisValue,
    AnalysisWorkspaceExecutor,
    AnalysisWorkspaceScope,
    AnalysisWriteRequest,
    analysis_session_scope_id,
)
from vestry.analysis_runtime.contracts import DEFAULT_ANALYSIS_SHELL
from vestry.attribution.anchors import BLOCK_ANCHOR_RENDER_CONTRACT, artifact_anchor
from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceItem,
    LiteralSemanticKey,
)
from vestry.attribution.references import model_evidence_cell
from vestry.attribution.source_locator import resolve_source_locator_context
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.canonical_json import canonical_json_bytes
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    PreparedToolArguments,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolInputRepairError,
    ToolPermissionSpec,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
    ToolRuntimePreparationContext,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_outcome import (
    ToolDependencyUnavailableError,
    ToolRuntimeFatalError,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.runtime.contracts import ArtifactPayload

_ANALYSIS_EXEC_CONTRACT_VERSION = "10"
_ANALYSIS_CONTROL_CONTRACT_VERSION = "9"
_BINDING_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,95}$")
_IDENTIFIER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"


class _AnalysisToolModel(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        populate_by_name=True,
    )


class AnalysisToolOutput(_AnalysisToolModel):
    """Canonical result exposed to snapshots, evidence, artifacts, and the model."""

    schema_version: Literal[2] = 2
    status: Literal["running", "succeeded", "failed", "cancelled"]
    error: bool = False
    workspace_id: str = Field(pattern=_IDENTIFIER_PATTERN)
    workspace_scope: AnalysisWorkspaceScope
    session_id: int = Field(ge=1)
    execution_id: str = Field(pattern=_IDENTIFIER_PATTERN)
    command: str = Field(min_length=1)
    command_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    shell: str = Field(min_length=1)
    workdir: str = Field(min_length=1)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataBinding, ...] = ()
    data_manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    values: tuple[AnalysisValue, ...] = ()
    artifacts: tuple[AnalysisArtifact, ...] = ()
    receipt: AnalysisExecutionReceipt | None = None
    public_artifacts: tuple[ArtifactPayload, ...] = Field(
        default=(),
        validation_alias="_artifacts",
        serialization_alias="_artifacts",
    )
    stdout: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    stderr: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    started_at: str = Field(min_length=1)
    finished_at: str | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    exit_code: int | None = None
    error_code: AnalysisExecutionErrorCode | None = None
    error_message: str | None = Field(default=None, min_length=1)
    summary: str = Field(min_length=1)


class _AnalysisExecMaterializedToolOutput(AnalysisToolOutput):
    evidence: list[dict[str, Any]]
    tool_name: Literal["analysis_exec"]


class _AnalysisWriteMaterializedToolOutput(AnalysisToolOutput):
    evidence: list[dict[str, Any]]
    tool_name: Literal["analysis_write"]


type AnalysisMaterializedToolOutput = (
    _AnalysisExecMaterializedToolOutput | _AnalysisWriteMaterializedToolOutput
)

_MATERIALIZED_OUTPUT_MODELS: dict[str, type[AnalysisToolOutput]] = {
    "analysis_exec": _AnalysisExecMaterializedToolOutput,
    "analysis_write": _AnalysisWriteMaterializedToolOutput,
}


def _analysis_scope_id(label: str, *parts: str) -> str:
    digest = hashlib.sha256(
        canonical_json_bytes([f"analysis-{label}-v1", *parts])
    ).hexdigest()
    return f"{label}_{digest[:40]}"


def analysis_workspace_scope(
    *, owner_id: str, session_id: str, ledger_id: str | None
) -> AnalysisWorkspaceScope:
    owner = owner_id.strip()
    session = session_id.strip()
    ledger = (ledger_id or "no-active-ledger").strip()
    if not owner or not session or not ledger:
        raise RuntimeError("analysis workspace requires an owned session scope")
    return AnalysisWorkspaceScope.create(
        workspace_id=_analysis_scope_id("aws", owner, session, ledger),
        session_scope_id=analysis_session_scope_id(
            owner_id=owner,
            session_id=session,
        ),
        ledger_scope_id=_analysis_scope_id("als", owner, session, ledger),
    )


def _workspace_scope_from_context(
    context: ToolRuntimePreparationContext,
) -> AnalysisWorkspaceScope:
    invocation = context.invocation
    owner_id = invocation.actor_id or invocation.user_id
    if owner_id is None or invocation.session_id is None:
        raise ToolRuntimeFatalError("analysis tools require an authenticated session")
    return analysis_workspace_scope(
        owner_id=owner_id,
        session_id=invocation.session_id,
        ledger_id=invocation.ledger_id,
    )


@dataclass(frozen=True, slots=True)
class _RequestedData:
    name: str
    selection: Literal["value", "record", "result"]
    evidence_ref: str
    evidence: EvidenceItem
    proof_ref: ToolResultProofRef


@dataclass(frozen=True, slots=True)
class _SelectedData:
    data: Any
    locator: str
    evidence_closure: tuple[EvidenceItem, ...]


def _proof_key(reference: ToolResultProofRef) -> tuple[str, str]:
    return reference.run_id, reference.call_id


def _requested_data(
    raw_inputs: object,
    context: ToolRuntimePreparationContext,
) -> tuple[tuple[_RequestedData, ...], tuple[ToolResultProofRef, ...]]:
    if not isinstance(raw_inputs, list):
        raise ToolInputRepairError(
            "Analysis inputs must be an array.",
            details={"validation_path": "$.inputs"},
        )
    requested: list[_RequestedData] = []
    proof_refs: dict[tuple[str, str], ToolResultProofRef] = {}
    names: set[str] = set()
    for index, raw_input in enumerate(raw_inputs):
        if not isinstance(raw_input, Mapping):
            raise ToolInputRepairError(
                "Each analysis input must be an object.",
                details={"validation_path": f"$.inputs[{index}]"},
            )
        name = str(raw_input.get("name") or "").strip()
        selection = str(raw_input.get("selection") or "").strip()
        evidence_ref = str(raw_input.get("evidence_ref") or "").strip()
        if not _BINDING_PATTERN.fullmatch(name) or name in names:
            raise ToolInputRepairError(
                "Analysis input names must be unique portable file stems.",
                details={"validation_path": f"$.inputs[{index}].name"},
            )
        if selection not in {"value", "record", "result"}:
            raise ToolInputRepairError(
                "Analysis input selection must be value, record, or result.",
                details={"validation_path": f"$.inputs[{index}].selection"},
            )
        evidence = context.evidence_resolver.evidence_for_reference(evidence_ref)
        alias = context.evidence_resolver.canonical_alias_for_reference(evidence_ref)
        if evidence is None or alias is None:
            raise ToolInputRepairError(
                f"Analysis input {name!r} has an unknown evidence_ref.",
                details={"validation_path": f"$.inputs[{index}].evidence_ref"},
            )
        names.add(name)
        proof_ref = ToolResultProofRef.from_evidence(evidence)
        proof_refs.setdefault(_proof_key(proof_ref), proof_ref)
        requested.append(
            _RequestedData(
                name=name,
                selection=selection,  # type: ignore[arg-type]
                evidence_ref=evidence_ref,
                evidence=evidence,
                proof_ref=proof_ref,
            )
        )
    return tuple(requested), tuple(proof_refs.values())


def _select_data(
    requested: _RequestedData,
    snapshot: ToolResultSnapshot,
    context: ToolRuntimePreparationContext,
) -> _SelectedData:
    evidence = requested.evidence
    anchor = resolve_source_locator_context(
        snapshot.canonical_payload, evidence.locator
    )
    if requested.selection == "value":
        return _SelectedData(
            data=anchor.value,
            locator=evidence.locator,
            evidence_closure=(evidence,),
        )
    candidates = tuple(
        item
        for item in context.evidence_resolver.snapshot.evidence
        if item.origin_run_id == evidence.origin_run_id
        and item.origin_call_id == evidence.origin_call_id
        and (item.quantity is not None or item.literal is not None)
    )
    if requested.selection == "result":
        return _SelectedData(
            data=snapshot.canonical_payload,
            locator="$",
            evidence_closure=(
                evidence,
                *(
                    item
                    for item in candidates
                    if item.evidence_id != evidence.evidence_id
                ),
            ),
        )
    if anchor.source_record is None:
        raise ToolInputRepairError(
            f"Analysis input {requested.name!r} has no source record.",
            details={"input_name": requested.name},
        )
    record_members = []
    for item in candidates:
        item_anchor = resolve_source_locator_context(
            snapshot.canonical_payload,
            item.locator,
        )
        if item_anchor.source_record is anchor.source_record:
            record_members.append(item)
    return _SelectedData(
        data=dict(anchor.source_record),
        locator=evidence.locator,
        evidence_closure=(
            evidence,
            *(
                item
                for item in record_members
                if item.evidence_id != evidence.evidence_id
            ),
        ),
    )


def _project_data_file(
    requested: _RequestedData,
    snapshot: ToolResultSnapshot,
    context: ToolRuntimePreparationContext,
) -> tuple[AnalysisDataFile, dict[str, Any]]:
    selected = _select_data(requested, snapshot, context)
    identity = hashlib.sha256(
        canonical_json_bytes(
            {
                "snapshot_id": snapshot.snapshot_id,
                "selection": requested.selection,
                "locator": selected.locator,
                "data": selected.data,
            }
        )
    ).hexdigest()
    source_id = f"source_{identity[:40]}"
    relative_path = f"{source_id}.json"
    payload = {
        "schema_version": 1,
        "selection": requested.selection,
        "data": selected.data,
        "anchor": requested.evidence.model_dump(mode="json"),
        "evidence_closure": [
            item.model_dump(mode="json") for item in selected.evidence_closure
        ],
    }
    metadata = {
        "snapshot_id": snapshot.snapshot_id,
        "arguments_hash": snapshot.arguments_hash,
        "payload_hash": snapshot.payload_hash,
        "selected_locator": selected.locator,
        "evidence_ids": [item.evidence_id for item in selected.evidence_closure],
    }
    data_file = AnalysisDataFile.from_json(
        source_id=source_id,
        relative_path=relative_path,
        data=payload,
        metadata=metadata,
    )
    return data_file, {
        "name": requested.name,
        "selection": requested.selection,
        "evidence_ref": requested.evidence_ref,
        "relative_path": relative_path,
        "source_id": source_id,
        "sha256": data_file.sha256,
    }


async def _prepare_analysis_exec(
    arguments: dict[str, Any],
    context: ToolRuntimePreparationContext,
) -> PreparedToolArguments:
    requested, proof_refs = _requested_data(arguments.get("inputs", []), context)
    snapshots = await context.resolve_source_snapshots(proof_refs)
    snapshots_by_key = {
        (snapshot.run_id, snapshot.call_id): snapshot for snapshot in snapshots
    }
    data_files: list[AnalysisDataFile] = []
    snapshot_inputs: list[dict[str, Any]] = []
    for item in requested:
        data_file, snapshot_input = _project_data_file(
            item,
            snapshots_by_key[_proof_key(item.proof_ref)],
            context,
        )
        data_files.append(data_file)
        snapshot_inputs.append(snapshot_input)
    request = AnalysisExecRequest(
        workspace_scope=_workspace_scope_from_context(context),
        command=str(arguments["cmd"]),
        shell=str(arguments.get("shell") or DEFAULT_ANALYSIS_SHELL),
        workdir=str(arguments.get("workdir") or "."),
        tty=bool(arguments.get("tty", False)),
        login=bool(arguments.get("login", False)),
        data_files=tuple(data_files),
        yield_time_ms=int(arguments.get("yield_time_ms", 10_000)),
        max_output_tokens=int(arguments.get("max_output_tokens", 10_000)),
    )
    return PreparedToolArguments(
        handler_arguments={
            "request": request,
            "chat_session_id": context.invocation.session_id,
        },
        snapshot_arguments={
            "cmd": request.command,
            "shell": request.shell,
            "workdir": request.workdir,
            "tty": request.tty,
            "login": request.login,
            "inputs": snapshot_inputs,
            "yield_time_ms": request.yield_time_ms,
            "max_output_tokens": request.max_output_tokens,
        },
        input_proof_refs=tuple(snapshot.snapshot_id for snapshot in snapshots),
    )


def _prepare_analysis_write(
    arguments: dict[str, Any],
    context: ToolRuntimePreparationContext,
) -> PreparedToolArguments:
    chars = str(arguments.get("chars") or "")
    terminate = bool(arguments.get("terminate", False))
    default_yield = 250 if chars else 5_000
    yield_time_ms = int(arguments.get("yield_time_ms", default_yield))
    if not chars and not terminate:
        yield_time_ms = max(5_000, yield_time_ms)
    request = AnalysisWriteRequest(
        session_scope_id=_workspace_scope_from_context(context).session_scope_id,
        session_id=int(arguments["session_id"]),
        chars=chars,
        yield_time_ms=yield_time_ms,
        max_output_tokens=int(arguments.get("max_output_tokens", 10_000)),
        terminate=terminate,
    )
    return PreparedToolArguments(
        handler_arguments={
            "request": request,
            "chat_session_id": context.invocation.session_id,
        },
        snapshot_arguments=request.model_dump(mode="json"),
    )


def _artifact_kind(mime_type: str, relative_path: str) -> str:
    mime = mime_type.lower()
    suffix = PurePosixPath(relative_path).suffix.lower()
    if mime.startswith("image/"):
        return "image"
    if mime in {"text/csv", "application/vnd.ms-excel"} or suffix == ".csv":
        return "table"
    if mime == "application/json" or suffix == ".json":
        return "json"
    if mime == "text/markdown" or suffix in {".md", ".markdown"}:
        return "markdown"
    if mime.startswith("text/"):
        return "text"
    if mime in {
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }:
        return "document"
    return "file"


def _summary_for_result(result: AnalysisExecutionResult) -> str:
    return {
        "failed": "Command failed; inspect its output and revise the command.",
        "running": "Analysis command is still running.",
        "succeeded": "Analysis command completed.",
        "cancelled": "Analysis command was terminated.",
    }[result.status]


def _tool_output(
    result: AnalysisExecutionResult,
    *,
    chat_session_id: str,
) -> dict[str, Any]:
    quoted_session = quote(chat_session_id, safe="")
    quoted_workspace = quote(result.workspace_id, safe="")
    quoted_execution = quote(result.execution_id, safe="")
    public_artifacts = tuple(
        ArtifactPayload.model_validate(
            {
                "schema_version": 2,
                "artifact_id": f"{result.execution_id}:{artifact.artifact_id}",
                "kind": _artifact_kind(artifact.mime_type, artifact.relative_path),
                "name": PurePosixPath(artifact.relative_path).name,
                "mime": artifact.mime_type,
                "sha256": artifact.sha256,
                "byte_length": artifact.byte_length,
                "content": {
                    "kind": "stored",
                    "href": (
                        f"/agents/sessions/{quoted_session}/analysis-artifacts/"
                        f"{quoted_workspace}/{quoted_execution}/"
                        f"{quote(artifact.artifact_id, safe='')}"
                    ),
                },
                "source_ids": [],
                "evidence_ids": [],
                "derivation_ids": [],
            }
        )
        for artifact in result.artifacts
    )
    output = AnalysisToolOutput(
        status=result.status,
        error=result.status in {"failed", "cancelled"},
        workspace_id=result.workspace_id,
        workspace_scope=result.workspace_scope,
        session_id=result.session_id,
        execution_id=result.execution_id,
        command=result.command,
        command_sha256=result.command_sha256,
        request_sha256=result.request_sha256,
        shell=result.shell,
        workdir=result.workdir,
        tty=result.tty,
        login=result.login,
        data_files=result.data_files,
        data_manifest_sha256=result.data_manifest_sha256,
        values=result.values,
        artifacts=result.artifacts,
        receipt=result.receipt,
        public_artifacts=public_artifacts,
        stdout=result.stdout,
        stderr=result.stderr,
        started_at=result.started_at.isoformat(),
        finished_at=(
            result.finished_at.isoformat() if result.finished_at is not None else None
        ),
        duration_ms=result.duration_ms,
        exit_code=result.exit_code,
        error_code=result.error_code,
        error_message=result.error_message,
        summary=_summary_for_result(result),
    )
    return output.model_dump(mode="json", by_alias=True)


def _analysis_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    producer_payload = dict(payload)
    producer_payload.pop("evidence", None)
    output = AnalysisToolOutput.model_validate(producer_payload, strict=False)
    if output.status != "succeeded" or output.receipt is None:
        return []
    receipt = output.receipt
    receipt_metadata = {
        "provenance_kind": "execution_receipt",
        "semantic_verification": "not_asserted",
        "execution_receipt": receipt.model_dump(mode="json"),
    }
    observations: list[EvidenceObservation] = []
    for index, value in enumerate(output.values):
        display_value = value.value
        if value.currency:
            display_value = f"{display_value} {value.currency}"
        elif value.unit in {"percent", "percentage", "%"}:
            display_value = f"{display_value}%"
        elif value.unit and value.unit not in {
            "count",
            "items",
            "transactions",
            "transaction",
            "scalar",
            "1",
        }:
            display_value = f"{display_value} {value.unit}"
        observations.append(
            EvidenceObservation(
                source="calc",
                source_revision=f"sha256:{receipt.receipt_sha256}",
                source_authority="current_run_derivation",
                kind=value.kind,
                label=value.label or value.key,
                display_value=display_value,
                locator=f"values.{index}.value",
                numeric_value=Decimal(value.value),
                unit="currency" if value.currency else value.unit,
                currency=value.currency,
                measure=value.measure,
                calculation_method=value.calculation_method,
                entity_id=value.entity_id,
                period_id=value.period_id,
                temporal_scope=value.temporal_scope,
                entity_scope=value.entity_scope,
                aggregation=value.aggregation,
                scenario_id=value.scenario_id,
                per_unit=value.per_unit,
                group=value.group,
                confidence=None,
                metadata={
                    **receipt_metadata,
                    "analysis_value_kind": value.kind,
                    "declared_precision": value.precision,
                    "declared_rounding": value.rounding,
                    "scope_relation": value.scope_relation,
                },
            )
        )
    for index, artifact in enumerate(output.artifacts):
        public_artifact = output.public_artifacts[index]
        observations.append(
            EvidenceObservation(
                source="calc",
                source_revision=f"sha256:{receipt.receipt_sha256}",
                source_authority="current_run_derivation",
                kind="observation",
                label=f"Artifact {public_artifact.name}",
                display_value=artifact.sha256,
                locator=f"artifacts.{index}.sha256",
                literal=CanonicalLiteral(
                    lexical_value=artifact.sha256,
                    datatype="identifier",
                    semantic_key=LiteralSemanticKey(
                        field_id="artifact_sha256",
                        entity_id=public_artifact.artifact_id,
                    ),
                ),
                calculation_method="analysis-execution-v1",
                confidence=None,
                metadata={
                    **receipt_metadata,
                    "artifact_id": public_artifact.artifact_id,
                    "artifact_name": public_artifact.name,
                },
            )
        )
    return observations


def _validate_tool_output(value: Any) -> dict[str, Any]:
    return AnalysisToolOutput.model_validate(value, strict=False).model_dump(
        mode="json", by_alias=True
    )


def _validate_materialized_output(value: Any, *, tool_name: str) -> dict[str, Any]:
    return (
        _MATERIALIZED_OUTPUT_MODELS[tool_name]
        .model_validate(value, strict=False)
        .model_dump(mode="json", by_alias=True)
    )


def _evidence_by_locator(output: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    found: dict[str, Mapping[str, Any]] = {}
    if isinstance(raw_evidence := output.get("evidence"), list):
        for entry in raw_evidence:
            if not isinstance(entry, Mapping) or not isinstance(
                item := entry.get("item"), Mapping
            ):
                continue
            if locator := str(item.get("locator") or ""):
                found[locator] = entry
    return found


def _model_projection(value: Any) -> Any:
    if not isinstance(value, Mapping):
        return value
    evidence = _evidence_by_locator(value)
    projected_values = []
    if isinstance(raw_values := value.get("values"), list):
        for index, item in enumerate(raw_values):
            if not isinstance(item, Mapping):
                continue
            projected = {
                key: item[key]
                for key in (
                    "key",
                    "label",
                    "value",
                    "unit",
                    "currency",
                    "measure",
                    "calculation_method",
                    "temporal_scope",
                    "entity_scope",
                    "aggregation",
                    "scenario_id",
                    "scope_relation",
                )
                if item.get(key) is not None
            }
            materialized = evidence.get(f"values.{index}.value")
            reference = (
                str(materialized.get("model_ref") or "").strip()
                if materialized is not None
                else ""
            )
            if reference:
                projected["evidence_ref"] = reference
                projected["value_marker"] = model_evidence_cell(reference, materialized["item"])["value_marker"]
            projected_values.append(projected)
    projected_artifacts = []
    if isinstance(raw_artifacts := value.get("_artifacts"), list):
        for item in raw_artifacts:
            if not isinstance(item, Mapping):
                continue
            projected = {
                key: item[key]
                for key in ("artifact_id", "kind", "name", "mime", "content")
                if key in item
            }
            if artifact_id := str(item.get("artifact_id") or "").strip():
                projected["answer_token"] = artifact_anchor(artifact_id)
                projected["render_contract"] = BLOCK_ANCHOR_RENDER_CONTRACT
            projected_artifacts.append(projected)
    return {
        "status": value.get("status"),
        "session_id": value.get("session_id"),
        "execution_id": value.get("execution_id"),
        "data_files": [
            {key: item[key] for key in ("relative_path", "media_type", "byte_length")}
            for item in value.get("data_files", [])
        ],
        "values": projected_values,
        "artifacts": projected_artifacts,
        "duration_ms": value.get("duration_ms"),
        "exit_code": value.get("exit_code"),
        "error_code": value.get("error_code"),
        "error_message": value.get("error_message"),
        "summary": value.get("summary"),
        "diagnostics": {
            "stdout": value.get("stdout"),
            "stderr": value.get("stderr"),
            "usage": (
                "Exploratory process output only. Publish every number intended "
                "for the final answer through VESTRY_RESULTS_PATH and cite its "
                "value_marker."
            ),
        },
    }


def _analysis_result_is_empty(value: Any) -> bool:
    if not isinstance(value, Mapping) or value.get("status") != "succeeded":
        return True
    return not value.get("values") and not value.get("_artifacts")


def _result_spec(tool_name: str) -> ToolResultSpec:
    materialized_model = _MATERIALIZED_OUTPUT_MODELS[tool_name]
    return ToolResultSpec(
        output_schema=AnalysisToolOutput.model_json_schema(by_alias=True),
        validate_output=_validate_tool_output,
        materialized_output_schema=materialized_model.model_json_schema(by_alias=True),
        validate_materialized_output=lambda value: _validate_materialized_output(
            value,
            tool_name=tool_name,
        ),
        never_persist=True,
        model_view="analysis",
        model_projector=_model_projection,
        snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
    )


def _exec_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "cmd": {
                "type": "string",
                "minLength": 1,
                "maxLength": 1_048_576,
                "description": "Shell command to execute.",
            },
            "workdir": {
                "type": "string",
                "default": ".",
                "description": "Directory relative to the persistent workspace.",
            },
            "shell": {
                "type": "string",
                "default": DEFAULT_ANALYSIS_SHELL,
                "description": "Shell path or name; omit to use the configured default.",
            },
            "login": {"type": "boolean", "default": False},
            "tty": {"type": "boolean", "default": False},
            "inputs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "name": {"type": "string", "pattern": _BINDING_PATTERN.pattern},
                        "selection": {
                            "type": "string",
                            "enum": ["value", "record", "result"],
                        },
                        "evidence_ref": {
                            "type": "string",
                            "pattern": r"^v[1-9][0-9]*$",
                        },
                    },
                    "required": ["name", "selection", "evidence_ref"],
                },
                "default": [],
            },
            "yield_time_ms": {
                "type": "integer",
                "minimum": 250,
                "maximum": 30_000,
                "default": 10_000,
            },
            "max_output_tokens": {
                "type": "integer",
                "minimum": 1,
                "maximum": 262_144,
                "default": 10_000,
            },
        },
        "required": ["cmd"],
    }


def _write_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "session_id": {"type": "integer", "minimum": 1},
            "chars": {
                "type": "string",
                "default": "",
                "description": "Characters to write; empty input polls for output.",
            },
            "yield_time_ms": {
                "type": "integer",
                "minimum": 250,
                "maximum": 300_000,
            },
            "max_output_tokens": {
                "type": "integer",
                "minimum": 1,
                "maximum": 262_144,
                "default": 10_000,
            },
            "terminate": {
                "type": "boolean",
                "default": False,
                "description": "Terminate this process instead of writing stdin.",
            },
        },
        "required": ["session_id"],
    }


def _exec_claims(_arguments: dict[str, Any]) -> tuple[ResourceClaim, ...]:
    return (
        ResourceClaim(
            resource_type="analysis_workspace",
            resource_id="session",
            access="write",
        ),
    )


def _write_claims(arguments: dict[str, Any]) -> tuple[ResourceClaim, ...]:
    return (
        ResourceClaim(
            resource_type="analysis_execution",
            resource_id=str(arguments.get("session_id") or "*"),
            access="write",
        ),
    )


def make_analysis_tool_defs(
    service: AnalysisWorkspaceExecutor,
) -> tuple[ToolDef, ToolDef]:
    async def service_result(
        operation: Awaitable[AnalysisExecutionResult],
    ) -> AnalysisExecutionResult:
        try:
            return await operation
        except AnalysisRuntimePreparationError as exc:
            raise ToolInputRepairError(str(exc)) from exc
        except AnalysisServiceClosedError as exc:
            raise ToolDependencyUnavailableError(
                str(exc), error_code="tool_dependency_unavailable"
            ) from exc
        except AnalysisSandboxUnavailableError as exc:
            raise ToolDependencyUnavailableError(
                "Analysis sandbox is unavailable",
                error_code="tool_dependency_unavailable",
            ) from exc
        except AnalysisStdinWriteError as exc:
            # Delivery began: preserve possible workspace effects in the common
            # handler-failure path instead of claiming input was never applied.
            raise ValueError(str(exc)) from exc
        except AnalysisProcessError as exc:
            raise ToolInputRepairError(str(exc)) from exc

    async def execute(arguments: dict[str, Any]) -> dict[str, Any]:
        request = arguments["request"]
        if not isinstance(request, AnalysisExecRequest):
            raise TypeError("analysis_exec requires its prepared request")
        result = await service_result(service.analysis_exec(request))
        output = _tool_output(
            result,
            chat_session_id=str(arguments["chat_session_id"]),
        )
        return output

    async def write(arguments: dict[str, Any]) -> dict[str, Any]:
        request = arguments["request"]
        if not isinstance(request, AnalysisWriteRequest):
            raise TypeError("analysis_write requires its prepared request")
        result = await service_result(service.analysis_write(request))
        output = _tool_output(
            result,
            chat_session_id=str(arguments["chat_session_id"]),
        )
        return output

    permission_spec = ToolPermissionSpec(
        check_permissions=lambda _context: PermissionDecision.allow(),
    )
    evidence_spec = ToolEvidenceSpec(
        extractors=(_analysis_evidence,),
        source_override="calc",
        default_summary="Analysis command completed.",
        requires_evidence=True,
        is_empty_result=_analysis_result_is_empty,
    )
    execute_def = ToolDef(
        name="analysis_exec",
        input_schema=_exec_schema(),
        handler=execute,
        description_builder=(
            "Run installed languages or CLIs in the Chat session's persistent "
            "analysis workspace. Canonical Vestry data and Chat attachments are "
            "immutable files under $VESTRY_DATA_DIR, available to later commands. "
            "Stdout and stderr are "
            "incremental diagnostic channels only. Every numeric result intended "
            "for the final answer, plus any generated artifact, must be declared in "
            '$VESTRY_RESULTS_PATH as JSON: {"values":[{"key":"...",'
            '"value":"123.45","currency":"HKD","kind":"derived",'
            '"measure":"...","calculation_method":"...","precision":2,'
            '"rounding":"ROUND_HALF_EVEN","temporal_scope":"...",'
            '"entity_scope":"...","aggregation":"...",'
            '"scenario_id":"...","scope_relation":"same_scope"}],'
            '"artifacts":[{"artifact_id":"...","relative_path":"...",'
            '"mime_type":"..."}]}. Currency accepts canonical ISO 4217 codes '
            "only. Use unit instead of currency for non-money values; never set both. "
            "A percentage uses unit=percent, a ratio uses unit=scalar, and a record "
            "count uses unit=count; these measures cannot carry currency. "
            "Every value requires measure, calculation_method, and exactly one of "
            "currency or unit (use unit=scalar for dimensionless values)."
        ),
        prompt_builder=(
            "Inspect $VESTRY_DATA_DIR/_manifest.json to discover canonical Vestry data "
            "and Chat attachments before reading files. "
            "Write working files in $VESTRY_WORKSPACE_DIR and generated artifacts "
            "in $VESTRY_OUTPUTS_DIR. The runtime binds successful outputs to its "
            "inherited data manifest and the workspace input/output manifests in its "
            "execution receipt; never emit evidence IDs, lineage, or confidence values. "
            "Use the returned value_marker in the answer for every published number. "
            "Never cite or copy a number from diagnostics into the final answer. "
            "Financial scope: keep gross cash movements, earned income and verified "
            "consumption separate. Exclude only confirmed own-account transfers; "
            "a transfer/QR channel does not prove ownership or purpose. Keep unknown "
            "purposes explicit. Net refunds only against the same original-payment "
            "population; preserve unmatched/prior-period receipts and never subtract "
            "both refund status amounts and refund rows. Reconcile posted, pending, "
            "failed and duplicate rows before totals. Keep currencies separate "
            "without dated FX. Use declared export coverage, not the first observed "
            "payment, to identify full months; activity gaps do not establish why. "
            "Publish the arithmetic bridge for each difference, share or average "
            "you intend to explain, including its exact populations/periods and "
            "denominator; do not substitute a nearby metric when writing prose. "
            "Inspect item descriptions as well as merchants for categories. "
            "A receipt proves execution and inputs, not economic interpretation. "
            "Analysis alone does not authorize any ledger mutation."
        ),
        semantics=ToolSemanticsSpec(interrupt_behavior="cancel"),
        runtime=ToolRuntimeSpec(
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            prepare_arguments=_prepare_analysis_exec,
        ),
        permissions=permission_spec,
        results=_result_spec("analysis_exec"),
        display=ToolDisplaySpec(
            user_facing_name="Analysis command",
            group="analysis",
            capability_kind="command",
            search_hint="Run code, calculations, simulations, tables, and files.",
            result_kind="artifact_ref",
        ),
        evidence=evidence_spec,
        catalog=ToolCatalogSpec(
            contract_version=_ANALYSIS_EXEC_CONTRACT_VERSION,
            exposure="direct",
            permission_class="read",
            resource_claims=_exec_claims,
        ),
    )
    write_def = ToolDef(
        name="analysis_write",
        input_schema=_write_schema(),
        handler=write,
        description_builder=(
            "Write characters to, poll, or terminate a running analysis process. "
            "Each call returns only output not returned by an earlier call."
        ),
        semantics=ToolSemanticsSpec(interrupt_behavior="cancel"),
        runtime=ToolRuntimeSpec(
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            prepare_arguments=_prepare_analysis_write,
        ),
        permissions=permission_spec,
        results=_result_spec("analysis_write"),
        display=ToolDisplaySpec(
            user_facing_name="Analysis command",
            group="analysis",
            capability_kind="command",
            search_hint="Interact with, poll, or terminate an analysis command.",
            result_kind="artifact_ref",
        ),
        evidence=evidence_spec,
        catalog=ToolCatalogSpec(
            contract_version=_ANALYSIS_CONTROL_CONTRACT_VERSION,
            exposure="direct",
            permission_class="read",
            resource_claims=_write_claims,
        ),
    )
    return execute_def, write_def


__all__ = [
    "AnalysisMaterializedToolOutput",
    "AnalysisToolOutput",
    "analysis_workspace_scope",
    "make_analysis_tool_defs",
]
