"""Provider-neutral unified exec tools backed by Vestry's data workspace."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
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
    AnalysisRuntimePreparationError,
    AnalysisSandboxUnavailableError,
    AnalysisServiceClosedError,
    AnalysisValue,
    AnalysisWorkspaceExecutor,
    AnalysisWorkspaceScope,
    AnalysisWriteRequest,
    ProcessError,
    StdinWriteError,
    analysis_session_scope_id,
)
from vestry.analysis_runtime.contracts import (
    ANALYSIS_VARIABLE_PATTERN,
    DEFAULT_ANALYSIS_OUTPUT_TOKENS,
    DEFAULT_ANALYSIS_SHELL,
    AnalysisStructuredOutput,
    analysis_output_bindings,
    normalize_analysis_derivation_inputs,
)
from vestry.attribution.anchors import BLOCK_ANCHOR_RENDER_CONTRACT, artifact_anchor
from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceHandle,
    EvidenceItem,
    LiteralSemanticKey,
)
from vestry.attribution.financial_evidence import (
    format_currency,
    format_decimal,
    format_percent,
)
from vestry.attribution.references import model_evidence_cell
from vestry.attribution.source_locator import resolve_source_locator_context
from vestry.attribution.source_snapshot import ToolResultProofRef, ToolResultSnapshot
from vestry.attribution.tool_evidence import (
    DerivationInputObservation,
    EvidenceObservation,
    VerifiableDerivationObservation,
)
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

_ANALYSIS_EXEC_CONTRACT_VERSION = "70"
_ANALYSIS_CONTROL_CONTRACT_VERSION = "48"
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

    ledger_results: tuple[dict[str, Any], ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    unlimited: bool = Field(default=False, exclude_if=lambda value: not value)
    max_output_tokens: int = DEFAULT_ANALYSIS_OUTPUT_TOKENS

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
    value_errors: tuple[str, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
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
    *,
    input_locations: Mapping[str, str] | None = None,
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
        if isinstance(raw_input, str):
            raw_input = {
                "name": raw_input,
                "selection": "value",
                "evidence_ref": raw_input,
            }
        if not isinstance(raw_input, Mapping):
            raise ToolInputRepairError(
                "Each analysis input must be an evidence reference or a file binding.",
                details={"validation_path": f"$.inputs[{index}]"},
            )
        name = str(raw_input.get("name") or "").strip()
        selection = str(raw_input.get("selection") or "").strip()
        evidence_ref = str(raw_input.get("evidence_ref") or "").strip()
        if (
            not re.fullmatch(ANALYSIS_VARIABLE_PATTERN, name)
            or len(name) > 96
            or name in names
        ):
            raise ToolInputRepairError(
                "Analysis input names must be unique expression identifiers.",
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
                details={
                    "validation_path": (input_locations or {}).get(
                        name, f"$.inputs[{index}].evidence_ref"
                    )
                },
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
        snapshot.canonical_payload,
        evidence.locator,
        record_key=evidence.metadata.get("source_record_key"),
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
            record_key=item.metadata.get("source_record_key"),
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
    evidence_ids = [item.evidence_id for item in selected.evidence_closure]
    payload = {
        "schema_version": 3,
        "selection": requested.selection,
        "data": selected.data,
        # Programs need the selected value and its meaning. Full evidence and
        # execution receipts remain in the host graph, linked by binding metadata.
        "anchor": requested.evidence.model_dump(
            mode="json",
            include={
                "label",
                "kind",
                "source",
                "source_authority",
                "source_revision",
                "captured_at",
                "locator",
                "quantity",
                "literal",
                "metadata",
            },
            exclude={"metadata": {"execution_receipt"}},
            exclude_none=True,
        ),
    }
    if requested.selection != "value":
        # Record/result programs need the identity and units of every field,
        # not only the anchor used to select the file. Receipts stay host-side.
        payload["fields"] = {
            item.locator: {
                **(
                    {"quantity": item.quantity.model_dump(mode="json")}
                    if item.quantity
                    else {}
                ),
                **(
                    {"literal": item.literal.model_dump(mode="json")}
                    if item.literal
                    else {}
                ),
            }
            for item in selected.evidence_closure
        }
    identity = hashlib.sha256(
        canonical_json_bytes(
            {
                "snapshot_id": snapshot.snapshot_id,
                "selection": requested.selection,
                "locator": selected.locator,
                "evidence_ids": evidence_ids,
                "payload": payload,
            }
        )
    ).hexdigest()
    source_id = f"source_{identity[:40]}"
    relative_path = f"{source_id}.json"
    metadata = {
        "snapshot_id": snapshot.snapshot_id,
        "arguments_hash": snapshot.arguments_hash,
        "payload_hash": snapshot.payload_hash,
        "selection": requested.selection,
        "selected_locator": selected.locator,
        "evidence_ids": evidence_ids,
        "quantity_evidence": [
            {
                **item.model_dump(
                    mode="json",
                    include={
                        "evidence_id",
                        "label",
                        "locator",
                        "quantity",
                        "source_authority",
                    },
                ),
                **{
                    key: item.metadata[key]
                    for key in (
                        "scope_payload",
                        "scope_fingerprint",
                        "analysis_value_kind",
                        "source_text_locator",
                        "is_partial",
                        "period_state",
                    )
                    if key in item.metadata
                },
            }
            for item in selected.evidence_closure
            if item.quantity is not None
        ],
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
    command = str(arguments.get("cmd") or "")
    inputs = list(arguments.get("inputs", []))
    input_locations: dict[str, str] = {}
    published_names: set[str] = set()
    known_snapshots: dict[tuple[str, str], ToolResultSnapshot] = {}
    if "values" in arguments or "artifacts" in arguments:
        # A recipe is the same results file that a script writes. Serialize it
        # once here; the existing executor, materializer and receipt own it.
        publish = (
            "printf %s "
            + shlex.quote(
                canonical_json_bytes(
                    {
                        key: arguments[key]
                        for key in ("values", "artifacts")
                        if key in arguments
                    }
                ).decode("utf-8")
            )
            + ' > "$VESTRY_RESULTS_PATH"'
        )
        command = f"(\n{command}\n) && {publish}" if command else publish
        values = arguments.get("values", [])
        names = {value["key"] for value in values}
        names.update(item if isinstance(item, str) else item["name"] for item in inputs)
        record_names = {
            item["name"]
            for item in inputs
            if isinstance(item, dict) and item.get("selection") != "value"
        }
        for index, value in enumerate(values):
            references, inferred = normalize_analysis_derivation_inputs(
                value.get("expression", ""),
                value.get("inputs"),
                record_input_names=record_names,
            )
            for input_index, reference in enumerate(references):
                name = reference if isinstance(reference, str) else reference["name"]
                if name not in names:
                    input_locations[name] = (
                        f"$.values[{index}].expression"
                        if inferred
                        else f"$.values[{index}].inputs[{input_index}]"
                    )
                    if re.fullmatch(r"v[1-9][0-9]*", name):
                        inputs.append(name)
                        names.add(name)
                    else:
                        published_names.add(name)
        if published_names:
            # Prior result keys already belong to canonical source records.
            # Resolve those records, not labels, equal numbers or a second
            # mutable variable store. Local batch/file names take precedence.
            published = tuple(
                item
                for item in context.evidence_resolver.snapshot.evidence
                if item.tool_name in {"analysis_exec", "analysis_write"}
                and item.origin_run_id == context.attribution_run.run_id
                and item.quantity is not None
            )
            prior_refs = {
                (
                    item.origin_run_id,
                    item.origin_call_id,
                ): ToolResultProofRef.from_evidence(item)
                for item in published
            }
            known_snapshots = {
                (item.run_id, item.call_id): item
                for item in await context.resolve_source_snapshots(
                    tuple(prior_refs.values())
                )
            }
            by_name: dict[str, list[str]] = {}
            for item in published:
                source = known_snapshots[(item.origin_run_id, item.origin_call_id)]
                record = resolve_source_locator_context(
                    source.canonical_payload, item.locator
                ).field_parent
                key = record.get("key") if record is not None else None
                ref = context.evidence_resolver.reference_for_evidence_id(
                    item.evidence_id
                )
                if key in published_names and ref is not None:
                    by_name.setdefault(key, []).append(ref)
            for name, refs in by_name.items():
                # Reused keys can describe different scenarios. The ordinary
                # materializer rejects unresolved names; vN disambiguates them.
                if len(refs) == 1:
                    inputs.append(
                        {"name": name, "selection": "value", "evidence_ref": refs[0]}
                    )
    requested, proof_refs = _requested_data(
        inputs, context, input_locations=input_locations
    )
    known_snapshots.update(
        {
            (item.run_id, item.call_id): item
            for item in await context.resolve_source_snapshots(
                tuple(
                    ref for ref in proof_refs if _proof_key(ref) not in known_snapshots
                )
            )
        }
    )
    snapshots = tuple(known_snapshots[_proof_key(ref)] for ref in proof_refs)
    snapshots_by_key = {
        (snapshot.run_id, snapshot.call_id): snapshot for snapshot in snapshots
    }
    data_files: dict[str, AnalysisDataFile] = {}
    snapshot_inputs: list[dict[str, Any]] = []
    for item in requested:
        data_file, snapshot_input = _project_data_file(
            item,
            snapshots_by_key[_proof_key(item.proof_ref)],
            context,
        )
        data_files[data_file.source_id] = data_file
        snapshot_inputs.append(snapshot_input)
    request = AnalysisExecRequest(
        unlimited=context.invocation.unlimited,
        workspace_scope=_workspace_scope_from_context(context),
        command=str(command),
        shell=str(arguments.get("shell") or DEFAULT_ANALYSIS_SHELL),
        workdir=str(arguments.get("workdir") or "."),
        tty=bool(arguments.get("tty", False)),
        login=bool(arguments.get("login", False)),
        data_files=tuple(data_files.values()),
        input_paths={item["name"]: item["relative_path"] for item in snapshot_inputs},
        yield_time_ms=int(arguments.get("yield_time_ms", 10_000)),
        max_output_tokens=int(
            arguments.get("max_output_tokens", DEFAULT_ANALYSIS_OUTPUT_TOKENS)
        ),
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
        max_output_tokens=int(
            arguments.get("max_output_tokens", DEFAULT_ANALYSIS_OUTPUT_TOKENS)
        ),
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
    if result.error_code == "analysis_result_invalid":
        return "Command completed; result validation failed."
    if result.value_errors:
        return "Command completed; results published with calculation diagnostics."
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
    max_output_tokens: int,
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
    output = result.model_dump(mode="json")
    output.update(
        {
            "schema_version": 2,
            "max_output_tokens": max_output_tokens,
            "error": result.status in {"failed", "cancelled"}
            and not result.ledger_results,
            "_artifacts": [
                artifact.model_dump(mode="json", by_alias=True)
                for artifact in public_artifacts
            ],
            "summary": _summary_for_result(result),
        }
    )
    return output


def _analysis_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    producer_payload = dict(payload)
    producer_payload.pop("evidence", None)
    output = AnalysisToolOutput.model_validate(producer_payload, strict=False)
    from vestry.orchestrator.tools.ledger_execution_evidence import (
        extract_ledger_execution_evidence,
    )

    ledger_observations = extract_ledger_execution_evidence(payload)
    if output.status != "succeeded" or output.receipt is None:
        return ledger_observations
    receipt = output.receipt
    receipt_metadata = {
        "provenance_kind": "execution_receipt",
        "semantic_verification": "not_asserted",
        "execution_receipt": receipt.model_dump(mode="json"),
    }
    observations: list[EvidenceObservation] = []
    local_outputs, inputs_by_key = analysis_output_bindings(
        output.values,
        data_files=receipt.data_files,
        input_paths=receipt.input_paths,
    )
    for index, value in enumerate(output.values):
        derivation = None
        if value.derivation is not None:
            inputs = inputs_by_key[value.key]
            derivation = VerifiableDerivationObservation(
                expression=value.derivation.expression,
                inputs=tuple(
                    DerivationInputObservation(
                        alias=EvidenceHandle.create(
                            evidence_id=str(item["evidence_id"]),
                            display_value="source",
                        ).alias
                    )
                    if "evidence_id" in item
                    else DerivationInputObservation(locator=str(item["locator"]))
                    for item in inputs
                ),
                precision=value.derivation.precision,
                rounding_mode=value.derivation.rounding_mode,
            )
        display_value = format_decimal(Decimal(value.value))
        if value.currency:
            display_value = format_currency(
                value.value,
                value.currency,
                per_unit=value.per_unit,
                measure=value.measure,
            )
        elif value.unit == "percentage_point":
            display_value = f"{format_decimal(Decimal(value.value))} pp"
        elif value.unit in {"percent", "percentage", "%"}:
            display_value = format_percent(Decimal(value.value))
        elif value.unit and value.unit not in {
            "count",
            "items",
            "transactions",
            "transaction",
            "scalar",
            "ratio",
            "1",
        }:
            display_value = f"{display_value} {value.unit}"
        if not value.currency and value.per_unit:
            display_value = f"{display_value}/{value.per_unit}"
        observations.append(
            EvidenceObservation(
                source="calc",
                source_revision=f"sha256:{receipt.receipt_sha256}",
                source_authority=(
                    "parametric_unattributed"
                    if value.kind == "simulation" and value.derivation is None
                    else "current_run_derivation"
                ),
                semantic_role=(
                    "formula_constant"
                    if value.kind == "simulation" and value.derivation is None
                    else "observation"
                ),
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
                derivation=derivation,
                metadata={
                    **receipt_metadata,
                    **{
                        key: local_outputs[value.key][key]
                        for key in ("scope_payload", "scope_fingerprint")
                        if key in local_outputs[value.key]
                    },
                    "analysis_value_kind": value.kind,
                    **(
                        {
                            "source_text_locator": local_outputs[value.key][
                                "source_text_locator"
                            ]
                        }
                        if local_outputs.get(value.key, {}).get("source_text_locator")
                        else {}
                    ),
                    **(
                        {"is_partial": True}
                        if local_outputs.get(value.key, {}).get("is_partial") is True
                        else {}
                    ),
                    "declared_precision": value.precision,
                    "declared_rounding": value.rounding,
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
    return [*observations, *ledger_observations]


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
                    "kind",
                    "label",
                    "value",
                    "unit",
                    "currency",
                    "per_unit",
                    "temporal_scope",
                    "entity_scope",
                    "aggregation",
                    "scenario_id",
                )
                if item.get(key) is not None
            }
            projected["label"] = item.get("label") or item["key"]
            materialized = evidence.get(f"values.{index}.value")
            reference = (
                str(materialized.get("model_ref") or "").strip()
                if materialized is not None
                else ""
            )
            if reference:
                # Keep only recipe identity. Canonical materialization owns the
                # quantity, including the absence of optional scope fields.
                projected = {
                    "key": item["key"],
                    "label": projected["label"],
                }
                projected["evidence_ref"] = reference
                cell = model_evidence_cell(reference, materialized["item"])
                # The materialized quantity owns units and source scope. Recipe
                # fields can omit inferred units or still say "derived" when
                # their dependencies include a simulation. Expose the same
                # canonical authoring cell as the evidence catalog.
                projected.update(cell)
                if kind := cell.get("analysis_value_kind"):
                    projected["kind"] = kind
                if "is_partial" in cell:
                    projected["is_partial"] = materialized["item"]["metadata"][
                        "is_partial"
                    ]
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
    from vestry.orchestrator.tools.ledger_execution_evidence import (
        project_ledger_execution_results,
    )

    projected = {
        "status": value.get("status"),
        **(
            {"session_id": value.get("session_id")}
            if value.get("status") == "running"
            else {}
        ),
        "values": projected_values,
        **(
            {"value_errors": value["value_errors"]} if value.get("value_errors") else {}
        ),
        "artifacts": projected_artifacts,
        "exit_code": value.get("exit_code"),
        "error_code": value.get("error_code"),
        "error_message": value.get("error_message"),
        "summary": value.get("summary"),
    }
    budget = int(value.get("max_output_tokens", DEFAULT_ANALYSIS_OUTPUT_TOKENS)) * 4
    if value.get("ledger_results"):
        projected["ledger_results"] = project_ledger_execution_results(
            value,
            max_bytes=max(
                0,
                budget
                - len(json.dumps(projected, ensure_ascii=False).encode("utf-8"))
                - 400,
            ),
        )
        projected["ledger_results_truncated"] = len(projected["ledger_results"]) < len(
            value["ledger_results"]
        )
    remaining = max(
        0, budget - len(json.dumps(projected, ensure_ascii=False).encode("utf-8")) - 400
    )
    diagnostics = {}
    for stream in ("stdout", "stderr"):
        snapshot = dict(value.get(stream) or {})
        raw = str(snapshot.get("text") or "").encode("utf-8")
        text = raw[:remaining].decode("utf-8", errors="ignore")
        retained = len(text.encode("utf-8"))
        diagnostics[stream] = {
            **snapshot,
            "text": text,
            "omitted_bytes": snapshot.get("omitted_bytes", 0) + len(raw) - retained,
        }
        remaining -= retained
    projected["diagnostics"] = diagnostics
    return projected


def _analysis_result_is_empty(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return True
    if value.get("ledger_results"):
        return False
    if value.get("status") != "succeeded":
        return True
    return (
        not value.get("values")
        and not value.get("_artifacts")
        and not value.get("ledger_results")
    )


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
    recipe = AnalysisStructuredOutput.model_json_schema()
    definitions = recipe.pop("$defs")
    # Recipes omit the values and bindings that the materializer computes.
    value_schema = definitions["AnalysisValue"]
    value_schema["required"] = ["key", "expression"]
    value_schema["properties"]["key"]["pattern"] = ANALYSIS_VARIABLE_PATTERN
    value_schema["properties"]["kind"] = {
        "type": "string",
        "enum": ["simulation"],
        "description": (
            "Set only for a hypothetical scenario. Omit for source calculations; "
            "the host derives their kind. A literal expression is an assumption."
        ),
    }
    definitions["AnalysisDerivationInput"]["properties"]["name"].update(
        pattern=ANALYSIS_VARIABLE_PATTERN, maxLength=128
    )
    for field in (
        "value",
        "currency",
        "per_unit",
        "precision",
        "rounding",
        "scope_relation",
        "calculation_method",
        "measure",
    ):
        value_schema["properties"].pop(field, None)
    value_schema["properties"]["unit"]["description"] = (
        "Output unit: HKD for an amount, HKD/month for a monthly rate, "
        "percent (15 means 15%), month, day, count or scalar. "
        "Omit to inherit units from the expression. A unit does not convert "
        "source currency or cadence; include the conversion in the expression."
    )
    derivation = definitions.pop("AnalysisDerivation")
    derivation["properties"].pop("precision", None)
    derivation["properties"].pop("rounding_mode", None)
    derivation["properties"]["inputs"].pop("minItems", None)
    derivation["properties"]["inputs"]["items"] = {
        "anyOf": [{"type": "string"}, {"$ref": "#/$defs/AnalysisDerivationInput"}]
    }
    value_schema["properties"].pop("derivation")
    value_schema["properties"].update(derivation["properties"])
    return {
        "type": "object",
        "additionalProperties": False,
        "$defs": definitions,
        "properties": {
            **recipe["properties"],
            "values": {
                **recipe["properties"]["values"],
                "description": (
                    "Publish source-bound calculations directly, without shell code. "
                    "If cmd is also supplied, publish this recipe after it succeeds."
                ),
            },
            "cmd": {
                "type": "string",
                "minLength": 1,
                "maxLength": 1_048_576,
                "description": (
                    "For file analysis or other programs pass a shell command "
                    "in the persistent workspace. For source calculations use values. "
                    "Use relative paths "
                    "or $TMPDIR for scratch files; /tmp is not writable on macOS. "
                    "Programs write the recipe object {values: [...], artifacts: [...]} "
                    "directly to $VESTRY_RESULTS_PATH, without an outer results key. "
                    "Stdout is diagnostic, "
                    "not a published calculation result."
                ),
            },
            "workdir": {
                "type": "string",
                "default": ".",
                "description": (
                    "Relative to $VESTRY_WORKSPACE_DIR, which is already the default "
                    "current directory. Use '.' or a created subdirectory, not 'work/'."
                ),
            },
            "shell": {
                "type": "string",
                "description": "Shell path or name; omit to use the configured default.",
            },
            "login": {"type": "boolean", "default": False},
            "tty": {
                "type": "boolean",
                "default": False,
                "description": "Allocate a PTY for interactive stdin; otherwise stdin is closed.",
            },
            "inputs": {
                "type": "array",
                "description": (
                    "For values, source vN identifiers in expressions bind automatically. "
                    "Batch value keys are local expression variables, not external "
                    "inputs; never declare those keys in this outer inputs array. "
                    "For shell programs list numeric evidence refs, e.g. "
                    "['v1','v2']; those exact names are the expression variables. "
                    "No second name/locator declaration is needed for scalars. "
                    "For general file analysis, an object binds a named value, "
                    "record or full result to a file. "
                    "Every file-binding object requires name, selection and evidence_ref. "
                    "$VESTRY_INPUTS_JSON maps each name to its immutable JSON file path. "
                    "A results.json expression resolves these names directly; no "
                    "file-reading or duplicate calculation code is needed. For "
                    "general file analysis, read the file's 'data' member, containing "
                    "raw JSON scalars/records, not the displayed evidence cells: value "
                    "selects the canonical scalar, "
                    "record selects its row, result selects the full tool result. "
                    "Use result for transaction lists. Do not match display labels."
                ),
                "items": {
                    "anyOf": [
                        {"type": "string", "pattern": r"^v[1-9][0-9]*$"},
                        {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "pattern": ANALYSIS_VARIABLE_PATTERN,
                                    "maxLength": 96,
                                },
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
                    ],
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
                "default": DEFAULT_ANALYSIS_OUTPUT_TOKENS,
            },
        },
        "anyOf": [
            {"required": ["cmd"]},
            {"required": ["values"]},
            {"required": ["artifacts"]},
        ],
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
                "description": (
                    "Characters to write to a tty=true process; empty input polls. "
                    "Use Ctrl-C (\\u0003) to interrupt even a non-interactive process."
                ),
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
                "default": DEFAULT_ANALYSIS_OUTPUT_TOKENS,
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
        except StdinWriteError as exc:
            # Delivery began: preserve possible workspace effects in the common
            # handler-failure path instead of claiming input was never applied.
            raise ValueError(str(exc)) from exc
        except ProcessError as exc:
            raise ToolInputRepairError(str(exc)) from exc

    async def execute(arguments: dict[str, Any]) -> dict[str, Any]:
        request = arguments["request"]
        if not isinstance(request, AnalysisExecRequest):
            raise TypeError("analysis_exec requires its prepared request")
        result = await service_result(service.analysis_exec(request))
        output = _tool_output(
            result,
            chat_session_id=str(arguments["chat_session_id"]),
            max_output_tokens=request.max_output_tokens,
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
            max_output_tokens=request.max_output_tokens,
        )
        return output

    permission_spec = ToolPermissionSpec(
        check_permissions=lambda _context: PermissionDecision.allow(),
    )
    evidence_spec = ToolEvidenceSpec(
        extractors=(_analysis_evidence,),
        source_override=None,
        default_summary="Analysis command completed.",
        requires_evidence=True,
        is_empty_result=_analysis_result_is_empty,
    )
    execute_def = ToolDef(
        name="analysis_exec",
        input_schema=_exec_schema(),
        handler=execute,
        description_builder=lambda context: (
            "Run code and installed CLIs in the persistent workspace. In Unlimited, "
            "`from ledger_client import describe; describe(operation)` returns the "
            "executable JSON row schema (or all schemas when omitted), supported "
            "entry kinds, canonical tags and currency precision without database I/O. "
            "for transaction batches use `from ledger_client import create_transactions; "
            "create_transactions(ledger_id, rows)` with canonical fields type, "
            "source_account_id, destination_account_id, category_id, amount, currency, "
            "date, description, tags. It owns Journal semantics and category history. "
            "The same ledger_client exposes create_accounts(ledger_id, rows) with "
            "name, currency_code, account_type, opening_balance, opening_balance_as_of; "
            "create_categories(ledger_id, rows) with name, category_type, parent_id; "
            "reconcile_balances(ledger_id, rows) with account_id, target_balance, "
            "currency, date, idempotency_key; correct_balances(ledger_id, rows) posts "
            "signed difference_amount changes through the same reconciliation owner. "
            "Transaction import_source retains external_id and the optional "
            "destination_external_id for a merged transfer. All calls return committed, operation, "
            "row_count, totals and source_revision. Account/category/correction calls "
            "also return rows with IDs for the next call in the same program. "
            "Canonical writes return ledger_state counts captured after the write "
            "in its transaction, including system accounts and source-record coverage. "
            "For arbitrary SQL use `from ledger_client import execute; execute([sql, ...], include_rows=False)` "
            "in a Python program. Ordered SQL statements commit in one transaction; "
            "the final result set returns automatically with bound ledger evidence, "
            "row count and currency totals. No post-write query or binding call is needed. "
            "include_rows returns raw JSON values to your program, never value_marker objects. "
            "The model view uses compact value markers and shares max_output_tokens with diagnostics. "
            "Complete rows stay in the source snapshot; rows_truncated indicates a partial model view. "
            "Use filtered SQL for further detail rather than parsing model value markers in Python. "
            "Direct CLI/stdout output is diagnostic, not an evidence source. "
            "Use typed ledger/quant reads for financial amounts, billing cadence "
            "and account identity; SQL result types alone do not define these semantics. "
            "Batch dependent SQL and code in one command. "
            "Use analysis_write only if the command returns a running session. "
            "Never print connection credentials. For financial calculations, use values "
            "with expressions over actual vN evidence refs from ledger/quant reads "
            '(for example {"values":[{"key":"difference","expression":"v1-v2"}]}). '
            "These retain source bindings and published evidence; stdout is diagnostic, "
            "not a replacement for cited values. "
            if getattr(context, "unlimited", False)
            else "Publish source calculations with values, or run installed languages and "
            "CLIs with cmd in the Chat session's persistent analysis workspace. "
            "The host "
            "reads bound source values and computes exact Decimal results. Stdout/stderr "
            "are diagnostics, not published values. Return compact summaries; save large "
            "tables in workspace artifacts instead of printing them. Output is bounded "
            "by max_output_tokens (default 2000); omitted_bytes reports truncation. "
            "Request a larger limit explicitly when needed. "
            "Complete example (replace example refs with actual tool refs): "
            '{"values":[{"key":"change_percent",'
            '"unit":"percent","expression":"(v1-v2)/v2*100"}]}. '
            "A program can write the same values/artifacts object to $VESTRY_RESULTS_PATH. "
            "In values, vN identifiers resolve actual evidence directly; no repeated "
            "inputs list is needed. Names also resolve named files and other "
            "values[].key entries in this batch, including forward references. "
            "Batch keys stay in expressions and must not be listed in outer inputs; "
            "outer input objects bind external evidence files only. "
            "A unique published key from an earlier call in this run also resolves "
            "its original source; use vN when a key was reused. "
            "The host supplies value, currency and units; "
            "do not repeat source numbers or write a second calculation in Python. "
            "Arithmetic supports +, -, *, /, parentheses and round(expression, places), abs(expression), min(a,b,...) and max(a,b,...). Extremum operands must share units and cadence. "
            "Declare one output unit when needed: HKD is an amount, HKD/month "
            "is a monthly rate, percent stores 15 for 15%, and month is a duration. "
            "Omit unit to inherit the source calculation's units. "
            "Time conversions belong in the expression: total / 3 with unit=HKD/month "
            "gives a three-month average; monthly_cost * 6 with unit=HKD gives "
            "six months of spending. To compare one calendar month's amount "
            "with a monthly rate, use amount / 1 with unit=HKD/month. "
            "Use /12 or *12 for annual/monthly conversions, and a bound FX rate "
            "for currency conversion. Assets / monthly_cost with unit=month "
            "gives coverage. "
            "Use kind=simulation for hypothetical monetary assumptions or an "
            "assumed days-per-month conversion. A literal expression creates "
            "a separately citable assumption, e.g. "
            "{key:'income', expression:'0', unit:'HKD/month'}. "
            "Dependent calculations retain their scenario identity. "
            "Divide percent inputs by 100 before applying them to money; "
            "multiply a ratio by 100 and use unit=percent to publish a percentage. "
            "General file analysis reads json.load(open(paths['name']))['data'], where "
            "paths=json.loads(os.environ['VESTRY_INPUTS_JSON']). These are raw JSON "
            "values, not model-facing evidence cells: status is a string and numeric "
            "fields are scalars. This map is per command; "
            "To derive from a field in a record/result file, bind it once in that "
            "value: expression:'x0/2', "
            "inputs:[{name:'rows',locator:'items.0.amount'}]. "
            "Immutable files and Chat attachments are listed in "
            "$VESTRY_DATA_DIR/_manifest.json. The working directory is already "
            "$VESTRY_WORKSPACE_DIR. Write generated files in $VESTRY_OUTPUTS_DIR "
            "and declare them in the same JSON's artifacts array with "
            "artifact_id, relative_path and mime_type. Observations describe program "
            "outputs without asserting financial derivation proof. Preserve full "
            "precision and consistent aggregation inputs; display rounding is automatic. "
            "Chain dependent shell steps with && so failures retain their exit status."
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
