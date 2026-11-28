"""Activity transport keeps manifests; evidence and canonical data keep their owners."""

import json

import pytest

from tests.support.vql_results import result_contract
from tests.test_assistant_publication_lifecycle import _collector
from tests.vql.test_domain_protocol import engine
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.orchestrator.tool_result_store import project_tool_event_output
from vestry.orchestrator.tools.vql import make_vql_proposal_tool
from vestry.runtime.loop.model_loop import RuntimeToolEnd


@pytest.mark.asyncio
async def test_collector_publishes_manifest_and_complete_evidence_separately():
    service, _ = engine(n=2000)
    bundle = await service.execute(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "outputs": ["records"],
        }
    )
    tool = result_contract()
    result = materialize_tool_evidence("vql", bundle, tool.evidence)
    context, collector = _collector()
    run = collector._attribution_run
    run.ingest_tool_result(call_id="query", tool_name="vql", drafts=result.drafts)
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    handles = {handle.evidence_id: handle for handle in snapshot.handles}
    payload = {
        **result.payload,
        "evidence": [
            {
                "model_ref": refs.reference_for_evidence_id(item.evidence_id),
                "handle": handles[item.evidence_id].model_dump(mode="json"),
                "item": item.model_dump(mode="json"),
            }
            for item in snapshot.evidence
        ],
    }
    canonical_before = json.dumps(payload, sort_keys=True)
    outcome = ToolOutcome.succeeded_result(tool_name="vql", output=payload)
    collector._tool_end(
        RuntimeToolEnd(
            call_id="query",
            tool_name="vql",
            is_native=False,
            summary="Read transactions",
            output=payload,
            outcome=outcome,
            duration_ms=1,
            tool_def=tool,
        )
    )
    event = next(e for e in context.emitter.events if e.event == "tool_result")
    frontier = next(
        e for e in context.emitter.events if e.event == "evidence_frontier_updated"
    )
    assert set(event.output["items"]) == {"records"}
    assert event.output["items"]["records"]["row_count"] == 2000
    assert "sources" not in event.output and "observations" not in event.output
    assert "rows" not in event.output["items"]["records"]
    assert tuple(frontier.evidence_records.evidence) == tuple(snapshot.evidence)
    assert frontier.frontier_size == len(snapshot.evidence)
    from vestry.runtime.chat_run_events import ChatRunEventStore
    from vestry.runtime.contracts import EvidenceFrontierUpdatedEvent

    public = ChatRunEventStore._event_payload(frontier)
    assert len(json.dumps(public)) < 1000
    assert "added" not in public and "snapshot" not in public
    delivered = EvidenceFrontierUpdatedEvent.model_validate_json(json.dumps(public))
    assert delivered.frontier == frontier.frontier
    assert delivered.evidence_records is None
    assert any("scope_payload" in item.metadata for item in snapshot.evidence)
    assert run.freeze() == snapshot
    assert len(json.dumps(event.model_dump(mode="json")["output"])) < 5000
    assert json.dumps(payload, sort_keys=True) == canonical_before
    from vestry.runtime.json_types import thaw_json_value

    assert thaw_json_value(collector._tool_results[-1].output) == payload


def test_proposal_card_and_failed_query_keep_their_business_payload():
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tool = make_vql_proposal_tool(
        None, ProposalService(store=InMemoryProposalStore(), executors={})
    )
    card = {
        "proposal_group": {"group_id": "group", "items": [{"title": "Change"}]},
        "answer_token": "proposal:group",
    }
    assert project_tool_event_output(card, tool, has_canonical_output=True) == card
    failure = {"error": True, "summary": "Unknown date field"}
    assert (
        project_tool_event_output(
            failure, result_contract(), has_canonical_output=False
        )
        == failure
    )


