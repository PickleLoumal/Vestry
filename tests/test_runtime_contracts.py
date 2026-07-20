"""Contract tests for the new LangGraph-first runtime models."""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from pydantic import TypeAdapter, ValidationError

from vestry.runtime import (
    AnswerDeltaEvent,
    AnswerPayload,
    AnalysisTextPart,
    ArtifactEvent,
    ArtifactPayload,
    AssistantMessageDeltaEvent,
    AssistantMessageEvent,
    AssistantMessageStartedEvent,
    EvidencePayload,
    EvidenceRecord,
    PhaseEvent,
    ProvenanceLocator,
    ProvenanceRecord,
    ReasoningDeltaEvent,
    ReasoningEvent,
    RetrievalEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunOutput,
    RunStartedEvent,
    RuntimeStreamEvent,
    TokenUsage,
    ToolCallEvent,
    ToolResultEvent,
    VerificationEvent,
    VerifiedClaim,
    WorkUpdateEvent,
)

EVENT_ADAPTER = TypeAdapter(RuntimeStreamEvent)


def _provenance_record(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "provenance_id": "prov_ledger_1",
        "source_kind": "ledger",
        "title": "Runway snapshot",
        "snippet": "Cash balance divided by monthly burn rate.",
        "locator": {
            "uri": "ledger://analytics/runway",
            "path": "metrics.survival_runway.months",
            "record_key": "survival_runway",
            "start_char": 0,
            "end_char": 24,
        },
        "metadata": {"currency": "HKD"},
    }
    payload.update(overrides)
    return payload


def _evidence_record(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "record_id": "evidence_runway",
        "kind": "metric",
        "label": "Runway",
        "summary": "Current runway is supported by the latest ledger snapshot.",
        "value": {"months": 7.2},
        "confidence": 1.0,
        "provenance_ids": ["prov_ledger_1"],
        "metadata": {"unit": "months"},
    }
    payload.update(overrides)
    return payload


def _artifact_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "artifact_id": "artifact_cashflow_table",
        "kind": "table",
        "title": "Runway Table",
        "mime_type": "application/json",
        "data": {
            "columns": ["month", "net_cash_flow"],
            "rows": [["2026-03", -18200.0]],
        },
        "provenance_ids": ["prov_ledger_1"],
        "metadata": {"renderer": "table"},
    }
    payload.update(overrides)
    return payload


def _verified_claim(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "fact_id": "q_001",
        "label": "Runway",
        "source": "calc",
        "display_value": "7.2 months",
        "numeric_value": 7.2,
        "unit": "months",
        "match_type": "exact",
        "confidence": 1.0,
        "tooltip": "Source: Calc | 7.2 months",
    }
    payload.update(overrides)
    return payload


