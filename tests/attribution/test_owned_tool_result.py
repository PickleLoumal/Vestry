"""One captured source supports materialization and durable independent replay."""

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.attribution import tool_evidence
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence


def test_materialization_and_proof_share_one_source_seal(monkeypatch):
    calls = []
    seal = tool_evidence.canonical_tool_result_hash

    def counted(**kwargs):
        calls.append(kwargs["tool_name"])
        return seal(**kwargs)

    monkeypatch.setattr(tool_evidence, "canonical_tool_result_hash", counted)
    payload = {"row": {"amount": "12.30"}, "evidence": [{"forged": True}]}
    result = materialize_tool_evidence(
        "vql",
        payload,
        ToolEvidenceSpec(
            extractors=(
                lambda value: [
                    EvidenceObservation(
                        source="ledger",
                        kind="observation",
                        label="Amount",
                        numeric_value=Decimal(value["row"]["amount"]),
                        display_value="HK$12.30",
                        unit="currency",
                        currency="HKD",
                        locator="row.amount",
                    )
                ],
            ),
        ),
    )
    proof = ToolResultSnapshot.from_content(
        interaction_id="run",
        user_id="user",
        session_id="session",
        run_id="run",
        call_id="call",
        arguments={},
        content=result.source,
    )
    assert calls == ["vql"]
    assert len(result.drafts) == 1
    assert result.drafts[0].metadata["source_content_hash"] == proof.payload_hash
    assert result.drafts[0].quantity.decimal_value == Decimal("12.30")
    assert "evidence" not in proof.canonical_payload

    # Producer and presentation mutations cannot rewrite the captured source.
    payload["row"]["amount"] = "99.00"
    result.payload["row"]["amount"] = "100.00"
    assert proof.canonical_payload["row"]["amount"] == "12.30"
    restored = ToolResultSnapshot.model_validate_json(proof.model_dump_json())
    assert restored == proof
    stored = proof.model_dump(mode="json")
    stored["payload_hash"] = "0" * 64
    restored = ToolResultSnapshot.model_validate_json(json.dumps(stored))
    assert restored.payload_hash == stored["payload_hash"]
    assert restored.canonical_payload == proof.canonical_payload


def test_repeated_capture_has_no_stale_cross_call_cache():
    payload = {"value": "1"}
    first = tool_evidence.ToolResultContent.capture("vql", payload)
    payload["value"] = "2"
    second = tool_evidence.ToolResultContent.capture("vql", payload)
    assert first.payload == {"value": "1"}
    assert first.payload_hash != second.payload_hash


def test_owned_evidence_is_formatted_once_before_transport(monkeypatch):
    from vestry.attribution import financial_evidence
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_runtime_handlers import _materialize_attributed_output

    payload = {"amount": "12.30"}
    materialized = materialize_tool_evidence(
        "vql",
        payload,
        ToolEvidenceSpec(
            extractors=(
                lambda value: [
                    EvidenceObservation(
                        source="ledger",
                        kind="observation",
                        label="Amount",
                        numeric_value=Decimal(value["amount"]),
                        display_value="HK$12.30",
                        unit="currency",
                        currency="HKD",
                        locator="amount",
                    )
                ],
            ),
        ),
    )
    calls = []
    present = financial_evidence.evidence_presentation

    def counted(item):
        calls.append(item.evidence_id)
        return present(item)

    monkeypatch.setattr(financial_evidence, "evidence_presentation", counted)
    run = AttributionRun.open(run_id="run", session_id="session")
    with monkeypatch.context() as binding:

        def no_snapshot():
            pytest.fail("A tool result must not rebuild the whole-run frontier")

        binding.setattr(run, "freeze", no_snapshot)
        output = _materialize_attributed_output(
            attribution_run=run,
            call_id="call",
            tool_name="vql",
            output=materialized.payload,
            drafts=materialized.drafts,
        )
    item = run.freeze().evidence[0]
    assert calls == [item.evidence_id]
    assert output["evidence"][0]["item"][
        "presentation"
    ] == item.presentation.model_dump(mode="json")
    assert output["evidence"][0]["model_ref"] == "v1"

    from vestry.runtime.loop.execution import _materialized_evidence_from_run

    projected = _materialized_evidence_from_run(run, 0)
    assert projected[0].item is item
    assert projected[0].handle is run.handle_for_id(item.evidence_id)
    assert calls == [item.evidence_id]

    from vestry.runtime.contracts import EvidenceFrontierUpdatedEvent
    from vestry.runtime.loop.event_stream import RunEventEmitter

    emitter = RunEventEmitter(run_id="run")
    event = emitter.emit(
        EvidenceFrontierUpdatedEvent,
        node="agent",
        frontier_version=emitter.next_sequence,
        frontier_size=run.evidence_count,
        cause_call_id="call",
        added=projected,
        proof_status="available",
    )
    assert event.added[0].item is item
    assert calls == [item.evidence_id]
