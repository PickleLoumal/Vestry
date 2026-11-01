"""Source identity, typed calculations and replay through the real coding bridge."""

import json
import shlex
from decimal import Decimal

import pytest

from tests.analysis_runtime.test_command_authoring import _run_prepared
from tests.analysis_runtime.test_command_authoring import runtime as _native_runtime
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_metrics import engine, program
from vestry.analysis_runtime import AnalysisWriteRequest
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.orchestrator.tools.analysis_workspace import _prepare_analysis_exec
from vestry.orchestrator.vql_runtime import vql_execution_scope

native_runtime = _native_runtime


@pytest.mark.asyncio
async def test_native_calculation_survives_async_code_and_independent_replay(
    native_runtime,
):
    service, calls = engine()
    native = NativeRuntime(service)
    native_runtime._domain_query = native.query
    code = f"""
import json, time
from ledger_client import query, scalar
time.sleep(0.3)
r = query({program()!r})
selected = r['items']['difference']
ref = scalar(selected, 'value')
r = query({{'inputs': [{{'name':'amount','kind':'reference','ref':ref}}],
           'metrics':[{{'name':'twice','expression':'amount.value * 2'}}]}})
selected = r['items']['twice']
cell = scalar(selected, 'value')
print(json.dumps({{'value': str(cell.value), 'ref': cell.ref, 'text': str(cell)}}))
"""
    prepared = await _prepare_analysis_exec(
        {"cmd": "python3 -c " + shlex.quote(code), "yield_time_ms": 250}, native.context
    )
    result = await _run_prepared(native_runtime, prepared)
    assert result.status == "running"
    other = NativeRuntime(service, run_id="other")
    with vql_execution_scope(other.context):
        while result.status == "running":
            result = await native_runtime.analysis_write(
                AnalysisWriteRequest(
                    session_scope_id=result.workspace_scope.session_scope_id,
                    session_id=result.session_id,
                    yield_time_ms=1000,
                )
            )
    assert result.status == "succeeded", result.stderr.text
    restored = native_runtime.store.terminal_result(
        result.workspace_id, result.execution_id
    )
    cell = json.loads(restored.stdout.text)
    assert Decimal(cell["value"]) == 14
    assert len(calls) == 1
    assert other.run.evidence_count == 0
    assert "values" not in restored.model_dump()
    assert "source_values" not in restored.receipt.model_dump()
    evidence = native.run.reference_index().evidence_for_reference(cell["ref"])
    assert evidence.quantity.currency == "HKD"
    from vestry.attribution.compiler import AnswerAttributor

    answer = AnswerAttributor.compile(
        raw_markdown=cell["text"], evidence=native.run.freeze()
    )
    assert answer.document.plain_text == "14.00 HKD"
    replay = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert replay.status == "passed", replay.model_dump_json()
    assert len(restored.ledger_results) >= 2