def test_runtime_stream_event_union_validates_all_public_event_types() -> None:
    raw_events = [
        {
            "event": "run_started",
            "run_id": "run_123",
            "sequence": 0,
            "graph": "finance_advisor",
            "input": "  How healthy is my runway?\n",
            "thread_id": "thread_1",
        },
        {
            "event": "phase",
            "run_id": "run_123",
            "sequence": 1,
            "phase": "planning",
            "status": "started",
            "message": "Analyzing the user request.",
        },
        {
            "event": "retrieval",
            "run_id": "run_123",
            "sequence": 2,
            "source": "memory",
            "query": "runway context",
            "items": [
                {
                    "provenance": _provenance_record(
                        provenance_id="prov_memory_1",
                        source_kind="memory",
                        title="Prior session note",
                    ),
                    "score": 0.82,
                }
            ],
            "duration_ms": 14,
        },
        {
            "event": "work_update",
            "run_id": "run_123",
            "sequence": 3,
            "item_id": "run_123:work:provider-turn:0",
            "provider_turn": 0,
            "state": "working",
            "label_key": "working",
            "related_call_ids": ["call_1"],
            "source": "runtime_policy",
        },
        {
            "event": "tool_call",
            "run_id": "run_123",
            "sequence": 4,
            "call_id": "call_1",
            "tool_name": "quant_deep_scan",
            "item_id": "fc_1",
            "output_index": 1,
            "provider_turn": 0,
            "arguments": {"window_months": 3, "include_forecast": True},
        },
        {
            "event": "tool_result",
            "run_id": "run_123",
            "sequence": 5,
            "call_id": "call_1",
            "tool_name": "quant_deep_scan",
            "item_id": "fc_1",
            "output_index": 1,
            "provider_turn": 0,
            "status": "success",
            "summary": "Computed runway from ledger aggregates.",
            "output": {"runway_months": 7.2},
            "provenance": [_provenance_record()],
            "evidence": [_evidence_record()],
            "artifacts": [_artifact_payload()],
            "duration_ms": 38,
        },
        {
            "event": "verification",
            "run_id": "run_123",
            "sequence": 6,
            "verifier": "guardian",
            "status": "flagged",
            "summary": "One surfaced metric was rounded for readability.",
            "provenance": [_provenance_record()],
            "issues": [
                {
                    "severity": "warning",
                    "message": "Rounded display differs slightly from source precision.",
                    "evidence_id": "evidence_runway",
                }
            ],
            "evidence": [_evidence_record()],
        },
        {
            "event": "assistant_message",
            "run_id": "run_123",
            "sequence": 7,
            "item_id": "run_123:assistant:commentary:1",
            "phase": "commentary",
            "text": "  I'll verify the ledger snapshot first.\n",
        },
        {
            "event": "answer_delta",
            "run_id": "run_123",
            "sequence": 8,
            "delta": "  Runway remains healthy.",
        },
        {
            "event": "artifact",
            "run_id": "run_123",
            "sequence": 9,
            "provenance": [_provenance_record()],
            "artifact": _artifact_payload(artifact_id="artifact_forecast"),
        },
        {
            "event": "run_completed",
            "run_id": "run_123",
            "sequence": 10,
            "output": {
                "answer": {
                    "format": "markdown",
                    "text": "## Runway\n\nRunway remains healthy.",
                },
                "evidence": {
                    "records": [_evidence_record()],
                    "provenance": [_provenance_record()],
                },
                "artifacts": [_artifact_payload()],
                "usage": {
                    "input_tokens": 128,
                    "output_tokens": 42,
                    "reasoning_tokens": 17,
                },
                "duration_ms": 2310,
            },
        },
        {
            "event": "run_failed",
            "run_id": "run_123",
            "sequence": 11,
            "error": {
                "code": "TOOL_TIMEOUT",
                "message": "Timed out while waiting for a downstream tool.",
                "retryable": True,
                "details": {"phase": "tool_execution"},
            },
        },
    ]

    events = [EVENT_ADAPTER.validate_python(payload) for payload in raw_events]

    assert [type(event) for event in events] == [
        RunStartedEvent,
        PhaseEvent,
        RetrievalEvent,
        WorkUpdateEvent,
        ToolCallEvent,
        ToolResultEvent,
        VerificationEvent,
        AssistantMessageEvent,
        AnswerDeltaEvent,
        ArtifactEvent,
        RunCompletedEvent,
        RunFailedEvent,
    ]
    assert events[7].text == "  I'll verify the ledger snapshot first.\n"
    assert events[8].delta == "  Runway remains healthy."
    assert events[0].input == "  How healthy is my runway?\n"
    assert events[5].provenance[0].provenance_id == "prov_ledger_1"
    assert events[6].provenance[0].provenance_id == "prov_ledger_1"
    assert events[9].provenance[0].provenance_id == "prov_ledger_1"
    assert events[4].item_id == events[5].item_id == "fc_1"
    assert events[4].output_index == events[5].output_index == 1
    assert events[4].provider_turn == events[5].provider_turn == 0


