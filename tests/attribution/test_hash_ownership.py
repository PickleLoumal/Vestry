"""A source owns its seal; local display and quote coordinates need no SHA."""

import hashlib
from decimal import Decimal

import pytest

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributedAnswer,
    AttributionGraphSnapshot,
    TextEvidenceSpan,
)
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.run import AttributionRun, EvidenceIdentityConflict
from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observation_to_evidence,
)
from vestry.attribution.user_evidence import user_quantity_evidence
from vestry.runtime.loop.source_evidence import (
    current_turn_evidence_sources,
    persist_and_ingest_current_turn_evidence,
)


def draft(amount="10"):
    return observation_to_evidence(
        EvidenceObservation(
            source="ledger",
            kind="observation",
            label="Cash",
            display_value=f"HKD {amount}",
            numeric_value=Decimal(amount),
            currency="HKD",
            locator="cash",
        ),
        source_revision="ledger:1",
    )


def test_one_source_seal_is_not_recomputed_per_observation(monkeypatch):
    import vestry.attribution.run as module

    original = module.derived_source_content_hash
    calls = []

    def counted(**values):
        calls.append(values)
        return original(**values)

    monkeypatch.setattr(module, "derived_source_content_hash", counted)
    run = AttributionRun.open(run_id="hash-owner", session_id="session")
    run.ingest_tool_result(
        call_id="call", tool_name="balance", drafts=tuple(draft() for _ in range(20))
    )
    assert len(calls) == 1
    assert len(run.freeze().sources) == 1


def test_old_display_ids_replay_without_weakening_value_conflicts():
    run = AttributionRun.open(run_id="display-ids", session_id="session")
    current = draft()
    assert [p.transform_id for p in current.presentations] == ["pt_0"]
    legacy = current.model_copy(
        update={
            "presentations": tuple(
                p.model_copy(update={"transform_id": "pt_legacy_sha256"})
                for p in current.presentations
            )
        }
    )
    original = run.ingest_tool_result(
        call_id="call", tool_name="balance", drafts=(legacy,)
    )
    restored = AttributionRun.from_snapshot(run.freeze())
    assert (
        restored.ingest_tool_result(
            call_id="call", tool_name="balance", drafts=(current,)
        )
        == original
    )
    assert restored.freeze().evidence[0].presentations == legacy.presentations
    with pytest.raises(EvidenceIdentityConflict):
        restored.ingest_tool_result(
            call_id="call", tool_name="balance", drafts=(draft("20"),)
        )


def test_live_quotes_omit_redundant_digest_and_legacy_quotes_remain_readable():
    run = AttributionRun.open(run_id="quote-owner", session_id="session")
    (handle,) = run.ingest_tool_result(
        call_id="call", tool_name="balance", drafts=(draft(),)
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Cash is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    assert answer.attribution.answer_spans
    assert all(
        "quote_hash" not in span.model_dump(mode="json")
        for span in answer.attribution.answer_spans
    )
    values = {
        "span_id": "span",
        "source_id": "source",
        "source_revision": "rev",
        "start_byte": 0,
        "end_byte": 4,
        "quote": "Cash",
    }
    assert "quote_hash" not in TextEvidenceSpan(**values).model_dump(mode="json")
    old = TextEvidenceSpan(**values, quote_hash="a" * 64)
    assert old.model_dump(mode="json")["quote_hash"] == "a" * 64


def test_user_text_seal_is_shared_with_its_source_payload(monkeypatch):
    original = hashlib.sha256
    query = "I have HKD 100."
    calls = []

    def counted(value):
        calls.append(value)
        return original(value)

    monkeypatch.setattr(hashlib, "sha256", counted)
    (source,) = current_turn_evidence_sources(
        query=query,
        reporting_currency="HKD",
        ledger_id="ledger",
        automation_trigger_evidence=(),
    )
    assert calls.count(query.encode()) == 1
    assert (
        source.content.payload["user-query"]["text_sha256"]
        == source.drafts[0].metadata["source_text_hash"]
    )
    assert (
        source.drafts[0].metadata["source_content_hash"] == source.content.payload_hash
    )
    calls.clear()
    assert user_quantity_evidence("hello") == ()
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"quote": "HKD 1251"}, {"start_byte": 0}])
async def test_source_text_still_rejects_wrong_quote_or_location_without_hash(change):
    run = AttributionRun.open(run_id="text-binding", session_id="session")
    proofs = []

    async def save(snapshot):
        proofs.append(snapshot)
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    sources = current_turn_evidence_sources(
        query="Keep HKD 1,250 available.",
        reporting_currency="HKD",
        ledger_id="ledger",
        automation_trigger_evidence=(),
    )
    await persist_and_ingest_current_turn_evidence(
        attribution_run=run,
        user_id="user",
        ledger_id="ledger",
        sources=sources,
        snapshot_sink=save,
    )
    snapshot = run.freeze()
    handle = run.handle_for_id(snapshot.evidence[0].evidence_id)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Cash is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=snapshot,
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id=run.run_id, source_snapshots=tuple(proofs)
        ).status
        == "passed"
    )
    fields = answer.attribution.model_dump(mode="python", exclude={"graph_hash"})
    fields["evidence_spans"] = tuple(
        span.model_copy(update=change) for span in answer.attribution.evidence_spans
    )
    altered = AttributedAnswer.from_validated_parts(
        document=answer.document,
        attribution=AttributionGraphSnapshot.create(**fields),
    )
    verified = verify_answer_snapshot(
        altered, interaction_id=run.run_id, source_snapshots=tuple(proofs)
    )
    assert verified.status == "failed"