@pytest.mark.asyncio
async def test_coding_entry_uses_the_same_manifest_without_copying_source_bundle(
    monkeypatch,
):
    import asyncio

    from tests.support.vql_publication import NativeRuntime
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.orchestrator.tools.analysis_workspace import (
        _event_projection,
        _model_projection,
    )
    from vestry.vql.sdk.ledger_client import query

    service, _ = engine(n=2000)
    runtime = NativeRuntime(service, run_id="bridge-event", session_id="projection")
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        coding = await asyncio.to_thread(
            query,
            {
                "queries": [{"name": "records", "domain": "transaction"}],
                "views": [{"name": "empty", "source": "records", "limit": 0}],
                "outputs": ["records", "empty"],
            },
        )
        assert len(coding["items"]["records"]["rows"]) == 2000
        exported = await runtime.result(coding["items"]["records"]["result_id"])
    finally:
        await bridge.close()
    bundle = runtime.proofs[0].canonical_payload
    original = {
        "status": "succeeded",
        "stdout": {"text": "done"},
        "ledger_results": bridge.results,
    }
    snapshot = runtime.run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    payload = original
    before = json.dumps(payload, sort_keys=True)
    event = _event_projection(payload)
    manifest = event["results"][0]
    table = next(iter(manifest["items"].values()))
    assert table["ref"]
    assert "rows" not in table
    assert "sources" not in manifest and "observations" not in manifest
    assert event["stdout"] == original["stdout"]
    references = [receipt["result"] for receipt in bridge.results]
    assert references == event["results"]
    assert len(json.dumps(references)) < 5000
    assert "ledger_results" not in event
    assert len(bundle["items"]["records"]["rows"]) == 2000
    assert len(snapshot.evidence) > 2000
    assert json.dumps(payload, sort_keys=True) == before

    model = _model_projection(payload)
    compact = model["results"][0]
    assert compact == manifest
    for name, sdk_table in coding["items"].items():
        brief = compact["items"][name]
        assert brief["result_id"] == sdk_table["result_id"]
        assert list(brief["columns"]) == list(sdk_table["columns"])
        assert "fields" not in brief and "rows" not in brief
    assert coding["items"]["empty"]["rows"] == []
    assert coding["items"]["empty"]["columns"]
    assert "items" not in model
    assert "ledger_results" not in model
    assert model["diagnostics"]["stdout"] == original["stdout"]
    program_table = next(iter(coding["items"].values()))
    assert program_table["ref"] == table["ref"]
    assert len(program_table["rows"]) == 2000
    assert (
        _model_projection({"status": "succeeded", "stdout": original["stdout"]})[
            "diagnostics"
        ]["stdout"]
        == original["stdout"]
    )
    assert "preview" not in program_table
    # The last record is beyond the former display prefix. Code sees the same
    # complete set which SQL/evidence owns, without an extra fetch path.
    assert sum(row["amount"].value for row in program_table["rows"]) == 2001000
    selected = [row for row in program_table["rows"] if row["amount"].value > 1999]
    assert len(selected) == 1
    assert selected[0]["amount"].value == 2000
    assert refs.evidence_for_reference(selected[0]["amount"].ref) is not None
    # Only the program-selected stdout enters the model receipt. The original
    # native manifest and complete source graph retain their existing owners.
    assert len(json.dumps(model)) < 32768
    cells = exported["rows"]
    assert len(cells) == 2000
    assert cells[0]["amount"]["value"] == "1"
    for row in cells:
        for cell in row.values():
            assert refs.evidence_for_reference(cell["ref"]) is not None

    from vestry.attribution.anchors import result_anchor, value_anchor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.runtime.loop.execution import _compile_answer_for_delivery

    answer = _compile_answer_for_delivery(
        draft=(
            value_anchor(cells[0]["amount"]["ref"])
            + "\n\n"
            + result_anchor(program_table["ref"])
        ),
        snapshot=snapshot,
        visibility="user",
    )
    assert len(answer.document.blocks[1].rows) == 2000
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings})
        >= 4000
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="bridge-event", source_snapshots=tuple(runtime.proofs)
    )
    assert verified.status == "passed", verified.model_dump_json()