def test_run_completed_event_round_trips_terminal_payloads() -> None:
    provenance = ProvenanceRecord.model_validate(_provenance_record())
    evidence = EvidenceRecord.model_validate(_evidence_record())
    artifact = ArtifactPayload.model_validate(_artifact_payload())

    event = RunCompletedEvent(
        run_id="run_123",
        sequence=8,
        output=RunOutput(
            answer=AnswerPayload(
                format="markdown",
                text="## Runway\n\nRunway remains healthy.",
            ),
            parts=[AnalysisTextPart(text="## Runway\n\nRunway remains healthy.")],
            evidence=EvidencePayload(
                records=[evidence],
                provenance=[provenance],
            ),
            artifacts=[artifact],
            usage=TokenUsage(
                input_tokens=128,
                output_tokens=42,
                reasoning_tokens=17,
            ),
            duration_ms=2310,
        ),
    )

    dumped = event.model_dump(mode="json", exclude_none=True)
    assert dumped == {
        "event": "run_completed",
        "run_id": "run_123",
        "sequence": 8,
        "output": {
            "answer": {
                "format": "markdown",
                "text": "## Runway\n\nRunway remains healthy.",
                "visibility": "user",
            },
            "parts": [
                {
                    "type": "text",
                    "text": "## Runway\n\nRunway remains healthy.",
                }
            ],
            "evidence": {
                "records": [
                    {
                        "record_id": "evidence_runway",
                        "kind": "metric",
                        "label": "Runway",
                        "summary": "Current runway is supported by the latest ledger snapshot.",
                        "value": {"months": 7.2},
                        "confidence": 1.0,
                        "provenance_ids": ["prov_ledger_1"],
                        "metadata": {"unit": "months"},
                    }
                ],
                "provenance": [
                    {
                        "provenance_id": "prov_ledger_1",
                        "source_kind": "ledger",
                        "title": "Runway snapshot",
                        "snippet": "Cash balance divided by monthly burn rate.",
                        "locator": {
                            "uri": "ledger://analytics/runway",
                            "path": "metrics.survival_runway.months",
                            "record_key": "survival_runway",
                            "start_char": 0,
                            "end_char": 24,
                        },
                        "metadata": {"currency": "HKD"},
                    }
                ],
            },
            "artifacts": [
                {
                    "artifact_id": "artifact_cashflow_table",
                    "kind": "table",
                    "title": "Runway Table",
                    "mime_type": "application/json",
                    "data": {
                        "columns": ["month", "net_cash_flow"],
                        "rows": [["2026-03", -18200.0]],
                    },
                    "provenance_ids": ["prov_ledger_1"],
                    "metadata": {"renderer": "table"},
                }
            ],
            "usage": {
                "input_tokens": 128,
                "cached_input_tokens": 0,
                "output_tokens": 42,
                "reasoning_tokens": 17,
            },
            "duration_ms": 2310,
        },
    }

    round_tripped = EVENT_ADAPTER.validate_json(event.model_dump_json())
    assert isinstance(round_tripped, RunCompletedEvent)
    assert round_tripped.output.evidence.records[0].provenance_ids == ("prov_ledger_1",)


def test_runtime_dtos_are_frozen_and_tuple_backed() -> None:
    provenance = ProvenanceRecord.model_validate(_provenance_record())
    evidence = EvidenceRecord.model_validate(_evidence_record())
    artifact = ArtifactPayload.model_validate(_artifact_payload())
    claim = VerifiedClaim.model_validate(_verified_claim())

    payload = EvidencePayload(
        records=[evidence],
        provenance=[provenance],
    )
    tool_result = ToolResultEvent(
        run_id="run_123",
        sequence=4,
        call_id="call_1",
        tool_name="quant_deep_scan",
        status="success",
        summary="Computed runway from ledger aggregates.",
        provenance=[provenance],
        evidence=[evidence],
        artifacts=[artifact],
    )
    verification = VerificationEvent(
        run_id="run_123",
        sequence=5,
        verifier="guardian",
        status="passed",
        summary="Evidence links are intact.",
        provenance=[provenance],
        claims=[claim],
        evidence=[evidence],
        issues=[],
    )
    output = RunOutput(
        answer=AnswerPayload(format="markdown", text="Answer"),
        evidence=payload,
        artifacts=[artifact],
        duration_ms=10,
    )

    assert isinstance(payload.records, tuple)
    assert isinstance(payload.provenance, tuple)
    assert isinstance(evidence.provenance_ids, tuple)
    assert isinstance(artifact.provenance_ids, tuple)
    assert isinstance(tool_result.provenance, tuple)
    assert isinstance(tool_result.evidence, tuple)
    assert isinstance(tool_result.artifacts, tuple)
    assert isinstance(verification.provenance, tuple)
    assert isinstance(verification.claims, tuple)
    assert isinstance(verification.evidence, tuple)
    assert isinstance(verification.issues, tuple)
    assert isinstance(output.artifacts, tuple)

    with pytest.raises((ValidationError, TypeError)):
        output.duration_ms = 99

    with pytest.raises(AttributeError):
        payload.records.append(evidence)
    with pytest.raises(AttributeError):
        evidence.provenance_ids.append("prov_other")
    with pytest.raises(AttributeError):
        tool_result.evidence.append(evidence)
    with pytest.raises(AttributeError):
        verification.claims.append(claim)
    with pytest.raises(AttributeError):
        verification.issues.append(
            {"severity": "warning", "message": "late mutation"}
        )
    with pytest.raises(AttributeError):
        output.artifacts.append(artifact)


