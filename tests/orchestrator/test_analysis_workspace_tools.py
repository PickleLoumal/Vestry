from __future__ import annotations

import asyncio
import traceback
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
from tests.support.vql_projection import inspect_publication
from vestry.analysis_runtime import (
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecutionResult,
    AnalysisWorkspaceScope,
    analysis_data_manifest_sha256,
)
from vestry.orchestrator.tool_outcome import (
    ToolOutcomeKind,
    ToolSideEffectState,
)
from vestry.orchestrator.tools.analysis_workspace import (
    _tool_output,
    make_analysis_tool_defs,
)


def _failed_result(
    error_code: str,
    *,
    error_message: str | None = None,
) -> AnalysisExecutionResult:
    scope = AnalysisWorkspaceScope(
        workspace_id="workspace-failure",
        session_scope_id="session-failure",
        ledger_scope_id="ledger-failure",
    )
    started = datetime.now(UTC)
    command = "false"
    return AnalysisExecutionResult(
        workspace_id=scope.workspace_id,
        workspace_scope=scope,
        session_id=123,
        execution_id="execution-failure",
        status="failed",
        command=command,
        request_sha256="0" * 64,
        shell="/bin/sh",
        workdir=".",
        data_manifest_sha256=analysis_data_manifest_sha256(()),
        started_at=started,
        finished_at=started,
        duration_ms=0,
        exit_code=1,
        error_code=error_code,
        error_message=error_message,
    )


def test_analysis_tools_expose_codex_unified_exec_protocol() -> None:
    definitions = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    assert [definition.name for definition in definitions] == [
        "analysis_exec",
        "analysis_write",
    ]
    by_name = {definition.name: definition for definition in definitions}

    exec_schema = by_name["analysis_exec"].input_schema
    assert exec_schema["type"] == "object"
    from jsonschema import Draft202012Validator

    validator = Draft202012Validator(exec_schema)
    validator.validate({"cmd": "pwd"})
    for obsolete in ({"artifacts": []}, {"cmd": "pwd", "artifacts": []}):
        assert list(validator.iter_errors(obsolete))
    assert "values" not in exec_schema["properties"]
    assert "$defs" not in exec_schema
    assert list(validator.iter_errors({}))
    assert list(validator.iter_errors({"cmd": {"values": []}}))
    assert {
        "cmd",
        "workdir",
        "tty",
        "login",
        "yield_time_ms",
        "max_output_tokens",
    } <= set(exec_schema["properties"])
    assert "inputs" not in exec_schema["properties"]
    assert "cell_id" not in exec_schema["properties"]
    assert "shell" not in exec_schema["properties"]

    write_schema = by_name["analysis_write"].input_schema
    assert write_schema["type"] == "object"
    assert write_schema["required"] == ["execution_id"]
    assert {"chars", "yield_time_ms", "max_output_tokens", "terminate"} <= set(
        write_schema["properties"]
    )

    for definition in definitions:
        assert definition.input_schema["type"] == "object"
        assert definition.evidence.requires_evidence is True
        assert definition.evidence.is_empty_result is not None
        assert definition.catalog.exposure == "direct"
        assert definition.catalog.permission_class == "read"


def test_analysis_model_projection_marks_incremental_output_as_diagnostic() -> None:
    execute, _ = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    projector = execute.results.model_projector
    assert projector is not None
    projected = projector(
        {
            "status": "succeeded",
            "session_id": 123,
            "execution_id": "execution",
            "data_files": [],
            "values": [],
            "_artifacts": [],
            "stdout": {"text": "42", "total_bytes": 2, "omitted_bytes": 0},
            "stderr": {"text": "", "total_bytes": 0, "omitted_bytes": 0},
            "summary": "Analysis command completed.",
        }
    )
    assert projected["diagnostics"]["stdout"]["text"] == "42"
    assert "session_id" not in projected
    assert projector({"status": "running", "execution_id": "exec_123"})["execution_id"] == "exec_123"


def test_analysis_model_projection_exposes_structured_output_validation_error() -> None:
    execute, _ = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    projector = execute.results.model_projector
    assert projector is not None
    output = _tool_output(
        _failed_result(
            "analysis_result_invalid",
            error_message="artifacts.0.relative_path: missing path",
        ),
        chat_session_id="chat",
    )

    projected = projector(output)

    assert projected["error_code"] == "analysis_result_invalid"
    assert output["error_message"] not in output["summary"]
    assert "summary" not in projected
    assert projected["error_message"] == ("artifacts.0.relative_path: missing path")


