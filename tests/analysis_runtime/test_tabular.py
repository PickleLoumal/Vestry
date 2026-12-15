"""Attachment structure is computed by the reader, independently of finance mappings."""

import csv
from io import BytesIO, StringIO

import pyarrow as pa
import pyarrow.csv as pcsv
import pyarrow.parquet as pq
import pytest

from vestry.analysis_runtime import AnalysisExecutionPolicy
from vestry.analysis_runtime.tabular import describe_table
from vestry.analysis_runtime.workspace_store import AnalysisWorkspaceStore
from vestry.runtime.transcript_items import provider_message_content_from_chat_input


@pytest.mark.asyncio
async def test_csv_structure_survives_staging_without_inlining_or_changing_rows(
    tmp_path,
):
    stream = StringIO()
    stream.write("Exported measurements\n")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["record", "value", "note"])
    records = [[str(i), "12.30", 'Quoted "value",\nnext line'] for i in range(2000)]
    writer.writerows(records)
    original = stream.getvalue().encode("utf-8-sig")
    store = AnalysisWorkspaceStore(tmp_path, policy=AnalysisExecutionPolicy())
    binding = store.stage_session_data_file(
        "session-table",
        source_id="attachment:source",
        relative_path="files/table.csv",
        media_type="text/csv",
        handle=BytesIO(original),
        metadata={"name": "table.csv"},
    )
    table = binding.metadata["table"]
    assert table["row_count"] == 2000
    assert table["read_options"]["read_options"]["skip_rows"] == 1
    assert table["read_options"]["read_options"]["autogenerate_column_names"] is False
    assert list(table["columns"]) == ["record", "value", "note"]
    _, handle = store.open_session_data_file("session-table", binding.source_id)
    with handle:
        assert handle.read() == original
    store.commit_staged_session_data_files(
        "session-table", source_ids=frozenset({binding.source_id})
    )
    from vestry.analysis_runtime import (
        AnalysisExecRequest,
        AnalysisWorkspaceScope,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )

    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=AnalysisWorkspaceScope(
                    workspace_id="read-table",
                    session_scope_id="session-table",
                    ledger_scope_id="ledger",
                ),
                command="""python - <<'PY'
import json, os
from pathlib import Path
import pyarrow.csv as csv
root = Path(os.environ['VESTRY_DATA_DIR'])
binding, = json.loads((root / '_manifest.json').read_text())['files']
options = binding['metadata']['table']['read_options']
frame = csv.read_csv(
    root / binding['relative_path'],
    read_options=csv.ReadOptions(**options['read_options']),
    parse_options=csv.ParseOptions(**options['parse_options']),
    convert_options=csv.ConvertOptions(**options['convert_options']),
).to_pandas()
assert list(frame.columns) == ['record', 'value', 'note']
assert frame['value'].iloc[0] == '12.30'
assert frame['note'].iloc[0] == 'Quoted "value",\\nnext line'
print(len(frame))
PY""",
                yield_time_ms=10000,
            )
        )
        assert result.status == "succeeded", result.stderr.text
        assert result.stdout.text.strip() == "2000"
    finally:
        await service.aclose()
    content = provider_message_content_from_chat_input(
        [{"type": "file", "relativePath": binding.relative_path, "table": table}],
        fallback_text="Analyze these measurements",
    )
    assert '"row_count": 2000' in content
    assert "Quoted" not in content
    assert len(content) < 1500


def test_parquet_uses_embedded_schema_and_csv_reader_errors_remain_visible(tmp_path):
    path = tmp_path / "data.parquet"
    pq.write_table(pa.table({"count": [1, 2], "label": ["a", "b"]}), path)
    profile = describe_table(
        path, filename=path.name, media_type="application/octet-stream"
    )
    assert profile["row_count"] == 2
    assert profile["columns"] == {"count": "int64", "label": "string"}
    assert profile["read_options"] == {}
    path = tmp_path / "bad.csv"
    path.write_bytes(b"a,b\n\xff,2\n")
    profile = describe_table(path, filename=path.name, media_type="text/csv")
    assert profile["error"]
    assert "row_count" not in profile
    assert path.read_bytes() == b"a,b\n\xff,2\n"


def test_csv_keeps_lexical_values_and_late_types_after_dialect_sample(tmp_path):
    path = tmp_path / "mixed.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["identifier", "amount"])
        writer.writerows(
            (f"{index:08}", "0.123456789012345678901234567890")
            for index in range(25000)
        )
        writer.writerow(["external-id", "not an amount"])
    profile = describe_table(path, filename=path.name, media_type="text/csv")
    assert profile["row_count"] == 25001
    assert profile["columns"] == {"identifier": "string", "amount": "string"}
    options = profile["read_options"]
    rows = pcsv.read_csv(
        path,
        read_options=pcsv.ReadOptions(**options["read_options"]),
        parse_options=pcsv.ParseOptions(**options["parse_options"]),
        convert_options=pcsv.ConvertOptions(**options["convert_options"]),
    ).to_pylist()
    assert rows[0] == {
        "identifier": "00000000",
        "amount": "0.123456789012345678901234567890",
    }
    assert rows[-1] == {"identifier": "external-id", "amount": "not an amount"}


