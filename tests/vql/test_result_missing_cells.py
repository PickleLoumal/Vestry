"""A result's declared shape distinguishes missing fields from observed NULLs."""

import shlex

import pytest

from tests.analysis_runtime.test_command_authoring import _run_prepared
from tests.analysis_runtime.test_command_authoring import runtime as _native_runtime
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_null_values import nullable_engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.validation import validate_attribution
from vestry.orchestrator.tools.analysis_workspace import (
    _prepare_analysis_exec,
)

native_runtime = _native_runtime


@pytest.mark.asyncio
async def test_missing_null_zero_and_text_have_distinct_source_states(native_runtime):
    native = NativeRuntime(nullable_engine())
    native_runtime._domain_query = native.query
    code = """
from ledger_client import query
t = query({'queries': [{'name': 'rows', 'domain': 'transaction'}]})['items']['rows']
assert all(set(row) == set(t['columns']) for row in t['rows'])
for row in t['rows']:
    print({name: row[name].value for name in t['columns']})
null, zero, missing, text = t['rows']
assert null['amount'].datatype == 'null'
assert null['amount'].ref is not None
assert zero['amount'].value == 0
assert missing['amount'].ref is None
assert missing['amount'].value is None
assert missing['amount'].datatype == 'missing'
assert text['note'].value == 'null'
assert text['note'].datatype == 'string'
print(t['ref'])
"""
    prepared = await _prepare_analysis_exec(
        {"cmd": "python3 -c " + shlex.quote(code), "yield_time_ms": 10000},
        native.context,
    )
    result = await _run_prepared(native_runtime, prepared)
    assert result.status == "succeeded", result.stderr.text
    ref = result.stdout.text.strip().splitlines()[-1]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Complete analysis remains available.\n\n[Result](result:{ref})",
        evidence=native.run.freeze(),
    )
    assert "Complete analysis remains available." in answer.document.plain_text
    assert len(answer.document.blocks[1].rows) == 4
    assert validate_attribution(
        document=answer.document, attribution=answer.attribution
    ).is_valid
    # Missingness is not filled into the captured source or given a fake proof.
    snapshot = native.run.freeze()
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    result_table = next(e for e in snapshot.evidence if "vql_result" in e.metadata)
    manifest = result_table.metadata["vql_result"]
    assert "amount" not in manifest["rows"][2]["cells"]
    ref = f"vql://results/{manifest['presentation_id']}#/rows/2/amount"
    assert index.evidence_for_reference(ref) is None