def test_json_payload_fields_are_deeply_immutable_and_serialize_cleanly() -> None:
    run_started = RunStartedEvent(
        run_id="run_123",
        sequence=0,
        graph="finance_advisor",
        input="  replay this exactly\n",
        metadata={
            "trace": {"step": 1, "tags": ["planning", "memory"]},
            "durations": [12, 18],
        },
    )
    tool_call = ToolCallEvent(
        run_id="run_123",
        sequence=1,
        call_id="call_1",
        tool_name="quant_deep_scan",
        arguments={
            "filters": {"tickers": ["AAPL", "MSFT"]},
            "windows": [3, 6],
        },
    )
    artifact = ArtifactPayload.model_validate(
        _artifact_payload(
            data={
                "rows": [["2026-03", -18200.0]],
                "meta": {"units": ["HKD"]},
            },
            metadata={"renderers": ["table"]},
        )
    )
    error = RunError(
        message="Tool execution failed.",
        details={"phase": {"name": "tool_execution"}, "attempts": [1, 2]},
    )

    assert isinstance(run_started.metadata, Mapping)
    assert isinstance(run_started.metadata["trace"], Mapping)
    assert isinstance(run_started.metadata["trace"]["tags"], tuple)
    assert isinstance(run_started.metadata["durations"], tuple)
    assert isinstance(tool_call.arguments, Mapping)
    assert isinstance(tool_call.arguments["filters"], Mapping)
    assert isinstance(tool_call.arguments["filters"]["tickers"], tuple)
    assert isinstance(tool_call.arguments["windows"], tuple)
    assert isinstance(artifact.data, Mapping)
    assert isinstance(artifact.data["rows"], tuple)
    assert isinstance(artifact.data["meta"], Mapping)
    assert isinstance(artifact.data["meta"]["units"], tuple)
    assert isinstance(artifact.metadata, Mapping)
    assert isinstance(artifact.metadata["renderers"], tuple)
    assert isinstance(error.details, Mapping)
    assert isinstance(error.details["phase"], Mapping)
    assert isinstance(error.details["attempts"], tuple)

    with pytest.raises(TypeError):
        run_started.metadata["trace"] = {}
    with pytest.raises(TypeError):
        tool_call.arguments["filters"]["mode"] = "strict"
    with pytest.raises(AttributeError):
        artifact.data["rows"].append(("2026-04", -18100.0))
    with pytest.raises(AttributeError):
        artifact.metadata["renderers"].append("chart")
    with pytest.raises(TypeError):
        error.details["phase"]["name"] = "other"

    assert run_started.model_dump(mode="json")["metadata"] == {
        "trace": {"step": 1, "tags": ["planning", "memory"]},
        "durations": [12, 18],
    }
    assert tool_call.model_dump(mode="json")["arguments"] == {
        "filters": {"tickers": ["AAPL", "MSFT"]},
        "windows": [3, 6],
    }
    assert artifact.model_dump(mode="json")["data"] == {
        "rows": [["2026-03", -18200.0]],
        "meta": {"units": ["HKD"]},
    }
    assert error.model_dump(mode="json")["details"] == {
        "phase": {"name": "tool_execution"},
        "attempts": [1, 2],
    }


