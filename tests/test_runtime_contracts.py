"""Canonical runtime contract tests for typed answer attribution."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError

from vestry.attribution import (
    AnswerAttributor,
    AttributionRun,
    CanonicalQuantity,
    EvidenceDraft,
)
from vestry.attribution.contracts import AttributionIssue
from vestry.runtime import (
    AnswerDocumentEvent,
    ArtifactEvent,
    ArtifactPayload,
    ProvenanceLocator,
    ProvenanceRecord,
    RetrievalEvent,
    RetrievalItem,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RuntimeStreamEvent,
    TokenUsage,
    ToolResultEvent,
    VerificationEvent,
    WorkActivityEvent,
)
from vestry.runtime.json_types import freeze_json_object


def _answer():
    run = AttributionRun.open(run_id="run-runtime", session_id="session-runtime")
    handle = run.ingest_tool_result(
        call_id="call-ledger",
        tool_name="ledger_balance",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Cash balance",
                display_value="HKD 10,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10000.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    entity_scope="cash",
                    temporal_scope="as_of:2026-07-20",
                    aggregation="balance",
                ),
                source_revision="ledger:42",
                locator="accounts.cash.balance",
            ),
        ),
    )[0]
    return AnswerAttributor.compile(
        raw_markdown=f"Cash is [value:{handle.alias}].",
        evidence=run.freeze(),
    )


def test_terminal_output_has_one_answer_authority() -> None:
    answer = _answer()
    output = RunOutput(document=answer.document, attribution=answer.attribution)

    payload = output.model_dump(mode="json")

    assert payload["document"]["plain_text"] == "Cash is HKD 10,000.00."
    assert payload["attribution"]["claims"][0]["claim_text"] == (
        "Cash is HKD 10,000.00."
    )
    assert "answer" not in payload
    assert "parts" not in payload
    assert "evidence" not in payload
    assert "verified_claims" not in payload


def test_terminal_output_rejects_legacy_answer_shape() -> None:
    with pytest.raises(ValidationError):
        RunOutput.model_validate(
            {
                "answer": {"format": "markdown", "text": "legacy"},
                "parts": [],
                "evidence": {"records": [], "provenance": []},
            },
            strict=True,
        )


def test_artifacts_link_only_to_attribution_sources() -> None:
    answer = _answer()
    source_id = answer.attribution.sources[0].source_id
    artifact = ArtifactPayload(
        artifact_id="artifact-1",
        kind="chart",
        mime_type="application/json",
        data={"series": [1, 2]},
        source_ids=(source_id,),
    )

    output = RunOutput(
        document=answer.document,
        attribution=answer.attribution,
        artifacts=(artifact,),
    )
    assert output.artifacts[0].source_ids == (source_id,)

    with pytest.raises(ValidationError, match="unknown attribution source ids"):
        RunOutput(
            document=answer.document,
            attribution=answer.attribution,
            artifacts=(
                artifact.model_copy(update={"source_ids": ("source-missing",)}),
            ),
        )


def test_tool_result_does_not_duplicate_evidence_or_provenance() -> None:
    event = ToolResultEvent(
        run_id="run-runtime",
        sequence=4,
        call_id="call-ledger",
        tool_name="ledger_balance",
        status="success",
        output={"handle": "e_deadbeefdeadbeefdead"},
    )
    assert "evidence" not in event.model_dump(mode="json")
    assert "provenance" not in event.model_dump(mode="json")

    with pytest.raises(ValidationError):
        ToolResultEvent.model_validate(
            {
                **event.model_dump(mode="json"),
                "evidence": [],
                "provenance": [],
            },
            strict=True,
        )


def test_retrieval_keeps_pre_attribution_provenance() -> None:
    provenance = ProvenanceRecord(
        provenance_id="retrieval-1",
        source_kind="memory",
        title="Prior preference",
        snippet="Keep six months of cash.",
        locator=ProvenanceLocator(record_key="memory-42"),
    )
    event = RetrievalEvent(
        run_id="run-runtime",
        sequence=1,
        source="memory",
        query="cash preference",
        items=(RetrievalItem(provenance=provenance, score=0.9),),
    )

    assert event.items[0].provenance.provenance_id == "retrieval-1"


def test_work_activity_is_typed_replayable_and_carries_safe_counts() -> None:
    event = WorkActivityEvent(
        run_id="run-runtime",
        sequence=2,
        item_id="work:run-runtime:reviewing-context",
        activity_key="reviewing_context",
        status="completed",
        duration_ms=84,
        metadata={"item_count": 12, "source_count": 3},
    )

    round_trip = TypeAdapter(RuntimeStreamEvent).validate_json(
        json.dumps(event.model_dump(mode="json")),
        strict=True,
    )

    assert isinstance(round_trip, WorkActivityEvent)
    assert round_trip.item_id == event.item_id
    assert round_trip.metadata["item_count"] == 12

    with pytest.raises(ValidationError):
        WorkActivityEvent.model_validate(
            {
                **event.model_dump(mode="json"),
                "activity_key": "loading_secrets",
            },
            strict=True,
        )


def test_runtime_json_contracts_accept_durable_frozen_values() -> None:
    frozen = freeze_json_object({"items": [{"nested": ["value"]}]})

    error = RunError(message="Frozen failure", details=frozen)
    result = ToolResultEvent(
        run_id="run-frozen",
        sequence=0,
        call_id="call-frozen",
        tool_name="frozen_tool",
        status="success",
        output=frozen,
    )

    expected = {"items": [{"nested": ["value"]}]}
    assert error.model_dump(mode="json")["details"] == expected
    assert result.model_dump(mode="json")["output"] == expected


def test_answer_and_artifact_events_are_typed_and_round_trip() -> None:
    answer = _answer()
    answer_event = AnswerDocumentEvent(
        run_id="run-runtime",
        sequence=5,
        document=answer.document,
        attribution=answer.attribution,
    )
    artifact_event = ArtifactEvent(
        run_id="run-runtime",
        sequence=6,
        artifact=ArtifactPayload(
            artifact_id="artifact-1",
            kind="table",
            mime_type="application/json",
            data={"rows": []},
            source_ids=(answer.attribution.sources[0].source_id,),
        ),
    )
    adapter = TypeAdapter(RuntimeStreamEvent)

    assert isinstance(
        adapter.validate_json(
            json.dumps(answer_event.model_dump(mode="json")), strict=True
        ),
        AnswerDocumentEvent,
    )
    assert isinstance(
        adapter.validate_json(
            json.dumps(artifact_event.model_dump(mode="json")), strict=True
        ),
        ArtifactEvent,
    )


def test_verification_event_is_run_level_not_fact_match_metadata() -> None:
    answer = _answer()
    event = VerificationEvent(
        run_id="run-runtime",
        sequence=7,
        status="passed",
        summary="Attribution contract validated",
        graph_hash=answer.attribution.graph_hash,
        checked_claim_count=len(answer.attribution.claims),
        checked_mention_count=1,
        checked_formula_count=0,
    )

    payload = event.model_dump(mode="json")
    assert payload["graph_hash"] == answer.attribution.graph_hash
    assert "claims" not in payload
    assert "match_type" not in payload


def test_verification_event_round_trips_durable_json_issues_in_strict_mode() -> None:
    answer = _answer()
    event = VerificationEvent(
        run_id="run-runtime",
        sequence=7,
        status="flagged",
        summary="Attribution contract has one warning",
        graph_hash=answer.attribution.graph_hash,
        issues=(
            AttributionIssue(
                code="BARE_QUANTITY",
                severity="warning",
                message="A quantity needs explicit support.",
            ),
        ),
        checked_claim_count=len(answer.attribution.claims),
        checked_mention_count=1,
        checked_formula_count=0,
    )

    round_trip = TypeAdapter(RuntimeStreamEvent).validate_python(
        event.model_dump(mode="json"),
        strict=True,
    )

    assert isinstance(round_trip, VerificationEvent)
    assert round_trip.issues == event.issues


def test_run_completed_event_carries_the_same_typed_snapshot() -> None:
    answer = _answer()
    event = RunCompletedEvent(
        run_id="run-runtime",
        sequence=8,
        output=RunOutput(document=answer.document, attribution=answer.attribution),
    )
    round_trip = TypeAdapter(RuntimeStreamEvent).validate_json(
        json.dumps(event.model_dump(mode="json")),
        strict=True,
    )

    assert isinstance(round_trip, RunCompletedEvent)
    assert round_trip.output.attribution.graph_hash == answer.attribution.graph_hash


def test_run_failed_event_carries_usage_consumed_before_the_terminal_error() -> None:
    event = RunFailedEvent(
        run_id="run-failed",
        sequence=3,
        error=RunError(code="TURN_ABORTED", message="Stopped", retryable=True),
        usage=TokenUsage(
            input_tokens=120,
            cached_input_tokens=80,
            output_tokens=40,
            reasoning_tokens=10,
        ),
        provider_model="glm-5.2",
    )

    round_trip = TypeAdapter(RuntimeStreamEvent).validate_json(
        json.dumps(event.model_dump(mode="json")),
        strict=True,
    )

    assert isinstance(round_trip, RunFailedEvent)
    assert round_trip.usage is not None
    assert round_trip.usage.cached_input_tokens == 80
    assert round_trip.provider_model == "glm-5.2"
