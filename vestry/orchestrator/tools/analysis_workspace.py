"""Provider-neutral unified exec tools backed by Vestry's data workspace."""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Mapping
from pathlib import PurePosixPath
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from vestry.analysis_runtime import (
    AnalysisArtifact,
    AnalysisDataBinding,
    AnalysisExecRequest,
    AnalysisExecutionErrorCode,
    AnalysisExecutionReceipt,
    AnalysisExecutionResult,
    AnalysisLogSnapshot,
    AnalysisRuntimePreparationError,
    AnalysisSandboxUnavailableError,
    AnalysisServiceClosedError,
    AnalysisWorkspaceExecutor,
    AnalysisWorkspaceScope,
    AnalysisWriteRequest,
    ProcessError,
    StdinWriteError,
    analysis_session_scope_id,
)
from vestry.analysis_runtime.contracts import (
    DEFAULT_ANALYSIS_OUTPUT_TOKENS,
    DEFAULT_ANALYSIS_SHELL,
    AnalysisVqlOperation,
)
from vestry.attribution.contracts import (
    CanonicalLiteral,
    EvidenceReference,
    LiteralSemanticKey,
)
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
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
from vestry.orchestrator.tools.model_projection import (
    _locator_index,
    _materialized_evidence,
)
from vestry.runtime.contracts import ArtifactPayload