def test_analysis_model_does_not_repeat_workspace_manifest() -> None:
    execute, _ = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    binding = AnalysisDataBinding.from_data_file(
        AnalysisDataFile.from_json(
            source_id="ledger-source",
            relative_path="ledger.json",
            data={"amount": "42"},
            metadata={"evidence_ids": ["internal-evidence-id"]},
        )
    ).model_dump(mode="json")
    output = {"data_files": [binding]}
    projected = execute.results.model_projector(output)
    assert "data_files" not in projected
    assert output["data_files"][0]["metadata"]["evidence_ids"] == [
        "internal-evidence-id"
    ]
    assert output["data_files"][0]["sha256"] == binding["sha256"]


@pytest.mark.asyncio
async def test_registered_command_failure_keeps_diagnostics_and_allows_repair(tmp_path):
    from vestry.analysis_runtime import (
        AnalysisExecutionPolicy,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())
    snapshots = []
    proof_tasks = {}

    async def persist(snapshot):
        snapshots.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    definitions = make_analysis_tool_defs(service)
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler for tool in definitions},
        tool_defs=definitions,
        attribution_run=AttributionRun.open(
            run_id="repair-run", session_id="repair-session"
        ),
        intent_user_id="repair-user",
        source_snapshot_sink=persist,
        source_snapshot_tasks=proof_tasks,
        snapshot_user_id="repair-user",
    )
    try:
        failed = await handlers["analysis_exec"](
            {
                "cmd": (
                    "echo partial > saved.txt; echo before-failure; "
                    "echo missing-field >&2; exit 1"
                )
            },
            call_id="failed-command",
        )
        assert failed.kind is ToolOutcomeKind.HANDLER_FAILED
        assert failed.side_effect_state is ToolSideEffectState.POSSIBLE
        projected = definitions[0].results.model_projector(failed.public_payload())
        assert projected["exit_code"] == 1
        assert projected["diagnostics"]["stdout"]["text"] == "before-failure\n"
        assert projected["diagnostics"]["stderr"]["text"] == "missing-field\n"

        repaired = await handlers["analysis_exec"](
            {
                "cmd": (
                    "cd \"$VESTRY_DATA_DIR\" && python3 << 'PY'\n"
                    "import os\nfrom pathlib import Path\n"
                    "saved = Path(os.environ['VESTRY_WORKSPACE_DIR']) / 'saved.txt'\n"
                    "print(saved.read_text(), end='')\n"
                    "PY"
                )
            },
            call_id="repaired-command",
        )
        assert repaired.succeeded, repaired.public_payload()
        assert repaired.public_payload()["stdout"]["text"] == "partial\n"
        assert len(snapshots) == 2
        assert proof_tasks["repaired-command"].done()
        assert proof_tasks["repaired-command"].result().status == "available"

        published = await handlers["analysis_exec"](
            {
                "cmd": """python3 <<'PYTHON'
import os, json
from pathlib import Path
Path(os.environ['VESTRY_OUTPUTS_DIR'], 'sample.json').write_text('{}')
Path(os.environ['VESTRY_RESULTS_PATH']).write_text(json.dumps({"artifacts": [
    {"artifact_id": "synthetic", "relative_path": "sample.json",
     "mime_type": "application/json"}
]}))
PYTHON"""
            },
            call_id="heredoc-artifact",
        )
        assert published.succeeded, published.public_payload()
        assert published.public_payload()["artifacts"][0]["artifact_id"] == "synthetic"

        closed_stdin = await handlers["analysis_write"](
            {"execution_id": repaired.public_payload()["execution_id"], "chars": "input"},
            call_id="closed-stdin",
        )
        assert closed_stdin.kind is ToolOutcomeKind.INPUT_REJECTED
        assert "exited" in closed_stdin.summary or "closed" in closed_stdin.summary

        partial_reader = await handlers["analysis_exec"](
            {
                "cmd": "python -c 'import os,time; time.sleep(0.5); "
                'data=os.read(0,4); open("consumed.txt","wb").write(data)\'',
                "tty": True,
                "yield_time_ms": 250,
            },
            call_id="partial-reader",
        )
        import tty as terminal

        terminal.setraw(
            service.executions[partial_reader.public_payload()["session_id"]].pty_master
        )
        partial_stdin = await handlers["analysis_write"](
            {
                "execution_id": partial_reader.public_payload()["execution_id"],
                "chars": "abcd" * 100000,
            },
            call_id="partial-stdin",
        )
        assert partial_stdin.kind is ToolOutcomeKind.HANDLER_FAILED
        assert partial_stdin.side_effect_state is ToolSideEffectState.UNCERTAIN
        assert "Do not resend" in partial_stdin.summary
        # Poll the existing process; retrying the input would duplicate effects.
        await handlers["analysis_write"](
            {"execution_id": partial_reader.public_payload()["execution_id"]},
            call_id="partial-reader-poll",
        )
        consumed = await handlers["analysis_exec"](
            {"cmd": "cat consumed.txt"}, call_id="inspect-partial-write"
        )
        assert consumed.public_payload()["stdout"]["text"] == "abcd"

        running = await handlers["analysis_exec"](
            {"cmd": "sleep 30", "yield_time_ms": 250},
            call_id="running-command",
        )
        stopped = await handlers["analysis_write"](
            {"execution_id": running.public_payload()["execution_id"], "terminate": True},
            call_id="stop-command",
        )
        assert stopped.public_payload()["status"] == "cancelled"
        after_stop = await handlers["analysis_exec"](
            {"cmd": "echo resumed"},
            call_id="after-stop",
        )
        assert after_stop.succeeded
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 2])
async def test_failed_code_retains_completed_vql_result_references(count):
    from dataclasses import replace

    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.orchestrator.tool_pool import ToolPoolRequest
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    service, _ = engine(n=count)
    runtime = NativeRuntime(service, run_id="partial-run", session_id="partial-session")
    published = await runtime.query(
        {"queries": [{"name": "tx", "domain": "transaction"}], "outputs": ["tx"]}
    )
    result = _failed_result("command_execution_failed").model_copy(
        update={"ledger_results": (published.receipt,)}
    )

    async def completed_command(_arguments):
        return _tool_output(result, chat_session_id="completed-before-failure")

    snapshots = runtime.proofs
    definition = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)[0]
    definition = replace(
        definition,
        handler=completed_command,
        runtime=replace(definition.runtime, prepare_arguments=None),
    )
    run = runtime.run
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={definition.name: definition.handler},
        tool_defs=(definition,),
        attribution_run=run,
        source_snapshot_sink=runtime.persist,
        snapshot_user_id="partial-user",
        request_ctx=ToolPoolRequest(unlimited=True),
    )
    outcome = await handlers["analysis_exec"]({"cmd": "false"}, call_id="partial")
    assert outcome.kind is ToolOutcomeKind.HANDLER_FAILED
    assert len(snapshots) == 2
    payload = outcome.public_payload()
    assert not payload.get("evidence")
    projected = definition.results.model_projector(payload)

    from vestry.orchestrator.tool_result_store import project_tool_event_output

    event = project_tool_event_output(
        payload, definition, has_canonical_output=outcome.has_canonical_output
    )
    assert event["results"] == projected["results"]
    assert "ledger_results" not in event
    assert event["status"] == "failed" and event["exit_code"] == 1

    table = inspect_publication(published)["items"]["tx"]
    assert "items" not in projected
    receipt = published.receipt["result"]["items"]["tx"]
    assert receipt["ref"] == table["ref"]
    assert projected["results"] == [published.receipt["result"]]
    assert list(receipt["columns"]) == list(table["columns"])
    assert receipt["answer_token"] == table["answer_token"]
    assert "rows" not in receipt
    assert projected["diagnostics"]["stdout"] == payload["stdout"]
    assert "vql_results" not in projected
    assert "ledger_results" not in projected
    assert "artifacts" not in projected
    assert "values" not in projected
    assert table["ref"]
    assert len(table["rows"]) == count
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.vql.coordinates import field_reference

    references = ModelEvidenceReferenceIndex.from_snapshot(run.freeze())
    root = references.evidence_for_reference(table["ref"])
    from vestry.runtime.loop.execution import _compile_answer_for_delivery

    answer = _compile_answer_for_delivery(
        draft=f"[Result](result:{receipt['ref']})",
        snapshot=run.freeze(),
        visibility="user",
    )
    assert answer.document.blocks[0].result_evidence_id == root.evidence_id
    assert len(answer.document.blocks[0].rows) == count
    for ordinal, row in enumerate(table["rows"]):
        field = field_reference(table["result_id"], ordinal, "amount")
        assert references.evidence_for_reference(
            field
        ).quantity.decimal_value == Decimal(row["amount"]["value"])
    assert (
        len([e for e in run.freeze().evidence if e.locator.endswith(".amount")])
        == count
    )
    assert published.result["items"]["tx"]["columns"] == table["columns"]
    assert Decimal(receipt["row_count"]["value"]) == table["row_count"]
    assert (
        references.evidence_for_reference(
            receipt["row_count"]["ref"]
        ).quantity.decimal_value
        == count
    )
    assert receipt["scope"] == table["scope"]
    assert receipt["meaning"] == table["meaning"]
    assert projected["status"] == "failed"
    assert projected["exit_code"] == 1
    assert len(run.freeze().evidence) > 0


