"""Memory citations share immutable proof capture, without acquiring live authority."""

import json
from types import SimpleNamespace

import pytest

from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.memories.tools import memory_tools
from vestry.orchestrator.tool_contract import ToolResultSnapshotPolicy
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.runtime.loop.execution import _compile_answer_for_delivery


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_read_exposes_one_inline_source_and_preserves_memory_line_contract(newline):
    tool = next(
        t
        for t in memory_tools(
            SimpleNamespace(config=SimpleNamespace(use_memories=True))
        )
        if t.name == "memories_read"
    )
    payload = {
        "path": "knowledge/finance/preferences.md",
        "start_line_number": 9,
        "content": (
            f"The user excludes this service from cuts.  {newline}"
            f"The previous goal status was below target.{newline}"
        ),
        "truncated": False,
    }
    output = materialize_tool_evidence(tool.name, payload, tool.evidence).payload
    proof = ToolResultSnapshot.capture(
        interaction_id="r",
        user_id="u",
        session_id="s",
        run_id="r",
        call_id="read",
        tool_name=tool.name,
        arguments={"path": payload["path"]},
        payload=output,
    )
    assert tool.results.snapshot_policy is ToolResultSnapshotPolicy.REQUIRED
    assert proof.canonical_payload["content"] == payload["content"]
    run = AttributionRun.open(run_id="r", session_id="s")
    handles = run.ingest_tool_result(
        call_id="read",
        tool_name=tool.name,
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(d)) for d in output["evidence"]
        ),
    )
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    item = snapshot.evidence[0]
    assert item.source_authority == "historical_profile" and item.quantity is None
    assert item.literal.lexical_value == payload["content"]
    output["evidence"] = [
        MaterializedToolEvidence(
            model_ref=refs.reference_for_evidence_id(item.evidence_id),
            item=item,
            handle=handles[0],
        ).model_dump(mode="json")
    ]
    projected = tool.results.model_projector(output)
    assert projected["content"].startswith("L9: The user")
    assert projected["source_citation"] == {
        "citation_marker": "[cite:v1]",
        "source_authority": "historical_profile",
    }
    assert "evidence" not in projected
    answer = _compile_answer_for_delivery(
        draft="The saved preference excludes this service from cuts. [cite:v1]",
        snapshot=snapshot,
        visibility="user",
    )
    assert {b.evidence_id for e in answer.attribution.edges for b in e.bindings} == {
        item.evidence_id
    }
    assert not any(
        i.code == "UNKNOWN_EVIDENCE_ALIAS" for i in answer.attribution.issues
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="r", source_snapshots=(proof,)
    )
    assert len(verified.evidence) == 1
    assert verified.evidence[0].status == "passed"