@pytest.mark.asyncio
@pytest.mark.parametrize("unlimited", [False, True])
async def test_coding_runtime_reads_native_vql_in_both_modes(tmp_path, unlimited):
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.analysis_runtime import (
        AnalysisExecRequest,
        AnalysisWorkspaceScope,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )

    query_engine, reads = engine(n=2000)
    runtime = NativeRuntime(query_engine)
    service = AnalysisWorkspaceService(
        tmp_path,
        execution_policy=AnalysisExecutionPolicy(),
        domain_query=runtime.query,
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                unlimited=unlimited,
                workspace_scope=AnalysisWorkspaceScope(
                    workspace_id="workspace-libraries",
                    session_scope_id="session-libraries",
                    ledger_scope_id="ledger-libraries",
                ),
                command="""python - <<'PY'
import os
from pathlib import Path
import pyarrow, ibis, ledger_client
assert Path(ledger_client.__file__).parent.parent.name == "sdk"
assert "VESTRY_SOURCE_DIR" not in os.environ
result = ledger_client.query({
    "queries": [{"name": "tx", "domain": "transaction"}],
    "views": [{"name": "last", "source": "tx",
               "where": [{"field": "amount", "op": "eq", "value": 2000}]}],
    "outputs": ["tx", "last"]})
assert result["items"]["tx"]["row_count"].value == 2000
reference = ledger_client.scalar(result["items"]["last"], "amount")
assert reference is result["items"]["last"]["rows"][0]["amount"]
assert reference.value == 2000
print(next(iter(result["items"].values()))["row_count"])
PY""",
                yield_time_ms=10000,
            )
        )
        assert result.status == "succeeded", result.stderr.text
        count = result.ledger_results[0]["result"]["items"]["tx"]["row_count"]
        assert result.stdout.text.strip() == count["answer_token"]
        assert len(reads) == 1
        assert (
            next(iter(result.ledger_results[0]["result"]["items"].values()))[
                "row_count"
            ]["value"]
            == "2000"
        )
        assert len(runtime.proofs) == 1
        assert len(runtime.proofs[0].canonical_payload["items"]["tx"]["rows"]) == 2000
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_complete_metadata_survives_default_code_output(tmp_path):
    import json

    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.analysis_runtime import (
        AnalysisExecRequest,
        AnalysisWorkspaceScope,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )
    from vestry.vql.catalog import describe_catalog

    query_engine, reads = engine()
    runtime = NativeRuntime(query_engine)
    service = AnalysisWorkspaceService(
        tmp_path,
        execution_policy=AnalysisExecutionPolicy(),
        domain_query=runtime.query,
        domain_catalog=lambda **kwargs: describe_catalog(
            query_engine.catalog, (), **kwargs
        ),
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=AnalysisWorkspaceScope(
                    workspace_id="metadata",
                    session_scope_id="metadata",
                    ledger_scope_id="ledger",
                ),
                command="""python - <<'PYTHON'
import json, ledger_client
catalog = ledger_client.describe(domain="transaction", view="default")
for name, operation in catalog["relations"].items():
    print(json.dumps({
        "name": name,
        "meaning": operation["meaning"],
        "params": list(operation["parameters"]["properties"]),
        "cols": list(operation["columns"]),
    }))
print(json.dumps(catalog))
PYTHON""",
                yield_time_ms=10000,
            )
        )
        assert result.status == "succeeded", result.stderr.text
        assert result.stdout.omitted_bytes == 0
        *operations, raw_catalog = result.stdout.text.splitlines()
        contracts = json.loads(raw_catalog)
        assert contracts == describe_catalog(
            query_engine.catalog, (), domain="transaction", view="default"
        )
        assert [json.loads(line) for line in operations] == [
            {
                "name": name,
                "meaning": operation["meaning"],
                "params": list(operation["parameters"]["properties"]),
                "cols": list(operation["columns"]),
            }
            for name, operation in contracts["relations"].items()
        ]
        assert not reads
        assert not result.ledger_results
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_after_read", [False, True])
async def test_running_python_retains_vql_state_and_publishes_completed_reads_once(
    tmp_path,
    fail_after_read,
):
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.analysis_runtime import (
        AnalysisExecRequest,
        AnalysisWorkspaceScope,
        AnalysisWorkspaceService,
        AnalysisWriteRequest,
        resolve_native_analysis_sandbox,
    )
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    query_engine, reads = engine(n=2)
    runtime = NativeRuntime(query_engine)
    service = AnalysisWorkspaceService(
        tmp_path,
        execution_policy=AnalysisExecutionPolicy(),
        domain_query=runtime.query,
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        result = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=AnalysisWorkspaceScope(
                    workspace_id="live-read",
                    session_scope_id="live-read",
                    ledger_scope_id="ledger",
                ),
                command="""python -u -c 'from ledger_client import query, scalar
saved = query({"queries": [{"name": "tx", "domain": "transaction"}]})
try:
    query({"queries": [{"name": "unknown", "domain": "unknown"}]})
except Exception as exc:
    print("caught query error", str(exc))
print("query-complete", flush=True)
input()
cell = next(iter(saved["items"].values()))["rows"][0]["amount"]
print("field-ref", cell.ref, flush=True)
input()
"""
                + (
                    'unmatched = [(saved["items"]["tx"]["rows"][0], [])]\n'
                    'for row in unmatched: print(row["amount"])\n'
                    if fail_after_read
                    else ""
                )
                + "'",
                tty=True,
                yield_time_ms=1000,
            )
        )
        stdout = result.stdout.text
        for _ in range(20):
            if "query-complete" in stdout:
                break
            result = await service.analysis_write(
                AnalysisWriteRequest(
                    session_id=result.session_id,
                    session_scope_id="live-read",
                    chars="",
                    yield_time_ms=250,
                )
            )
            stdout += result.stdout.text
        assert "query-complete" in stdout
        assert result.status == "running"
        assert len(result.ledger_results) == 1
        assert len(result.ledger_errors) == 1
        operation_errors = result.ledger_errors
        from vestry.orchestrator.tools.analysis_workspace import (
            _model_projection,
            _tool_output,
        )

        projected = _model_projection(_tool_output(result, chat_session_id="live-read"))
        assert "items" not in projected
        (failure,) = operation_errors
        assert failure["type"] == "ToolInputRepairError"
        assert failure["message"] == "Invalid VQL plan"
        assert failure["details"]["errors"][0]["loc"] == ["queries", 0, "domain"]
        assert projected["diagnostics"]["errors"] == [
            {"type": failure["type"], "errors": failure["details"]["errors"]}
        ]
        assert projected["diagnostics"]["stdout"]["text"] == result.stdout.text
        receipt = result.ledger_results[0]
        answer = AnswerAttributor.compile_results(
            references=(next(iter(receipt["result"]["items"].values()))["ref"],),
            evidence=runtime.run.freeze(),
        )
        assert (
            verify_answer_snapshot(
                answer,
                interaction_id="native-test",
                source_snapshots=tuple(runtime.proofs),
            ).status
            == "passed"
        )
        continued = await service.analysis_write(
            AnalysisWriteRequest(
                session_id=result.session_id,
                session_scope_id="live-read",
                chars="\n",
                yield_time_ms=1000,
            )
        )
        stdout = continued.stdout.text
        for _ in range(20):
            if "field-ref v" in stdout:
                break
            continued = await service.analysis_write(
                AnalysisWriteRequest(
                    session_id=result.session_id,
                    session_scope_id="live-read",
                    chars="",
                    yield_time_ms=250,
                )
            )
            stdout += continued.stdout.text
            assert continued.ledger_results == ()
            assert continued.ledger_errors == ()
        assert "field-ref v" in stdout
        assert continued.ledger_results == ()
        assert continued.ledger_errors == ()
        final = await service.analysis_write(
            AnalysisWriteRequest(
                session_id=result.session_id,
                session_scope_id="live-read",
                chars="\n",
                yield_time_ms=1000,
            )
        )
        final_diagnostics = final.stdout.text + final.stderr.text
        for _ in range(20):
            if final.status != "running":
                break
            final = await service.analysis_write(
                AnalysisWriteRequest(
                    session_id=result.session_id,
                    session_scope_id="live-read",
                    chars="",
                    yield_time_ms=250,
                )
            )
            final_diagnostics += final.stdout.text + final.stderr.text
        assert final.status == ("failed" if fail_after_read else "succeeded"), (
            final.stderr.text
        )
        if fail_after_read:
            assert final.error_code == "command_execution_failed"
            assert "TypeError" in final_diagnostics
        assert final.ledger_results == ()
        assert final.ledger_errors == ()
        assert len(reads) == 1
        # The terminal execution archive still contains the complete source.
        archived = service.executions[result.session_id].result
        assert archived.ledger_results == (receipt,)
        assert archived.ledger_errors == operation_errors
        if fail_after_read:
            # Repair only the presentation, using the result already returned
            # before the asynchronous Python failure. No second source read.
            import json
            import shlex

            table_id = receipt["result"]["items"]["tx"]["result_id"]
            program = {
                "reuse": [{"name": "saved", "result_id": table_id}],
                "outputs": ["saved"],
            }
            repaired = await service.analysis_exec(
                AnalysisExecRequest(
                    workspace_scope=result.workspace_scope,
                    command="python -c "
                    + shlex.quote(
                        "from ledger_client import query\n"
                        f"table = query({json.dumps(program)})['items']['saved']\n"
                        "print(table['row_count'].value)"
                    ),
                    yield_time_ms=10000,
                )
            )
            assert repaired.status == "succeeded", repaired.stderr.text
            assert repaired.stdout.text.strip() == "2"
            assert len(reads) == 1
    finally:
        await service.aclose()