def test_structured_results_preserve_the_programs_selected_stdout():
    from copy import deepcopy

    projector = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)[
        0
    ].results.model_projector
    source = {
        "execution_id": "execution",
        "status": "succeeded",
        "values": [{"key": "answer", "value": "42"}],
        "stdout": {
            "text": "Full printed result",
            "total_bytes": 19,
            "omitted_bytes": 0,
        },
        "stderr": {"text": "", "total_bytes": 0, "omitted_bytes": 0},
    }
    original = deepcopy(source)
    result = projector(source)
    assert "values" not in result
    assert result["diagnostics"]["stdout"] == source["stdout"]
    assert source == original
    source["status"] = "failed"
    assert projector(source)["diagnostics"]["stdout"] == source["stdout"]


def test_code_tool_routes_ledger_work_to_native_queries():
    tool = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)[0]
    description = tool.render_description(None)
    assert "vql_query" in description and "vql_describe" in description
    assert "For ledger data use Python" not in description
    assert len(description.encode()) < 2048


@pytest.mark.parametrize("status", ["running", "succeeded", "failed"])
@pytest.mark.parametrize("stdout", ["", "HKD 2194.27"])
def test_command_evidence_distinguishes_file_identity_from_execution_output(
    status, stdout
):
    from vestry.analysis_runtime.contracts import AnalysisLogSnapshot
    from vestry.orchestrator.tools.analysis_workspace import _analysis_evidence

    file = AnalysisDataFile.from_bytes(
        source_id="attachment:statement",
        relative_path="attachments/statement.pdf",
        content=b"synthetic PDF bytes",
        media_type="application/pdf",
        metadata={"kind": "chat_file", "name": "statement.pdf"},
    )
    result = _failed_result("command_execution_failed").model_copy(
        update={
            "status": status,
            "data_files": (AnalysisDataBinding.from_data_file(file),),
            "stdout": AnalysisLogSnapshot(text=stdout, total_bytes=len(stdout)),
        }
    )
    payload = _tool_output(result, chat_session_id="evidence-test")
    observations = _analysis_evidence(payload)
    if status == "failed":
        assert observations == []
        return
    assert observations[0].source == "document"
    assert observations[0].kind == "context"
    assert observations[0].display_value == file.sha256
    assert len(observations) == 1 + bool(stdout)
    if stdout:
        observation = observations[1]
        assert observation.source == "calc"
        assert observation.display_value == stdout
        assert observation.metadata["semantic_verification"] == "not_asserted"
        assert observation.metadata["input_bindings"][0]["sha256"] == file.sha256