def test_run_started_event_preserves_input_whitespace_for_replay() -> None:
    event = RunStartedEvent(
        run_id="run_123",
        sequence=0,
        graph="  finance_advisor  ",
        input="  replay this exactly\n",
        thread_id="thread_1",
    )

    assert event.graph == "finance_advisor"
    assert event.input == "  replay this exactly\n"
    assert event.model_dump(mode="json")["input"] == "  replay this exactly\n"

    with pytest.raises(ValidationError):
        RunStartedEvent(
            run_id="run_123",
            sequence=0,
            graph="finance_advisor",
            input=" \n\t  ",
        )


def test_answer_delta_preserves_whitespace_and_rejects_non_strict_sequence() -> None:
    event = AnswerDeltaEvent(
        run_id="  run_123  ",
        sequence=6,
        node="  synthesizer  ",
        delta="  Runway remains healthy.  ",
    )

    assert event.run_id == "run_123"
    assert event.node == "synthesizer"
    assert event.delta == "  Runway remains healthy.  "
    assert event.model_dump(mode="json")["delta"] == "  Runway remains healthy.  "
    assert event.model_dump(mode="json")["visibility"] == "user"

    transient = AnswerDeltaEvent(
        run_id="run_123",
        sequence=7,
        delta="Please review and approve the pending request before we continue.",
        visibility="transient",
    )
    assert transient.visibility == "transient"

    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_python(
            {
                "event": "answer_delta",
                "run_id": "run_123",
                "sequence": "6",
                "delta": "bad strictness",
            }
        )


def test_assistant_message_only_accepts_nonblank_commentary_items() -> None:
    started = AssistantMessageStartedEvent(
        run_id="run_123",
        sequence=4,
        item_id="msg_commentary",
        phase="commentary",
        output_index=2,
    )
    delta = AssistantMessageDeltaEvent(
        run_id="run_123",
        sequence=5,
        item_id="msg_commentary",
        phase="commentary",
        output_index=2,
        delta="I'll inspect ",
    )
    event = AssistantMessageEvent(
        run_id="run_123",
        sequence=6,
        item_id="msg_commentary",
        phase="commentary",
        text="I'll inspect the ledger first.",
        output_index=2,
    )

    assert started.event == "assistant_message_started"
    assert delta.delta == "I'll inspect "
    assert event.phase == "commentary"
    assert event.output_index == 2
    assert EVENT_ADAPTER.validate_python(started.model_dump()) == started
    assert EVENT_ADAPTER.validate_python(delta.model_dump()) == delta
    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_python(
            {
                "event": "assistant_message",
                "run_id": "run_123",
                "sequence": 7,
                "item_id": "unsafe_final",
                "phase": "final_answer",
                "text": "This must go through verification.",
            }
        )
    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_python(
            {
                "event": "assistant_message",
                "run_id": "run_123",
                "sequence": 7,
                "item_id": "blank_phase",
                "phase": "",
                "text": "Invalid phase.",
            }
        )
    for item_id, text in (("", "Valid text."), ("valid_item", "   \n")):
        with pytest.raises(ValidationError):
            EVENT_ADAPTER.validate_python(
                {
                    "event": "assistant_message",
                    "run_id": "run_123",
                    "sequence": 7,
                    "item_id": item_id,
                    "phase": "commentary",
                    "text": text,
                }
            )


def test_tool_execution_group_is_linked_on_call_and_result() -> None:
    from vestry.runtime import ToolCallEvent, ToolExecutionGroup, ToolResultEvent

    group = ToolExecutionGroup(
        id="tool-group:call_balance",
        mode="parallel",
        index=0,
        size=2,
    )
    call = ToolCallEvent(
        run_id="run_parallel",
        sequence=1,
        call_id="call_balance",
        tool_name="quant_get_balance",
        execution_group=group,
    )
    result = ToolResultEvent(
        run_id="run_parallel",
        sequence=4,
        call_id="call_balance",
        tool_name="quant_get_balance",
        status="success",
        execution_group=group,
    )

    assert call.execution_group == result.execution_group
    assert call.model_dump(mode="json")["execution_group"] == {
        "id": "tool-group:call_balance",
        "mode": "parallel",
        "index": 0,
        "size": 2,
    }

    with pytest.raises(ValueError, match="smaller than size"):
        ToolExecutionGroup(
            id="tool-group:invalid",
            mode="parallel",
            index=2,
            size=2,
        )


