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

    from vestry.infrastructure.runtime_store.attribution_records import (
        snapshot_frontier,
    )

    snapshot = run.freeze()
    assert snapshot.evidence[0] is item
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
        evidence_records=run.publish_records(),
        frontier=snapshot_frontier(snapshot),
        proof_status="available",
    )
    assert event.evidence_records.evidence[0] is item
    assert "added" not in event.model_dump(mode="json")
    assert calls == [item.evidence_id]


def test_scope_sharing_keeps_complete_json_and_isolates_producer_mutation(monkeypatch):
    from vestry.attribution.contracts import EvidenceDraft

    scope = {"ledger_id": "ledger", "as_of": "2026-10-31", "accounts": ["a"]}
    payload = {
        "query_scope": scope,
        "items": [{"amount": "12.30", "scope_payload": dict(scope)} for _ in range(3)],
    }

    def no_draft_json(*_args, **_kwargs):
        raise AssertionError("materialization must keep typed drafts")

    monkeypatch.setattr(EvidenceDraft, "model_dump", no_draft_json)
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
                        numeric_value=Decimal(row["amount"]),
                        display_value="HK$12.30",
                        unit="currency",
                        currency="HKD",
                        locator=f"items.{i}.amount",
                        metadata={"scope_payload": row["scope_payload"]},
                    )
                    for i, row in enumerate(value["items"])
                ],
            ),
        ),
    )
    assert result.output["evidence"] == []
    scopes = [draft.metadata["scope_payload"] for draft in result.drafts]
    assert all(value is scopes[0] for value in scopes)
    assert scopes[0] == scope
    assert isinstance(scopes[0]["accounts"], list)
    with pytest.raises(TypeError):
        scopes[0]["as_of"] = "2027-01-01"
    with pytest.raises(TypeError):
        scopes[0]["accounts"].append("b")
    payload["query_scope"]["accounts"].append("b")
    assert scopes[0]["accounts"] == ["a"]
    captured = [row["scope_payload"] for row in result.source.payload["items"]]
    assert all(value is captured[0] for value in captured)
    assert captured[0]["accounts"] == ["a"]
    proof = ToolResultSnapshot.from_content(
        interaction_id="run",
        user_id="user",
        session_id="session",
        run_id="run",
        call_id="call",
        arguments={},
        content=result.source,
    )
    assert ToolResultSnapshot.model_validate_json(proof.model_dump_json()) == proof


def test_owned_graph_formats_once_and_raw_decoder_still_validates(monkeypatch):
    from vestry.attribution import financial_evidence
    from vestry.attribution.anchors import value_anchor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.contracts import AttributedAnswer
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.tool_evidence import observation_to_evidence

    draft = observation_to_evidence(
        EvidenceObservation(
            source="ledger",
            kind="observation",
            label="Cash",
            display_value="HK$12.30",
            numeric_value=Decimal("12.30"),
            unit="currency",
            currency="HKD",
            locator="amount",
        ),
        source_revision="revision",
    )
    run = AttributionRun.open(run_id="run", session_id="session")
    (handle,) = run.ingest_tool_result(call_id="call", tool_name="vql", drafts=(draft,))
    calls = []
    original = financial_evidence.evidence_presentation

    def count(item):
        calls.append(item.evidence_id)
        return original(item)

    monkeypatch.setattr(financial_evidence, "evidence_presentation", count)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Cash is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    assert calls == []
    restored = AttributedAnswer.model_validate_json(answer.model_dump_json())
    assert restored == answer
    assert calls == [handle.evidence_id]
    raw = answer.model_dump(mode="json")
    raw["attribution"]["evidence"][0]["quantity"]["canonical_unit"] = "USD"
    with pytest.raises(ValidationError, match="canonical_unit"):
        AttributedAnswer.model_validate_json(json.dumps(raw))
    raw = answer.model_dump(mode="json")
    raw["attribution"]["evidence"][0]["source_span_ids"] = ["missing"]
    with pytest.raises(ValidationError, match="unknown source spans"):
        AttributedAnswer.model_validate_json(json.dumps(raw))


def test_many_tool_notifications_share_immutable_ordinal_windows(monkeypatch):
    from decimal import Decimal as D
    from types import SimpleNamespace as S

    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.event_stream import RunEventEmitter
    from vestry.runtime.loop.execution import _RuntimeEventCollector

    r = AttributionRun.open(run_id="r", session_id="s")
    em = RunEventEmitter(run_id="r", start_sequence=1)
    publisher = _RuntimeEventCollector(
        context=S(
            request=S(run_id="r"),
            emitter=em,
            rollout_response_items=[],
            final_response_identity=None,
        ),
        activity=None,
        attribution_run=r,
        source_snapshot_tasks={},
        mission_planning_gate=None,
        tool_runtime_state=None,
    )
    monkeypatch.setattr(
        r, "freeze", lambda: pytest.fail("live publication rebuilt a closed graph")
    )
    for i in range(12):
        drafts = [
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Amount",
                locator=f"/x/{i}/{j}",
                display_value="10 HKD",
                source_revision=f"rev-{i}",
                quantity=CanonicalQuantity(
                    decimal_value=D(10),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
            )
            for j in range(100)
        ]
        r.ingest_tool_result(call_id=f"call-{i}", tool_name="vql", drafts=drafts)
        publisher._publish_tool_evidence_frontier()
    prefixes = [e.evidence_records.evidence for e in em.events]
    assert [len(prefix) for prefix in prefixes] == list(range(100, 1201, 100))
    assert all(prefix._records is prefixes[-1]._records for prefix in prefixes)
    assert len(prefixes[-1]._records) == 1200
    assert prefixes[0][-1].origin_call_id == "call-0"
    assert prefixes[-1][-1].origin_call_id == "call-11"
    assert all(len(event.model_dump_json()) < 1024 for event in em.events)


def test_failed_ingest_restores_all_indexes_and_keeps_published_ordinals():
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun

    run = AttributionRun.open(run_id="rollback", session_id="session")

    def ingest(name):
        return run.ingest_tool_result(
            call_id=name,
            tool_name="vql",
            drafts=[
                EvidenceDraft(
                    source="ledger",
                    kind="fact",
                    label=name,
                    locator="same-location",
                    display_value=name,
                    source_revision="revision",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal(10),
                        dimension="currency",
                        canonical_unit="HKD",
                        currency="HKD",
                    ),
                    metadata={"source_identity": name},
                )
            ],
        )[0]

    first = ingest("first")
    published = run.publish_records()
    original = run.freeze()
    with (
        pytest.raises(RuntimeError, match="after its transaction commits"),
        run.transaction(),
    ):
        discarded = ingest("discarded")
        run.publish_records()
    assert run.freeze() == original
    assert not run.evidence_for_alias(discarded.alias)
    assert ingest("first") == first
    replacement = ingest("discarded")
    assert replacement == discarded
    assert run.publish_records().evidence[-1].evidence_id == replacement.evidence_id
    assert [item.evidence_id for item in published.evidence] == [first.evidence_id]