@pytest.mark.asyncio
@pytest.mark.parametrize("split_polls", [False, True])
async def test_model_receives_one_vql_diagnostic_across_execution_polls(
    tmp_path, monkeypatch, split_polls
):
    from vestry.analysis_runtime import (
        AnalysisExecutionPolicy,
        AnalysisWorkspaceService,
    )
    from vestry.analysis_runtime.buffers import IncrementalOutputBuffer
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.vql.sdk.ledger_client import VQLError, read

    issues = [{"type": "unknown_field", "loc": ["views", 0], "msg": "Unknown date"}]
    message = "Invalid VQL plan"

    async def reject(_program):
        raise ToolInputRepairError(message, details={"errors": issues})

    def run_script():
        try:
            read("transaction", limit=1)
        except VQLError:
            return traceback.format_exc()
        pytest.fail("expected a rejected VQL request")

    bridge = LedgerExecutionBridge(domain_query=reject)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        trace = await asyncio.to_thread(run_script)
        assert trace.count("views.0: Unknown date") == 1
    finally:
        await bridge.close()

    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    failed = _failed_result("command_execution_failed")
    execution = SimpleNamespace(
        done=asyncio.Event(),
        result=failed.model_copy(update={"ledger_errors": tuple(bridge.errors)}),
        ledger_result_cursor=0,
        ledger_error_cursor=0,
        stdout=IncrementalOutputBuffer(65536),
        stderr=IncrementalOutputBuffer(65536),
    )
    execution.done.set()
    execute, _ = make_analysis_tool_defs(service)

    async def poll():
        snapshot = await service._wait_snapshot(
            execution, yield_time_ms=10, max_output_tokens=10000, return_on_output=False
        )
        raw = _tool_output(snapshot, chat_session_id="chat")
        return raw, execute.results.model_projector(raw)["diagnostics"]

    reports = []
    if split_polls:
        _, first = await poll()
        reports.extend(first["errors"])
    warning = "之前的独立警告\n"
    execution.stderr.append((warning + trace).encode())
    raw, diagnostic = await poll()
    reports.extend(diagnostic.get("errors", ()))
    assert reports == [{"type": "ToolInputRepairError", "errors": issues}]
    assert diagnostic["stderr"]["text"] == warning
    assert raw["stderr"]["text"] == warning + trace

    # Matching text outside a supported traceback, an unreported VQL exception,
    # or a subsequent unrelated Python error must remain visible to the model.
    for independent in (
        "log: " + trace,
        trace.replace(message, "different host failure"),
        trace + "ValueError: separate failure\n",
    ):
        execution.stderr.append(independent.encode())
        _, diagnostic = await poll()
        assert diagnostic["stderr"]["text"] == independent