def test_tool_display_contract_preserves_skill_semantics() -> None:
    event = ToolCallEvent(
        run_id="run_skill",
        sequence=1,
        call_id="call_skill",
        tool_name="Skill",
        display={
            "schema_version": 2,
            "user_facing_name": "Travel budget & affordability",
            "group": "skills",
            "capability_kind": "skill",
            "interaction_kind": "none",
            "activity_surface": "work",
            "result_surface": "work",
            "collapse_kind": "skill",
            "result_kind": "document",
            "state": "success",
        },
    )

    assert event.display is not None
    assert event.display.capability_kind == "skill"
    assert event.display.interaction_kind == "none"
    assert event.display.collapse_kind == "skill"
    assert event.model_dump(mode="json")["display"]["capability_kind"] == "skill"
    assert event.model_dump(mode="json")["display"]["collapse_kind"] == "skill"

    with pytest.raises(ValidationError):
        ToolCallEvent(
            run_id="run_invalid_semantics",
            sequence=1,
            call_id="call_invalid",
            tool_name="mystery",
            display={
                "user_facing_name": "Mystery",
                "group": "custom",
                "schema_version": 2,
                "capability_kind": "guessed-from-label",
                "interaction_kind": "none",
                "activity_surface": "work",
                "result_surface": "work",
                "state": "running",
            },
        )


def test_provenance_locator_and_evidence_validation_reject_invalid_values() -> None:
    with pytest.raises(ValidationError):
        ProvenanceLocator(
            uri="ledger://analytics/runway",
            start_char=24,
            end_char=12,
        )

    with pytest.raises(ValidationError):
        EvidenceRecord(
            record_id="evidence_runway",
            kind="metric",
            label="Runway",
            summary="Invalid confidence should fail.",
            confidence=1.5,
        )

    with pytest.raises(ValidationError):
        ArtifactPayload(
            artifact_id="artifact_cashflow_table",
            kind="table",
            mime_type="application/json",
            data={"columns": []},
            unexpected="nope",
        )


def test_terminal_payload_rejects_unknown_provenance_references() -> None:
    provenance = ProvenanceRecord.model_validate(_provenance_record())

    with pytest.raises(ValidationError):
        RunOutput(
            answer=AnswerPayload(format="markdown", text="Answer"),
            evidence=EvidencePayload(
                records=[
                    EvidenceRecord.model_validate(
                        _evidence_record(provenance_ids=["prov_missing"])
                    )
                ],
                provenance=[provenance],
            ),
        )

    with pytest.raises(ValidationError):
        RunOutput(
            answer=AnswerPayload(format="markdown", text="Answer"),
            evidence=EvidencePayload(provenance=[provenance]),
            artifacts=[
                ArtifactPayload.model_validate(
                    _artifact_payload(provenance_ids=["prov_missing"])
                )
            ],
        )


def test_terminal_payload_rejects_duplicate_evidence_ids() -> None:
    provenance = ProvenanceRecord.model_validate(_provenance_record())

    with pytest.raises(ValidationError):
        EvidencePayload(
            records=[
                EvidenceRecord.model_validate(_evidence_record(record_id="evidence_dup")),
                EvidenceRecord.model_validate(_evidence_record(record_id="evidence_dup")),
            ],
            provenance=[provenance],
        )


