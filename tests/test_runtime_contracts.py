"""Canonical runtime contract tests for typed answer attribution."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AnswerDocument,
    ArtifactRefBlock,
    AttributionIssue,
    CanonicalQuantity,
    EvidenceDraft,
)
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.runtime_store.models import Interaction
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime import (
    AnswerDocumentEvent,
    ArtifactEvent,
    ArtifactPayload,
    AssistantMessageStartedEvent,
    ContextCompactionEvent,
    EvidenceFrontierUpdatedEvent,
    FinancialMissionUpdatedEvent,
    ProvenanceLocator,
    ProvenanceRecord,
    RetrievalItem,
    RunError,
    RunStartedEvent,
    RuntimeStreamEvent,
    TokenUsage,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
    WorkActivityEvent,
)
from vestry.runtime.chat_run_events import ChatRunEventRecord, ChatRunEventStore
from vestry.runtime.contracts import (
    RetrievalEvent,
    RunCompletedEvent,
    RunInterruptedEvent,
    RunOutput,
    VerificationEvent,
    WebSearchActivityDetails,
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
        raw_markdown=f"Cash is {value_anchor(handle.alias, handle.display_value)}.",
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


def test_terminal_wrapper_links_owned_parts_without_rehashing_publication_metadata():
    answer = _answer()
    # v4 keeps stored digests as publication metadata. The terminal wrapper
    # owns cross-document linkage, not another full graph serialization pass.
    graph = answer.attribution.model_copy(update={"graph_hash": "0" * 64})
    output = RunOutput(document=answer.document, attribution=graph)
    assert output.attribution is graph
    assert output.attribution.graph_hash == "0" * 64
    mismatched = graph.model_copy(update={"document_id": "another-document"})
    with pytest.raises(ValidationError, match="document_id differ"):
        RunOutput(document=answer.document, attribution=mismatched)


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
    evidence_id = answer.attribution.evidence[0].evidence_id
    artifact = ArtifactPayload(
        schema_version=2,
        artifact_id="artifact-1",
        kind="chart",
        name="cash-series.json",
        mime="application/json",
        sha256="d4b05b25833e627fcbaf6141e6a2b57575124d9fc6d14e3f82f3baa2fd5297b3",
        byte_length=16,
        content={"kind": "inline", "data": {"series": [1, 2]}},
        source_ids=(source_id,),
        evidence_ids=(evidence_id,),
        derivation_ids=(),
    )

    output = RunOutput(
        document=answer.document,
        attribution=answer.attribution,
        artifacts=(artifact,),
    )
    assert output.artifacts[0].source_ids == (source_id,)
    assert output.artifacts[0].evidence_ids == (evidence_id,)

    with pytest.raises(ValidationError, match="unknown attribution source ids"):
        RunOutput(
            document=answer.document,
            attribution=answer.attribution,
            artifacts=(
                artifact.model_copy(update={"source_ids": ("source-missing",)}),
            ),
        )


def test_inline_artifact_manifest_uses_cross_runtime_canonical_json() -> None:
    artifact = ArtifactPayload(
        schema_version=2,
        artifact_id="artifact-canonical-json",
        kind="json",
        name="canonical.json",
        mime="application/json",
        sha256="baac67e708e9a170d239fe3143e02ca3d270ca481f7f2c81444d3e348b3cbf24",
        byte_length=100,
        content={
            "kind": "inline",
            "data": {
                "float": 1.0,
                "negative_zero": -0.0,
                "small": 1e-7,
                "large": 1e20,
                "𐀀": "astral",
                "": "bmp",
            },
        },
        source_ids=(),
        evidence_ids=(),
        derivation_ids=(),
    )

    assert artifact.byte_length == 100
    with pytest.raises(ValidationError, match="sha256 does not match"):
        ArtifactPayload.model_validate(
            {
                **artifact.model_dump(mode="json"),
                "sha256": "a" * 64,
            }
        )
    with pytest.raises(ValidationError, match="exactly representable as binary64"):
        ArtifactPayload.model_validate(
            {
                **artifact.model_dump(mode="json"),
                "content": {"kind": "inline", "data": 9_007_199_254_740_993},
            }
        )


def test_stored_artifact_uses_the_authenticated_workspace_cell_route() -> None:
    artifact = ArtifactPayload(
        schema_version=2,
        artifact_id="artifact-stored",
        kind="text",
        name="result.txt",
        mime="text/plain",
        sha256="a" * 64,
        byte_length=3,
        content={
            "kind": "stored",
            "href": (
                "/agents/sessions/session-1/analysis-artifacts/"
                "workspace-1/cell-1/artifact-1"
            ),
        },
        source_ids=(),
        evidence_ids=(),
        derivation_ids=(),
    )

    assert artifact.content.kind == "stored"
    with pytest.raises(ValidationError, match="analysis-artifact URL"):
        ArtifactPayload.model_validate(
            {
                **artifact.model_dump(mode="json"),
                "content": {
                    "kind": "stored",
                    "href": (
                        "/agents/sessions/session-1/analysis-artifacts/"
                        "cell-1/artifact-1"
                    ),
                },
            }
        )


def test_terminal_output_requires_every_document_artifact_reference() -> None:
    answer = _answer()
    document = AnswerDocument.create(
        document_id=answer.document.document_id,
        revision=answer.document.revision,
        visibility=answer.document.visibility,
        blocks=(
            *answer.document.blocks,
            ArtifactRefBlock(
                block_id="block-missing-artifact",
                artifact_id="artifact-missing",
            ),
        ),
        plain_text=answer.document.plain_text,
    )

    with pytest.raises(ValidationError, match="missing artifact ids"):
        RunOutput(document=document, attribution=answer.attribution)


def test_tool_result_does_not_duplicate_evidence_or_provenance() -> None:
    event = ToolResultEvent(
        run_id="run-runtime",
        sequence=4,
        call_id="call-ledger",
        tool_name="ledger_balance",
        status="success",
        outcome={
            "schema_version": 2,
            "kind": "succeeded",
            "execution_state": "completed",
            "side_effect_state": "none",
            "response_action": "continue",
            "error_code": None,
        },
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


def test_evidence_frontier_version_tracks_durable_state_transition() -> None:
    event = EvidenceFrontierUpdatedEvent(
        run_id="run-runtime",
        sequence=5,
        frontier_version=5,
        frontier_size=1,
        cause_call_id="call-ledger",
        proof_status="pending",
    )

    assert event.added == ()
    assert event.proof_attempts == 0
    with pytest.raises(ValidationError, match="version must equal"):
        EvidenceFrontierUpdatedEvent.model_validate(
            {**event.model_dump(mode="python"), "frontier_version": 4},
            strict=True,
        )


def test_financial_mission_update_is_a_typed_runtime_event() -> None:
    now = datetime(2026, 8, 28, tzinfo=UTC)
    mission_id = uuid4()
    event = FinancialMissionUpdatedEvent(
        run_id="run-runtime",
        sequence=6,
        cause_call_id="call-mission-1",
        mission={
            "mission": {
                "id": str(mission_id),
                "user_id": "user-1",
                "ledger_id": str(uuid4()),
                "origin_session_id": "session-1",
                "objective": "Assess cash safety.",
                "acceptance_clauses": (),
                "outcome_evaluation_plan": {"clause_ids": ()},
                "status": "active",
                "active_ledger_revision": 1,
                "token_budget": None,
                "tokens_used": 0,
                "deadline_at": None,
                "version": 1,
                "completed_at": None,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
            },
            "nodes": (),
            "edges": (),
            "resources": (),
        },
    )

    parsed = TypeAdapter(RuntimeStreamEvent).validate_python(
        event.model_dump(mode="python"),
        strict=True,
    )
    assert isinstance(parsed, FinancialMissionUpdatedEvent)
    assert parsed.mission["mission"]["id"] == str(mission_id)
    assert parsed.cause_call_id == "call-mission-1"


def test_runtime_json_payloads_preserve_whitespace_recursively() -> None:
    output = {
        "stdout": {"text": "  value\n"},
        "manifest": {"replay_steps": [{"code": "\n  x = 1\n"}]},
        "nested": [{"  exact key  ": "\tindented\t"}],
    }
    event = ToolResultEvent(
        run_id="run-whitespace",
        sequence=4,
        call_id="call-whitespace",
        tool_name="analysis_exec",
        status="success",
        outcome={
            "schema_version": 2,
            "kind": "succeeded",
            "execution_state": "completed",
            "side_effect_state": "none",
            "response_action": "continue",
            "error_code": None,
        },
        output=output,
    )
    permission = ToolPermissionResolvedEvent(
        run_id="run-whitespace",
        sequence=5,
        call_id="call-question-whitespace",
        tool_name="ask_user_question",
        decision="allow",
        answers={"  question key  ": "  exact user response\n"},
    )

    event_payload = event.model_dump(mode="json")
    permission_payload = permission.model_dump(mode="json")
    assert event_payload["output"] == output
    assert permission_payload["answers"] == {
        "  question key  ": "  exact user response\n"
    }
    assert (
        TypeAdapter(RuntimeStreamEvent)
        .validate_python(event_payload, strict=True)
        .model_dump(mode="json")["output"]
        == output
    )
    assert (
        TypeAdapter(RuntimeStreamEvent)
        .validate_python(permission_payload, strict=True)
        .model_dump(mode="json")["answers"]
        == permission_payload["answers"]
    )

    with pytest.raises(ValidationError):
        ToolResultEvent(
            run_id="run-non-finite",
            sequence=1,
            call_id="call-non-finite",
            tool_name="analysis_exec",
            status="success",
            output={"value": float("inf")},
        )
    with pytest.raises(TypeError, match="valid JSON number"):
        freeze_json_object({"value": float("nan")})


def test_tool_output_artifact_extraction_rejects_invalid_payloads() -> None:
    from vestry.runtime.loop.execution import _artifact_payloads_from_tool_output

    with pytest.raises(ValidationError):
        _artifact_payloads_from_tool_output(
            {
                "_artifacts": [
                    {
                        "artifact_id": "legacy-artifact",
                        "kind": "text",
                        "mime_type": "text/plain",
                        "data": "legacy",
                    }
                ]
            }
        )

    artifact = {
        "schema_version": 2,
        "artifact_id": "duplicate-artifact",
        "kind": "text",
        "name": "analysis.txt",
        "mime": "text/plain",
        "sha256": "49e9fcfb5617aad332d56d58ffd0c7020d29ec1d0d0a03b7d7c47f268820acf3",
        "byte_length": 5,
        "content": {"kind": "inline", "data": "one"},
        "source_ids": [],
        "evidence_ids": [],
        "derivation_ids": [],
    }
    with pytest.raises(ValueError, match="conflicting artifact payloads"):
        _artifact_payloads_from_tool_output(
            {
                "_artifacts": [
                    artifact,
                    {
                        **artifact,
                        "name": "other.txt",
                    },
                ]
            }
        )


def test_tool_result_outcome_records_execution_without_internal_error() -> None:
    event = ToolResultEvent(
        run_id="run-runtime",
        sequence=5,
        call_id="call-write",
        tool_name="write_tool",
        status="error",
        output={"error": True, "error_code": "tool_output_contract_invalid"},
        outcome={
            "schema_version": 2,
            "kind": "output_rejected",
            "execution_state": "completed",
            "side_effect_state": "possible",
            "response_action": "continue_without_result",
            "error_code": "tool_output_contract_invalid",
        },
    )

    payload = event.model_dump(mode="json")
    assert payload["outcome"]["execution_state"] == "completed"
    assert payload["outcome"]["side_effect_state"] == "possible"
    assert "internal_error_type" not in payload["outcome"]

    with pytest.raises(ValidationError, match="must match its typed outcome"):
        ToolResultEvent.model_validate({**payload, "status": "success"})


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

    failed = ContextCompactionEvent(
        run_id="run-runtime",
        sequence=3,
        item_id="context-compaction:run-runtime:cw_1",
        status="failed",
    )
    assert failed.status == "failed"
    assert isinstance(
        TypeAdapter(RuntimeStreamEvent).validate_json(
            json.dumps(failed.model_dump(mode="json")),
            strict=True,
        ),
        ContextCompactionEvent,
    )

    search = WorkActivityEvent(
        run_id="run-runtime",
        sequence=4,
        item_id="work:run-runtime:web-search:abc123",
        activity_key="web_search",
        status="completed",
        details={
            "action": "search",
            "query": "Hong Kong market outlook",
            "sources": [{"url": "https://example.com/market", "title": "Market"}],
        },
    )
    search_round_trip = TypeAdapter(RuntimeStreamEvent).validate_json(
        json.dumps(search.model_dump(mode="json")),
        strict=True,
    )
    assert isinstance(search_round_trip, WorkActivityEvent)
    assert isinstance(search_round_trip.details, WebSearchActivityDetails)
    assert search_round_trip.details.sources[0].url == "https://example.com/market"

    with pytest.raises(ValidationError):
        WorkActivityEvent(
            run_id="run-runtime",
            sequence=5,
            item_id="work:run-runtime:web-search:missing-details",
            activity_key="web_search",
            status="started",
        )

    with pytest.raises(ValidationError):
        WorkActivityEvent(
            run_id="run-runtime",
            sequence=6,
            item_id="work:run-runtime:preparing:wrong-details",
            activity_key="preparing",
            status="completed",
            details={"action": "other"},
        )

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
        outcome={
            "schema_version": 2,
            "kind": "succeeded",
            "execution_state": "completed",
            "side_effect_state": "none",
            "response_action": "continue",
            "error_code": None,
        },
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
        final_response_identity={
            "response_id": None,
            "item_id": "message-final",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )
    artifact_event = ArtifactEvent(
        run_id="run-runtime",
        sequence=6,
        artifact=ArtifactPayload(
            schema_version=2,
            artifact_id="artifact-1",
            kind="table",
            name="rows.json",
            mime="application/json",
            sha256="1633902c6cbba5e7770dbed172df754a25078bb76efe1f23474edc87f1a47655",
            byte_length=11,
            content={"kind": "inline", "data": {"rows": []}},
            source_ids=(answer.attribution.sources[0].source_id,),
            evidence_ids=(answer.attribution.evidence[0].evidence_id,),
            derivation_ids=(),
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


def test_answer_document_requires_a_complete_final_response_identity() -> None:
    answer = _answer()
    payload = {
        "run_id": "run-runtime",
        "sequence": 5,
        "document": answer.document,
        "attribution": answer.attribution,
    }

    with pytest.raises(ValidationError):
        AnswerDocumentEvent.model_validate(payload, strict=True)

    with pytest.raises(ValidationError):
        AnswerDocumentEvent.model_validate(
            {
                **payload,
                "final_response_identity": {
                    "response_id": None,
                    "item_id": "message-final",
                    "output_index": 0,
                    "provider_turn": 0,
                    "phase": None,
                },
            },
            strict=True,
        )


@pytest.mark.parametrize(
    ("event_name", "extra"),
    (
        (
            "assistant_message_started",
            {"item_id": "message-1", "output_index": 0},
        ),
        (
            "assistant_message_delta",
            {"item_id": "message-1", "output_index": 0, "delta": "hello"},
        ),
        (
            "assistant_message",
            {"item_id": "message-1", "output_index": 0, "text": "hello"},
        ),
    ),
)
@pytest.mark.parametrize("invalid_phase", ("analysis",))
def test_public_assistant_events_require_an_explicit_supported_phase(
    event_name: str,
    extra: dict[str, object],
    invalid_phase: object,
) -> None:
    adapter = TypeAdapter(RuntimeStreamEvent)
    base_payload = {
        "event": event_name,
        "run_id": "run-public-phase",
        "sequence": 1,
        **extra,
    }

    with pytest.raises(ValidationError):
        adapter.validate_json(json.dumps(base_payload), strict=True)

    with pytest.raises(ValidationError):
        adapter.validate_json(
            json.dumps({**base_payload, "phase": invalid_phase}),
            strict=True,
        )


@pytest.mark.parametrize("phase", ("commentary", "final_answer"))
def test_public_assistant_events_accept_each_supported_phase(phase: str) -> None:
    event = TypeAdapter(RuntimeStreamEvent).validate_python(
        {
            "event": "assistant_message_started",
            "run_id": "run-public-phase",
            "sequence": 1,
            "item_id": "message-1",
            "phase": phase,
            "output_index": 0,
        },
        strict=True,
    )

    assert isinstance(event, AssistantMessageStartedEvent)
    assert event.phase == phase


@pytest.mark.parametrize("phase", (None, "commentary", "final_answer"))
def test_private_assistant_item_can_retract_without_exposing_its_text(phase) -> None:
    event = TypeAdapter(RuntimeStreamEvent).validate_python(
        {
            "event": "assistant_message",
            "run_id": "run-private-retraction",
            "sequence": 2,
            "item_id": "message-private",
            "phase": phase,
            "status": "retracted",
            "text": "",
        },
        strict=True,
    )
    assert event.text == ""
    assert event.status == "retracted"


@pytest.mark.parametrize("text", ("", " \n\t"))
def test_completed_assistant_item_still_requires_visible_text(text) -> None:
    with pytest.raises(ValidationError, match="non-whitespace"):
        TypeAdapter(RuntimeStreamEvent).validate_python(
            {
                "event": "assistant_message",
                "run_id": "run-empty-completion",
                "sequence": 2,
                "item_id": "message-empty",
                "phase": "final_answer",
                "status": "completed",
                "text": text,
            },
            strict=True,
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

    with pytest.raises(ValidationError):
        VerificationEvent(
            run_id="run-runtime",
            sequence=8,
            status="passed",
            summary="Invalid hash",
            graph_hash="z" * 64,
            checked_claim_count=0,
            checked_mention_count=0,
            checked_formula_count=0,
        )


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
        checked_citation_group_count=2,
    )

    round_trip = TypeAdapter(RuntimeStreamEvent).validate_python(
        event.model_dump(mode="json"),
        strict=True,
    )

    assert isinstance(round_trip, VerificationEvent)
    assert round_trip.issues == event.issues
    assert round_trip.checked_citation_group_count == 2


def test_run_completed_event_carries_the_same_typed_snapshot() -> None:
    answer = _answer()
    event = RunCompletedEvent(
        run_id="run-runtime",
        sequence=8,
        output=RunOutput(document=answer.document, attribution=answer.attribution),
        final_response_identity={
            "response_id": None,
            "item_id": "message-final",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )
    round_trip = TypeAdapter(RuntimeStreamEvent).validate_json(
        json.dumps(event.model_dump(mode="json")),
        strict=True,
    )

    assert isinstance(round_trip, RunCompletedEvent)
    assert round_trip.output.attribution.graph_hash == answer.attribution.graph_hash
    assert round_trip.final_response_identity == event.final_response_identity


def test_permission_resolution_round_trips_canonical_skipped_answers() -> None:
    event = ToolPermissionResolvedEvent(
        run_id="run-question",
        sequence=2,
        call_id="call-question",
        tool_name="ask_user_question",
        decision="allow",
        answers={"question-1": "__vestry_skipped__"},
    )

    round_trip = TypeAdapter(RuntimeStreamEvent).validate_json(
        json.dumps(event.model_dump(mode="json")),
        strict=True,
    )

    assert round_trip == event
    assert round_trip.answers == {"question-1": "__vestry_skipped__"}


@pytest.mark.asyncio
async def test_completed_interaction_recovery_rehydrates_jsonb_tuple_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = _answer()
    run_id = "run-recovery"
    session_id = "session-recovery"
    created_at = datetime(2026, 7, 29, tzinfo=UTC)
    started = RunStartedEvent(
        run_id=run_id,
        sequence=0,
        input="Recover this persisted answer.",
    )
    frontier = EvidenceFrontierUpdatedEvent(
        run_id=run_id,
        sequence=1,
        frontier_version=1,
        frontier_size=0,
        cause_call_id="query",
        proof_status="available",
    )
    artifact = ArtifactPayload(
        schema_version=2,
        artifact_id="artifact-recovery",
        kind="json",
        name="recovery.json",
        mime="application/json",
        sha256="1633902c6cbba5e7770dbed172df754a25078bb76efe1f23474edc87f1a47655",
        byte_length=11,
        content={"kind": "inline", "data": {"rows": []}},
        source_ids=(answer.attribution.sources[0].source_id,),
        evidence_ids=(answer.attribution.evidence[0].evidence_id,),
        derivation_ids=(),
    )
    completed = RunCompletedEvent(
        run_id=run_id,
        sequence=2,
        output=RunOutput(
            document=answer.document,
            attribution=answer.attribution,
            artifacts=(artifact,),
        ),
        final_response_identity={
            "response_id": None,
            "item_id": f"{run_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )
    records = [
        ChatRunEventRecord(
            global_seq=index + 1,
            run_id=run_id,
            session_id=session_id,
            user_id="user-recovery",
            seq=index,
            item_kind="emitted_event",
            event=event.model_dump(mode="json"),
            created_at=created_at,
        )
        for index, event in enumerate((started, frontier, completed))
    ]

    class Connection:
        async def fetchval(self, *_args: object) -> bool:
            return True

        async def fetchrow(self, *_args: object) -> None:
            return None

    connection = Connection()
    memory = RuntimeStore(
        default_user_id="user-recovery",
    )
    stored: Interaction | None = None

    @asynccontextmanager
    async def use_connection() -> AsyncIterator[Connection]:
        yield connection

    async def list_events(
        _store: ChatRunEventStore,
        **_kwargs: object,
    ) -> list[ChatRunEventRecord]:
        return records

    async def store_interaction(
        interaction: Interaction,
        **_kwargs: object,
    ) -> None:
        nonlocal stored
        stored = interaction

    async def get_interaction(**_kwargs: object) -> Interaction:
        assert stored is not None
        return stored

    monkeypatch.setattr(memory, "_connection", use_connection)
    monkeypatch.setattr(ChatRunEventStore, "list_events", list_events)
    monkeypatch.setattr(memory, "_store_to_conversations", store_interaction)
    monkeypatch.setattr(memory, "get_interaction", get_interaction)

    recovered = await memory.recover_completed_interaction_from_events(
        session_id=session_id,
        interaction_id=run_id,
        user_id="user-recovery",
    )

    assert recovered.query == "Recover this persisted answer."
    assert recovered.document == answer.document
    assert recovered.attribution == answer.attribution
    assert [step["event"] for step in recovered.thinking_steps] == [
        "run_started",
        "run_completed",
    ]
    assert records[1].event == frontier.model_dump(mode="json")
    assert recovered.interaction_metadata is not None
    assert recovered.interaction_metadata["artifacts"] == [
        artifact.model_dump(mode="json")
    ]


def test_run_interrupted_event_carries_usage_consumed_before_interrupt() -> None:
    event = RunInterruptedEvent(
        run_id="run-interrupted",
        sequence=3,
        reason="interrupted",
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

    assert isinstance(round_trip, RunInterruptedEvent)
    assert round_trip.usage is not None
    assert round_trip.usage.cached_input_tokens == 80
    assert round_trip.provider_model == "glm-5.2"
