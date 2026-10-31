from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
from vestry.analysis_runtime import (
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionReceipt,
    AnalysisExecutionResult,
    AnalysisStructuredOutput,
    AnalysisValue,
    AnalysisWorkspaceScope,
    analysis_data_manifest_sha256,
    analysis_published_output_sha256,
    analysis_request_hash,
    analysis_runtime_fingerprint,
    analysis_workspace_manifest_sha256,
)
from vestry.analysis_runtime.contracts import sha256_hex
from vestry.orchestrator.tool_outcome import (
    ToolOutcomeKind,
    ToolSideEffectState,
)
from vestry.orchestrator.tools.analysis_workspace import (
    _analysis_evidence,
    _tool_output,
    make_analysis_tool_defs,
)


def _failed_result(
    error_code: str,
    *,
    error_message: str | None = None,
) -> AnalysisExecutionResult:
    scope = AnalysisWorkspaceScope.create(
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
        command_sha256=sha256_hex(command.encode()),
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
    validator.validate(
        {
            "inputs": ["v1"],
            "values": [
                {"key": "double", "expression": "v1 * 2"},
            ],
        }
    )
    validator.validate(
        {
            "values": [
                {
                    "key": "income",
                    "expression": "0",
                    "kind": "simulation",
                    "unit": "HKD",
                }
            ]
        }
    )
    # The recipe authors an expression; the executor owns its numeric result.
    assert list(validator.iter_errors({"values": [{"key": "income", "value": "v35"}]}))
    removed = {"value", "currency", "per_unit", "precision", "rounding_mode"}
    assert not removed.intersection(exec_schema["$defs"]["AnalysisValue"]["properties"])
    assert list(validator.iter_errors({}))
    assert list(validator.iter_errors({"cmd": {"values": []}}))
    assert {
        "cmd",
        "shell",
        "workdir",
        "tty",
        "login",
        "inputs",
        "yield_time_ms",
        "max_output_tokens",
    } <= set(exec_schema["properties"])
    assert "cell_id" not in exec_schema["properties"]

    write_schema = by_name["analysis_write"].input_schema
    assert write_schema["type"] == "object"
    assert write_schema["required"] == ["session_id"]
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
    assert projector({"status": "running", "session_id": 123})["session_id"] == 123


def test_failed_command_retains_committed_database_facts():
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
    from vestry.orchestrator.tool_outcome import ToolOutcome

    execute, _ = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    result = _failed_result("command_execution_failed").model_copy(
        update={
            "ledger_results": (
                {
                    "source_revision": "committed",
                    "row_count": 1,
                    "include_rows": True,
                    "rows": [
                        {
                            "id": "record-1",
                            "amount": "12.00",
                            "currency": "HKD",
                            "name": "Recorded",
                        }
                    ],
                },
            )
        }
    )
    payload = _tool_output(result, chat_session_id="chat", max_output_tokens=2000)
    # The process failed; the host's committed source result is still usable.
    assert payload["status"] == "failed" and payload["exit_code"] == 1
    assert ToolOutcome.from_handler_output(
        tool_name="analysis_exec", output=payload
    ).succeeded
    attached = attach_tool_evidence("analysis_exec", payload, execute.evidence)
    assert {item["locator"] for item in attached["evidence"]} >= {
        "ledger_results.0.rows.0.amount",
        "ledger_results.0.rows.0.name",
    }
    assert not execute.evidence.is_empty_result(payload)


def test_analysis_model_projection_exposes_structured_output_validation_error() -> None:
    execute, _ = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    projector = execute.results.model_projector
    assert projector is not None
    output = _tool_output(
        _failed_result(
            "analysis_result_invalid",
            error_message="values.0.precision: value has 3 fractional digits",
        ),
        chat_session_id="chat",
        max_output_tokens=2000,
    )

    projected = projector(output)

    assert projected["error_code"] == "analysis_result_invalid"
    assert output["error_message"] not in projected["summary"]
    assert projected["error_message"] == (
        "values.0.precision: value has 3 fractional digits"
    )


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


@pytest.mark.parametrize(
    ("value_overrides", "expected_display"),
    [
        ({}, "8.5 months"),
        ({"value": "2.500232588907850160498536871", "precision": None}, "2.5 months"),
        ({"value": "0.0000123456789", "unit": "scalar", "precision": None}, "0.000012"),
        ({"value": "9.6245", "unit": "ratio", "precision": None}, "9.62"),
        (
            {"value": "9007199254740993.129", "unit": "scalar", "precision": None},
            "9,007,199,254,740,993.13",
        ),
        (
            {
                "value": "-33.85046549247180461759482362",
                "unit": "percent",
                "precision": None,
            },
            "-33.85%",
        ),
        (
            {
                "value": "117605.72",
                "currency": "HKD",
                "unit": None,
                "measure": "amount",
                "precision": 2,
            },
            "117,605.72 HKD",
        ),
        (
            {
                "value": "31701.46",
                "currency": "HKD",
                "unit": None,
                "measure": "amount",
                "per_unit": "month",
                "precision": 2,
            },
            "31,701.46 HKD/month",
        ),
        (
            {
                "value": "9007199254740993.12",
                "currency": "HKD",
                "unit": None,
                "measure": "amount",
                "precision": 2,
            },
            "9,007,199,254,740,993.12 HKD",
        ),
        (
            {
                "value": "1234.567",
                "currency": "KWD",
                "unit": None,
                "measure": "amount",
                "precision": 3,
            },
            "1,234.567 KWD",
        ),
    ],
)
def test_runtime_receipt_owns_evidence_for_financial_value(
    value_overrides, expected_display
) -> None:
    scope = AnalysisWorkspaceScope.create(
        workspace_id="workspace-evidence",
        session_scope_id="session-evidence",
        ledger_scope_id="ledger-evidence",
    )
    data_file = AnalysisDataFile.from_json(
        source_id="source-cashflow",
        relative_path="source-cashflow.json",
        data={"monthly_cashflow": "2500"},
        metadata={"evidence_ids": ["ev-cashflow"]},
    )
    request = AnalysisExecRequest(
        workspace_scope=scope,
        command="python scenario.py",
        data_files=(data_file,),
    )
    binding = AnalysisDataBinding.from_data_file(data_file)
    value = AnalysisValue(
        key="stress_runway",
        label="Stress runway",
        value="8.5",
        unit="months",
        kind="simulation",
        measure="runway",
        calculation_method="monthly-cashflow-stress-v1",
        temporal_scope="as_of:2026-09-01",
        entity_scope="ledger:ledger-evidence",
        aggregation="scenario",
        scenario_id="income-down-20",
        precision=1,
        rounding="ROUND_HALF_EVEN",
        scope_relation="comparison",
    )
    value = AnalysisValue.model_validate({**value.model_dump(), **value_overrides})
    structured = AnalysisStructuredOutput(values=(value,))
    started = datetime.now(UTC)
    receipt = AnalysisExecutionReceipt.create(
        execution_id="execution-evidence",
        workspace_scope=scope,
        command=request.command,
        command_sha256=sha256_hex(request.command.encode()),
        request_sha256=analysis_request_hash(request),
        shell="/bin/sh",
        workdir=".",
        tty=False,
        login=False,
        data_files=(binding,),
        data_manifest_sha256=analysis_data_manifest_sha256((binding,)),
        workspace_input_manifest_sha256=analysis_workspace_manifest_sha256(()),
        workspace_output_manifest_sha256=analysis_workspace_manifest_sha256(()),
        published_output_sha256=analysis_published_output_sha256(
            values=structured.values,
            artifacts=(),
        ),
        runner_version="analysis-unified-exec-v1",
        runtime_fingerprint=analysis_runtime_fingerprint(
            shell="/bin/sh",
            runner_version="analysis-unified-exec-v1",
        ),
        sandbox_policy_sha256="1" * 64,
        dependency_fingerprint="2" * 64,
        started_at=started,
        finished_at=started,
        duration_ms=0,
        exit_code=0,
    )
    result = AnalysisExecutionResult(
        workspace_id=scope.workspace_id,
        workspace_scope=scope,
        session_id=123,
        execution_id=receipt.execution_id,
        status="succeeded",
        command=request.command,
        command_sha256=receipt.command_sha256,
        request_sha256=receipt.request_sha256,
        shell=receipt.shell,
        workdir=receipt.workdir,
        data_files=(binding,),
        data_manifest_sha256=receipt.data_manifest_sha256,
        values=(value,),
        receipt=receipt,
        started_at=started,
        finished_at=started,
        duration_ms=0,
        exit_code=0,
    )

    observations = _analysis_evidence(
        _tool_output(result, chat_session_id="chat", max_output_tokens=2000)
    )

    assert len(observations) == 1
    observation = observations[0]
    assert observation.display_value == expected_display
    assert observation.numeric_value == Decimal(value.value)
    assert observation.kind == "simulation"
    assert observation.confidence is None
    assert observation.derivation is None
    assert observation.source_revision == f"sha256:{receipt.receipt_sha256}"
    assert observation.scenario_id == "income-down-20"
    assert observation.temporal_scope == "as_of:2026-09-01"
    assert observation.metadata is not None
    assert observation.metadata["analysis_value_kind"] == "simulation"
    assert observation.metadata["execution_receipt"]["data_files"] == [
        binding.model_dump(mode="json")
    ]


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
        assert len(snapshots) == 1
        assert proof_tasks["repaired-command"].done()
        assert proof_tasks["repaired-command"].result().status == "available"

        # A valid heredoc remains valid when a structured artifact recipe is
        # supplied alongside cmd. Publication must not join the PY delimiter.
        published = await handlers["analysis_exec"](
            {
                "cmd": (
                    "python3 <<'PY'\n"
                    "import os\nfrom pathlib import Path\n"
                    "Path(os.environ['VESTRY_OUTPUTS_DIR'], 'sample.json')"
                    ".write_text('{}')\nPY"
                ),
                "artifacts": [
                    {
                        "artifact_id": "synthetic",
                        "relative_path": "sample.json",
                        "mime_type": "application/json",
                    }
                ],
            },
            call_id="heredoc-artifact",
        )
        assert published.succeeded, published.public_payload()
        assert published.public_payload()["artifacts"][0]["artifact_id"] == "synthetic"

        closed_stdin = await handlers["analysis_write"](
            {"session_id": repaired.public_payload()["session_id"], "chars": "input"},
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
                "session_id": partial_reader.public_payload()["session_id"],
                "chars": "abcd" * 100000,
            },
            call_id="partial-stdin",
        )
        assert partial_stdin.kind is ToolOutcomeKind.HANDLER_FAILED
        assert partial_stdin.side_effect_state is ToolSideEffectState.UNCERTAIN
        assert "Do not resend" in partial_stdin.summary
        # Poll the existing process; retrying the input would duplicate effects.
        await handlers["analysis_write"](
            {"session_id": partial_reader.public_payload()["session_id"]},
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
            {"session_id": running.public_payload()["session_id"], "terminate": True},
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


def test_analysis_uses_the_main_visible_value_authoring_contract():
    from vestry.orchestrator.tool_result_store import project_tool_model_output

    execute, _ = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)
    projected = project_tool_model_output(
        {
            "values": [
                {
                    "key": "total",
                    "value": "42",
                    "label": "Total",
                    "unit": "scalar",
                    "kind": "derived",
                    "scenario_id": "stale-recipe-scope",
                }
            ],
            "evidence": [
                {
                    "model_ref": "v1",
                    "item": {
                        "locator": "values.0.value",
                        "display_value": "HKD 42.00",
                        "quantity": {
                            "decimal_value": "42",
                            "dimension": "currency",
                            "canonical_unit": "HKD",
                            "per_unit": "month",
                            "temporal_scope": "2026-09",
                        },
                        "metadata": {"analysis_value_kind": "simulation"},
                    },
                }
            ],
        },
        execute,
    )
    assert projected["values"][0]["value"] == "HKD 42.00"
    assert "display_value" not in projected["values"][0]
    assert projected["values"][0]["ref"] == "v1"
    assert "value_marker" not in projected["values"][0]
    assert "evidence_ref" not in projected["values"][0]
    assert "formula_value" not in projected["values"][0]
    assert "decimal_value" not in projected["values"][0]
    assert projected["values"][0]["key"] == "total"
    assert projected["values"][0]["unit"] == "HKD"
    assert projected["values"][0]["per_unit"] == "month"
    assert projected["values"][0]["temporal_scope"] == "2026-09"
    assert projected["values"][0]["analysis_value_kind"] == "simulation"
    assert projected["values"][0]["kind"] == "simulation"
    assert "scenario_id" not in projected["values"][0]
    assert "evidence" not in projected