def test_stream_events_validate_in_stream_provenance_references() -> None:
    provenance = ProvenanceRecord.model_validate(_provenance_record())
    evidence = EvidenceRecord.model_validate(_evidence_record())
    artifact = ArtifactPayload.model_validate(_artifact_payload())

    tool_result = ToolResultEvent(
        run_id="run_123",
        sequence=4,
        call_id="call_1",
        tool_name="quant_deep_scan",
        status="success",
        summary="Computed runway from ledger aggregates.",
        provenance=[provenance],
        evidence=[evidence],
        artifacts=[artifact],
    )
    assert tool_result.provenance[0].provenance_id == "prov_ledger_1"

    artifact_event = ArtifactEvent(
        run_id="run_123",
        sequence=7,
        provenance=[provenance],
        artifact=artifact,
    )
    assert artifact_event.provenance[0].provenance_id == "prov_ledger_1"

    with pytest.raises(ValidationError):
        ToolResultEvent(
            run_id="run_123",
            sequence=5,
            call_id="call_2",
            tool_name="quant_deep_scan",
            status="success",
            provenance=[provenance],
            evidence=[
                EvidenceRecord.model_validate(
                    _evidence_record(provenance_ids=["prov_missing"])
                )
            ],
        )

    with pytest.raises(ValidationError):
        ArtifactEvent(
            run_id="run_123",
            sequence=8,
            provenance=[provenance],
            artifact=ArtifactPayload.model_validate(
                _artifact_payload(provenance_ids=["prov_missing"])
            ),
        )

    with pytest.raises(ValidationError):
        ToolResultEvent(
            run_id="run_123",
            sequence=9,
            call_id="call_3",
            tool_name="quant_deep_scan",
            status="success",
            provenance=[provenance],
            evidence=[
                EvidenceRecord.model_validate(_evidence_record(record_id="evidence_dup")),
                EvidenceRecord.model_validate(_evidence_record(record_id="evidence_dup")),
            ],
        )


def test_verification_event_validates_evidence_and_issue_links() -> None:
    provenance = ProvenanceRecord.model_validate(_provenance_record())
    evidence = EvidenceRecord.model_validate(_evidence_record())

    event = VerificationEvent(
        run_id="run_123",
        sequence=5,
        verifier="guardian",
        status="flagged",
        summary="One surfaced metric was rounded for readability.",
        provenance=[provenance],
        evidence=[evidence],
        issues=[
            {
                "severity": "warning",
                "message": "Rounded display differs slightly from source precision.",
                "evidence_id": "evidence_runway",
            }
        ],
    )

    assert event.provenance[0].provenance_id == "prov_ledger_1"
    assert event.issues[0].evidence_id == "evidence_runway"


def test_verification_event_rejects_unknown_provenance_and_evidence_links() -> None:
    provenance = ProvenanceRecord.model_validate(_provenance_record())

    with pytest.raises(ValidationError):
        VerificationEvent(
            run_id="run_123",
            sequence=5,
            verifier="guardian",
            status="failed",
            summary="Evidence provenance is incomplete.",
            provenance=[provenance],
            evidence=[
                EvidenceRecord.model_validate(
                    _evidence_record(provenance_ids=["prov_missing"])
                )
            ],
        )

    with pytest.raises(ValidationError):
        VerificationEvent(
            run_id="run_123",
            sequence=6,
            verifier="guardian",
            status="flagged",
            summary="Issue points at missing evidence.",
            provenance=[provenance],
            evidence=[EvidenceRecord.model_validate(_evidence_record())],
            issues=[
                {
                    "severity": "error",
                    "message": "Missing evidence link.",
                    "evidence_id": "evidence_missing",
                }
            ],
        )


def test_answer_payload_preserves_formatting_but_rejects_whitespace_only() -> None:
    payload = AnswerPayload(
        format="markdown",
        text="  ## Runway\n\nRunway remains healthy.\n",
    )
    assert payload.text == "  ## Runway\n\nRunway remains healthy.\n"

    with pytest.raises(ValidationError):
        AnswerPayload(
            format="markdown",
            text=" \n\t  ",
        )


def test_run_failed_event_serializes_error_payload() -> None:
    event = RunFailedEvent(
        run_id="run_123",
        sequence=9,
        error=RunError(
            code="TOOL_TIMEOUT",
            message="Timed out while waiting for a downstream tool.",
            retryable=True,
            details={"phase": "tool_execution"},
        ),
    )

    assert event.model_dump(mode="json", exclude_none=True) == {
        "event": "run_failed",
        "run_id": "run_123",
        "sequence": 9,
        "error": {
            "code": "TOOL_TIMEOUT",
            "message": "Timed out while waiting for a downstream tool.",
            "retryable": True,
            "details": {"phase": "tool_execution"},
        },
    }


