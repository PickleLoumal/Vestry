"""Execution proof is shared by values without losing replay/tamper checks."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from vestry.attribution.contracts import AttributionRunSnapshot, EvidenceDraft
from vestry.attribution.identity import evidence_content_fingerprint, source_record_id
from vestry.attribution.run import AttributionRun, EvidenceIdentityConflict
from vestry.runtime.loop.model_loop import _semantic_frontier_value


def drafts(receipt):
    return tuple(
        EvidenceDraft(
            source="calc",
            kind="fact",
            label=f"result {i}",
            display_value=str(i),
            source_revision="receipt-v1",
            locator=f"values.{i}.value",
            metadata={
                "provenance_kind": "execution_receipt",
                "execution_receipt": receipt,
            },
        )
        for i in range(3)
    )


def test_values_share_one_authenticated_execution_source_and_retry_checks_it():
    receipt = {"command": "same program", "execution_id": "execution-a"}
    run = AttributionRun.open(run_id="r", session_id="s")
    run.ingest_tool_result(
        call_id="calc", tool_name="analysis_exec", drafts=drafts(receipt)
    )
    snapshot = run.freeze()
    assert len(snapshot.sources) == 1
    assert snapshot.sources[0].metadata["execution_receipt"] == receipt
    assert all("execution_receipt" not in item.metadata for item in snapshot.evidence)
    assert {span.source_id for span in snapshot.evidence_spans} == {
        snapshot.sources[0].source_id
    }
    assert (
        AttributionRunSnapshot.model_validate_json(snapshot.model_dump_json())
        == snapshot
    )
    run.ingest_tool_result(
        call_id="calc", tool_name="analysis_exec", drafts=drafts(receipt)
    )
    assert run.freeze() == snapshot
    with pytest.raises(EvidenceIdentityConflict, match="Execution source"):
        run.ingest_tool_result(
            call_id="calc",
            tool_name="analysis_exec",
            drafts=drafts({**receipt, "command": "changed program"}),
        )
    assert run.freeze() == snapshot
    corrupted = deepcopy(snapshot.model_dump(mode="json"))
    corrupted["sources"][0]["metadata"]["execution_receipt"]["command"] = "tampered"
    with pytest.raises(ValidationError):
        AttributionRunSnapshot.model_validate(corrupted)


def test_progress_identity_uses_shared_receipt_program_not_execution_id():
    def fingerprint(execution_id, command):
        run = AttributionRun.open(run_id="r", session_id="s")
        run.ingest_tool_result(
            call_id="calc",
            tool_name="analysis_exec",
            drafts=drafts({"command": command, "execution_id": execution_id}),
        )
        return _semantic_frontier_value({"ref": "v1", "value": "0"}, run.freeze())

    assert fingerprint("first", "same") == fingerprint("second", "same")
    assert fingerprint("first", "same") != fingerprint("first", "different")


def test_persisted_value_owned_receipt_retry_preserves_its_original_identity():
    receipt = {"command": "old program", "execution_id": "old-execution"}
    run = AttributionRun.open(run_id="r", session_id="s")
    run.ingest_tool_result(
        call_id="calc", tool_name="analysis_exec", drafts=drafts(receipt)
    )
    payload = run.freeze().model_dump(mode="json")
    source = payload["sources"][0]
    source["metadata"].pop("execution_receipt")
    source["source_id"] = source_record_id(source=source)
    for span in payload["evidence_spans"]:
        span["source_id"] = source["source_id"]
    for item in payload["evidence"]:
        item["metadata"]["execution_receipt"] = receipt
        item["fingerprint"] = evidence_content_fingerprint(item)
    import json

    old = AttributionRunSnapshot.model_validate_json(json.dumps(payload))
    resumed = AttributionRun.from_snapshot(old)
    resumed.ingest_tool_result(
        call_id="calc", tool_name="analysis_exec", drafts=drafts(receipt)
    )
    assert resumed.freeze() == old
    with pytest.raises(EvidenceIdentityConflict):
        resumed.ingest_tool_result(
            call_id="calc",
            tool_name="analysis_exec",
            drafts=drafts({**receipt, "command": "different program"}),
        )
    assert resumed.freeze() == old