_ANALYSIS_EXEC_CONTRACT_VERSION = "144"
_ANALYSIS_CONTROL_CONTRACT_VERSION = "96"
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

    vql_activity: tuple[AnalysisVqlOperation, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    ledger_results: tuple[dict[str, Any], ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    ledger_errors: tuple[dict[str, Any], ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    unlimited: bool = Field(default=False, exclude_if=lambda value: not value)

    schema_version: Literal[2] = 2
    status: Literal["running", "succeeded", "failed", "cancelled"]
    error: bool = False
    workspace_id: str = Field(pattern=_IDENTIFIER_PATTERN)
    workspace_scope: AnalysisWorkspaceScope
    session_id: int = Field(ge=1)
    execution_id: str = Field(pattern=_IDENTIFIER_PATTERN)
    command: str = Field(min_length=1)
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    shell: str = Field(min_length=1)
    workdir: str = Field(min_length=1)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataBinding, ...] = ()
    data_manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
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
    return AnalysisWorkspaceScope(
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


async def _prepare_analysis_exec(
    arguments: dict[str, Any],
    context: ToolRuntimePreparationContext,
) -> PreparedToolArguments:
    request = AnalysisExecRequest(
        unlimited=context.invocation.unlimited,
        workspace_scope=_workspace_scope_from_context(context),
        command=arguments["cmd"],
        shell=DEFAULT_ANALYSIS_SHELL,
        workdir=str(arguments.get("workdir") or "."),
        tty=bool(arguments.get("tty", False)),
        login=bool(arguments.get("login", False)),
        yield_time_ms=int(arguments.get("yield_time_ms", 10_000)),
        max_output_tokens=int(
            arguments.get("max_output_tokens", DEFAULT_ANALYSIS_OUTPUT_TOKENS)
        ),
    )
    return PreparedToolArguments(
        handler_arguments={
            "request": request,
            "vql_context": context,
            "chat_session_id": context.invocation.session_id,
        },
        snapshot_arguments={
            "cmd": request.command,
            "shell": request.shell,
            "workdir": request.workdir,
            "tty": request.tty,
            "login": request.login,
            "yield_time_ms": request.yield_time_ms,
            "max_output_tokens": request.max_output_tokens,
        },
    )


def _prepare_analysis_write(
    arguments: dict[str, Any],
    context: ToolRuntimePreparationContext,
) -> PreparedToolArguments:
    chars = str(arguments.get("chars") or "")
    terminate = bool(arguments.get("terminate", False))
    default_yield = 250 if chars else 5_000
    yield_time_ms = int(arguments.get("yield_time_ms", default_yield))
    scope = _workspace_scope_from_context(context)
    request = AnalysisWriteRequest(
        session_scope_id=scope.session_scope_id,
        workspace_id=scope.workspace_id,
        execution_id=arguments.get("execution_id"),
        session_id=arguments.get("session_id"),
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
        vql_activity=result.vql_activity,
        ledger_results=result.ledger_results,
        ledger_errors=result.ledger_errors,
        unlimited=result.unlimited,
        status=result.status,
        error=result.status in {"failed", "cancelled"},
        workspace_id=result.workspace_id,
        workspace_scope=result.workspace_scope,
        session_id=result.session_id,
        execution_id=result.execution_id,
        command=result.command,
        request_sha256=result.request_sha256,
        shell=result.shell,
        workdir=result.workdir,
        tty=result.tty,
        login=result.login,
        data_files=result.data_files,
        data_manifest_sha256=result.data_manifest_sha256,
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


def _analysis_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation | EvidenceReference]:
    producer_payload = dict(payload)
    producer_payload.pop("evidence", None)
    output = AnalysisToolOutput.model_validate(producer_payload, strict=False)
    if output.status not in {"running", "succeeded"}:
        return []
    observations: list[EvidenceObservation | EvidenceReference] = []
    for index, binding in enumerate(output.data_files):
        if binding.metadata.get("kind") != "chat_file":
            continue
        observations.append(
            EvidenceObservation(
                source="document",
                source_revision=f"sha256:{binding.sha256}",
                kind="context",
                label=f"Input file {binding.metadata.get('name', binding.relative_path)}",
                display_value=binding.sha256,
                locator=f"data_files.{index}.sha256",
                metadata={
                    "semantic_verification": "not_asserted",
                    "file_identity": binding.model_dump(mode="json"),
                },
            )
        )
    if output.stdout.text.strip():
        observations.append(
            EvidenceObservation(
                source="calc",
                source_authority="current_run_derivation",
                kind="observation",
                label="Execution stdout",
                display_value=output.stdout.text,
                locator="stdout.text",
                calculation_method="analysis-execution-v1",
                metadata={
                    "semantic_verification": "not_asserted",
                    "execution_id": output.execution_id,
                    "execution_status": output.status,
                    "command": output.command,
                    "request_sha256": output.request_sha256,
                    "input_bindings": [
                        binding.model_dump(mode="json") for binding in output.data_files
                    ],
                    "is_partial": output.status == "running"
                    or output.stdout.omitted_bytes > 0,
                    **(
                        {
                            "provenance_kind": "execution_receipt",
                            "execution_receipt": output.receipt.model_dump(mode="json"),
                        }
                        if output.receipt is not None
                        else {}
                    ),
                },
            )
        )
    if output.status != "succeeded" or output.receipt is None:
        return observations
    receipt = output.receipt
    receipt_metadata = {
        "provenance_kind": "execution_receipt",
        "semantic_verification": "not_asserted",
        "execution_receipt": receipt.model_dump(mode="json"),
    }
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


def _command_diagnostics(value):
    stdout = value.get("stdout")
    stderr = value.get("stderr")
    errors = value.get("ledger_errors") or ()
    if not errors:
        return {"stdout": stdout, "stderr": stderr}

    # The SDK reports the host exception to Python too. Suppress that exact
    # terminal traceback only when the host receipt is present in this poll.
    if isinstance(stderr, Mapping) and not stderr.get("omitted_bytes"):
        text = stderr.get("text") or ""
        prefix, marker, trace = text.rpartition("Traceback (most recent call last):\n")
        message = errors[-1].get("message")
        if (
            marker
            and message
            and trace.rstrip("\n").endswith(
                (
                    "\nledger_client.VQLError: " + message,
                    "\nvestry.vql.sdk.ledger_client.VQLError: " + message,
                )
            )
        ):
            # Keep any earlier independent stderr and the original raw byte count.
            stderr = {**stderr, "text": prefix}
    projected = []
    for error in errors:
        details = error.get("details") or {}
        if (
            error.get("type") == "ToolInputRepairError"
            and details.get("errors")
            and str(error.get("message", "")).startswith("Invalid VQL plan: ")
        ):
            projected.append({"type": error["type"], **details})
        else:
            projected.append(error)
    return {"errors": projected, "stdout": stdout, "stderr": stderr}


def _published_results(value):
    return [receipt["result"] for receipt in value.get("ledger_results", ())]


def _model_projection(value: Any) -> Any:
    if not isinstance(value, Mapping):
        return value
    references = _locator_index(_materialized_evidence(dict(value)))
    sources = [
        {
            "ref": references[f"data_files.{index}.sha256"]["ref"],
            "source_id": binding["source_id"],
            "relative_path": binding["relative_path"],
            "sha256": binding["sha256"],
        }
        for index, binding in enumerate(value.get("data_files", ()))
        if f"data_files.{index}.sha256" in references
    ]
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
                from vestry.attribution.anchors import artifact_anchor

                projected["answer_token"] = artifact_anchor(artifact_id)
                if item.get("mime") == "application/pdf":
                    projected["pdf_source_id"] = f"artifact:{artifact_id}"
            projected_artifacts.append(projected)
    results = _published_results(value)
    return {
        **{
            key: value[key]
            for key in ("status", "workdir", "exit_code", "error_code", "error_message")
            if value.get(key) is not None
        },
        **(
            {"execution_id": value["execution_id"]}
            if value.get("status") == "running"
            else {}
        ),
        **({"committed": True} if any(r.get("committed") for r in results) else {}),
        **({"results": results} if results else {}),
        **({"artifacts": projected_artifacts} if projected_artifacts else {}),
        **({"input_sources": sources} if sources else {}),
        **(
            {
                "stdout_reference": {
                    "ref": references["stdout.text"]["ref"],
                    "source": "calc",
                    "semantic_verification": "not_asserted",
                    "execution_status": value.get("status"),
                }
            }
            if "stdout.text" in references
            else {}
        ),
        "diagnostics": _command_diagnostics(value),
    }


def _analysis_result_is_empty(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return True
    if value.get("status") not in {"running", "succeeded"}:
        return True
    stdout = value.get("stdout") or {}
    return not (
        stdout.get("text", "").strip()
        or any(
            binding.get("metadata", {}).get("kind") == "chat_file"
            for binding in value.get("data_files", ())
        )
        or value.get("_artifacts")
    )


def _event_projection(value):
    result = {
        key: item
        for key, item in value.items()
        if key not in {"evidence", "ledger_results"}
    }
    if results := _published_results(value):
        result["results"] = results
    return result


def _result_spec() -> ToolResultSpec:
    from vestry.orchestrator.vql_runtime import restore_vql_results

    return ToolResultSpec(
        output_schema=AnalysisToolOutput.model_json_schema(by_alias=True),
        never_persist=True,
        model_view="analysis",
        model_projector=_model_projection,
        event_projector=_event_projection,
        snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
        restore_output=restore_vql_results,
    )


def _exec_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["cmd"],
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
                "description": (
                    "Starting directory for this call, relative to "
                    "$VESTRY_WORKSPACE_DIR. Default '.' selects the workspace root."
                ),
            },
            "login": {"type": "boolean", "default": False},
            "tty": {
                "type": "boolean",
                "default": False,
                "description": "Allocate a PTY for interactive stdin; otherwise stdin is closed.",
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
    }


def _write_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "execution_id": {"type": "string", "pattern": _IDENTIFIER_PATTERN},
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
        "required": ["execution_id"],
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
            resource_id=str(
                arguments.get("execution_id") or arguments.get("session_id") or "*"
            ),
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
        from vestry.orchestrator.vql_runtime import vql_execution_scope

        with vql_execution_scope(arguments["vql_context"]):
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
        description_builder=(
            "Execute code in an isolated workspace. Files persist; each call starts "
            "a fresh shell at workdir (default: $VESTRY_WORKSPACE_DIR).\n"
            "For short Python programs use a heredoc (python - <<'PY'\n...\nPY); "
            "for reusable scripts use relative paths. $TMPDIR is private writable scratch; "
            "do not hardcode /tmp or /var/tmp. Select a subdirectory with workdir "
            "instead of combining cd with repeated path prefixes.\n"
            "Read attachments from $VESTRY_DATA_DIR/_manifest.json. Write artifacts "
            "under $VESTRY_OUTPUTS_DIR. To publish files, write a JSON object to "
            "$VESTRY_RESULTS_PATH with an artifacts array; each entry has artifact_id, "
            "relative_path (from outputs), and mime_type.\n"
            "For ledger data use Python: from ledger_client import query, describe, sample. "
            "For unfamiliar operations, describe(domain) lists names; describe(domain, action=...) gives write parameters. "
            "describe(domain, view)['relations'][domain + '.' + view] provides parameters, "
            "columns and selection (the View JSON Schema with predicate and sort definitions). "
            "For reconciliation, query a View filtered by the requested dates and matching "
            "fields without a row limit. sample() returns a preview. "
            "Set Query.all_rows=True for an intentional full export. "
            "Read query(program)['items'][name]['rows']; use cell.value in Python and print "
            "the cell to retain its evidence. table['columns'] describes returned fields; "
            "table['row_count'].value counts returned rows.\n"
            'Example: query({"queries":[{"name":"cards","domain":"account"}],'
            '"views":[{"name":"matches","source":"cards","where":[{"field":"card_last4",'
            '"value":"1234"},{"field":"currency_code","value":"HKD"}],"columns":["id","name","currency_code"]}]})\n'
            "If status is running, poll execution_id with analysis_write. On failure, inspect "
            "the named source and field in diagnostics before retrying that read; completed queries, committed writes and files survive a later "
            "script failure."
        ),
        semantics=ToolSemanticsSpec(interrupt_behavior="cancel"),
        runtime=ToolRuntimeSpec(
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
            prepare_arguments=_prepare_analysis_exec,
        ),
        results=_result_spec(),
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
        results=_result_spec(),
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
    "AnalysisToolOutput",
    "analysis_workspace_scope",
    "make_analysis_tool_defs",
]