# ---------------------------------------------------------------------------
# Reasoning event tests
# ---------------------------------------------------------------------------


def test_reasoning_delta_event_validates_and_round_trips() -> None:
    raw = {
        "event": "reasoning_delta",
        "run_id": "run_123",
        "sequence": 3,
        "node": "synthesis",
        "delta": "Let me think about the runway calculation...",
    }
    event = EVENT_ADAPTER.validate_python(raw)
    assert isinstance(event, ReasoningDeltaEvent)
    assert event.event == "reasoning_delta"
    assert event.delta == "Let me think about the runway calculation..."
    assert event.node == "synthesis"

    dumped = event.model_dump(mode="json", exclude_none=True)
    assert dumped == raw

    round_tripped = EVENT_ADAPTER.validate_json(event.model_dump_json())
    assert isinstance(round_tripped, ReasoningDeltaEvent)
    assert round_tripped.delta == event.delta


def test_reasoning_event_validates_and_round_trips() -> None:
    raw = {
        "event": "reasoning",
        "run_id": "run_123",
        "sequence": 4,
        "node": "synthesis",
        "reasoning_tokens": 128,
    }
    event = EVENT_ADAPTER.validate_python(raw)
    assert isinstance(event, ReasoningEvent)
    assert event.event == "reasoning"
    assert event.reasoning_tokens == 128

    dumped = event.model_dump(mode="json", exclude_none=True)
    assert dumped == raw

    round_tripped = EVENT_ADAPTER.validate_json(event.model_dump_json())
    assert isinstance(round_tripped, ReasoningEvent)
    assert round_tripped.reasoning_tokens == 128


def test_reasoning_event_defaults_reasoning_tokens_to_zero() -> None:
    event = ReasoningEvent(run_id="run_123", sequence=0)
    assert event.reasoning_tokens == 0
    assert event.event == "reasoning"


def test_reasoning_delta_event_preserves_whitespace() -> None:
    event = ReasoningDeltaEvent(
        run_id="run_123",
        sequence=2,
        delta="  step one\n  step two\n",
    )
    assert event.delta == "  step one\n  step two\n"
    assert event.model_dump(mode="json")["delta"] == "  step one\n  step two\n"


def test_reasoning_events_appear_in_union_discriminated_correctly() -> None:
    raw_events = [
        {
            "event": "reasoning_delta",
            "run_id": "run_123",
            "sequence": 0,
            "delta": "Thinking...",
        },
        {
            "event": "reasoning",
            "run_id": "run_123",
            "sequence": 1,
            "reasoning_tokens": 64,
        },
        {
            "event": "answer_delta",
            "run_id": "run_123",
            "sequence": 2,
            "delta": "The answer is 7.2 months.",
        },
    ]
    events = [EVENT_ADAPTER.validate_python(raw) for raw in raw_events]
    assert [type(e) for e in events] == [
        ReasoningDeltaEvent,
        ReasoningEvent,
        AnswerDeltaEvent,
    ]
    assert events[0].delta == "Thinking..."
    assert events[1].reasoning_tokens == 64
    assert events[2].delta == "The answer is 7.2 months."


def test_reasoning_delta_event_accepts_empty_delta() -> None:
    # PreservedText has no min_length — streaming chunks may be empty strings.
    event = ReasoningDeltaEvent(run_id="run_123", sequence=0, delta="")
    assert event.delta == ""


def test_reasoning_event_rejects_negative_reasoning_tokens() -> None:
    with pytest.raises(ValidationError):
        ReasoningEvent(run_id="run_123", sequence=0, reasoning_tokens=-1)


def test_reasoning_events_are_frozen() -> None:
    event = ReasoningDeltaEvent(run_id="run_123", sequence=0, delta="thinking")
    with pytest.raises((ValidationError, TypeError)):
        event.delta = "mutated"  # type: ignore[misc]

    summary = ReasoningEvent(run_id="run_123", sequence=1, reasoning_tokens=32)
    with pytest.raises((ValidationError, TypeError)):
        summary.reasoning_tokens = 99  # type: ignore[misc]
