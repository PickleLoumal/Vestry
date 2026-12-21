"""A native result selection projects the selected table, not its tool envelope."""

from dataclasses import replace

import pytest

from tests.orchestrator.test_analysis_workspace_tools import _failed_result
from tests.support.analysis_runtime import CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR
from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.analysis_workspace import (
    _tool_output,
    make_analysis_tool_defs,
)
from vestry.vql.coordinates import result_reference


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 2000])
async def test_native_result_selection_keeps_only_its_table_and_bound_members(
    count,
):
    service, _ = engine(n=count)
    runtime = NativeRuntime(
        service, run_id="native-selection", session_id="native-selection"
    )
    published = await runtime.query(
        {
            "queries": [{"name": "all", "domain": "transaction"}],
            "views": [{"name": "amounts", "source": "all", "columns": ["amount"]}],
            "outputs": ["all", "amounts"],
        }
    )
    unrelated = await runtime.query(
        {
            "queries": [{"name": "unrelated", "domain": "transaction"}],
        }
    )
    output = _tool_output(
        _failed_result("command_execution_failed").model_copy(
            update={
                "ledger_results": (published.receipt, unrelated.receipt),
            }
        ),
        chat_session_id="native-selection",
    )

    async def execute(_):
        return output

    snapshots = runtime.proofs
    tool = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)[0]
    tool = replace(
        tool, handler=execute, runtime=replace(tool.runtime, prepare_arguments=None)
    )
    run = runtime.run
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler},
        tool_defs=(tool,),
        attribution_run=run,
        source_snapshot_sink=runtime.persist,
        snapshot_user_id="test",
        request_ctx=ToolPoolRequest(unlimited=True),
    )
    outcome = await handlers["analysis_exec"]({"cmd": "false"}, call_id="source")
    table_data = inspect_publication(published)["items"]["amounts"]
    result_id = table_data["result_id"]
    # Complete proofs and other output tables are unchanged in host storage.
    assert set(snapshots[0].canonical_payload["items"]) == {"all", "amounts"}
    assert "ledger_results" not in snapshots[0].canonical_payload
    assert len(snapshots) == 3
    assert snapshots[-1].canonical_payload["ledger_results"] == [
        published.receipt,
        unrelated.receipt,
    ]
    # The command does not re-expand intermediate data into model context.
    # Its program-owned native result remains source-bound after process failure.
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.contracts import TableBlock

    receipt = tool.results.model_projector(outcome.public_payload())
    assert "items" not in receipt
    assert receipt["diagnostics"]["stdout"] == output["stdout"]
    assert "vql_results" not in receipt
    table_ref = returned_item(published, "amounts")
    assert "ledger_results" not in receipt
    assert table_ref["ref"] == returned_item(published, "amounts")["ref"]
    assert table_ref["row_count"]["datatype"] == "decimal"
    assert table_ref["row_count"]["value"] == str(count)
    answer = AnswerAttributor.compile(
        raw_markdown=f"[Result](result:{table_ref['ref']})",
        evidence=run.freeze(),
    )
    assert len(answer.document.blocks) == 1
    table = answer.document.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows) == count
    if count == 1:
        scalar = table_data["rows"][0]["amount"]
        from vestry.attribution.anchors import value_anchor

        direct = AnswerAttributor.compile(
            raw_markdown=value_anchor(scalar["ref"]), evidence=run.freeze()
        )
        assert direct.document.plain_text == "1 HKD"
        assert table_data["rows"][0]["amount"]["value"] == "1"
        assert direct.attribution.evidence[0].quantity.decimal_value == 1
        from vestry.attribution.references import (
            ModelEvidenceReferenceIndex,
            model_references_in,
            rebind_model_references,
        )

        source = ModelEvidenceReferenceIndex.from_snapshot(run.freeze())
        token = f"[Result](result:{table_ref['ref']})"
        (reference,) = model_references_in(token)
        root = source.evidence_for_reference(reference)
        resumed = AttributionRun.open(run_id="later", session_id="native-selection")
        resumed.import_snapshot(run.freeze(), evidence_ids=(root.evidence_id,))
        target = ModelEvidenceReferenceIndex.from_snapshot(resumed.freeze())
        assert (
            target.evidence_for_reference(
                result_reference(result_id) + "#/row_count"
            ).quantity.decimal_value
            == count
        )
        rebound = rebind_model_references(
            token, {reference: target.reference_for_evidence_id(root.evidence_id)}
        )
        replay = AnswerAttributor.compile(
            raw_markdown=rebound, evidence=resumed.freeze()
        )
        assert replay.document.plain_text == answer.document.plain_text
    assert len(table_ref["rows"]) == count
    activity = published.receipt["result"]["items"]["amounts"]
    assert "rows" not in activity
    assert "cell_evidence" not in activity


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 2000])
async def test_cross_call_renaming_and_bundle_reordering_reuse_original_handles(count):
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.query_session import QuerySession, query_session_scope

    service, reads = engine(n=count)
    runtime = NativeRuntime(service, run_id="renamed", session_id="renamed")
    publications = []

    async def execute(arguments):
        publication = await runtime.query(arguments)
        publications.append(publication)
        return _tool_output(
            _failed_result("command_execution_failed").model_copy(
                update={"ledger_results": (publication.receipt,)}
            ),
            chat_session_id="renamed",
        )

    tool = make_analysis_tool_defs(CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR)[0]
    tool = replace(
        tool, handler=execute, runtime=replace(tool.runtime, prepare_arguments=None)
    )
    run = runtime.run
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler},
        tool_defs=(tool,),
        attribution_run=run,
        source_snapshot_sink=runtime.persist,
        snapshot_user_id="test",
        request_ctx=ToolPoolRequest(unlimited=True),
    )
    receipts = []
    with query_session_scope(QuerySession(), "ledger"):
        for name in ("original", "renamed"):
            outcome = await handlers["analysis_exec"](
                {"queries": [{"name": name, "domain": "transaction"}]}, call_id=name
            )
            assert "items" not in tool.results.model_projector(outcome.public_payload())
            receipts.append(publications[-1].receipt["result"])
    assert len(reads) == 1
    first = next(iter(receipts[0]["items"].values()))
    reused = next(iter(receipts[1]["items"].values()))
    assert first["ref"] == reused["ref"]
    assert "rows" not in first and "rows" not in reused
    answer = AnswerAttributor.compile(
        raw_markdown=f"[Result](result:{reused['ref']})", evidence=run.freeze()
    )
    assert len(answer.document.blocks[0].rows) == count
    checked = verify_answer_snapshot(
        answer, interaction_id="renamed", source_snapshots=tuple(runtime.proofs)
    )
    assert checked.status == "passed"
