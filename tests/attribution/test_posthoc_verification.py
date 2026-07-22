from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_locator import source_record_identifier
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import tool_result_payload_hash
from vestry.infrastructure.rag.memory import MemoryService
from vestry.ledger.payment_obligations import obligation_scope_fingerprint
from vestry.orchestrator.tools.evidence import _attach_evidence


def test_source_record_identifier_prefers_exact_payment_occurrence() -> None:
    assert (
        source_record_identifier(
            {
                "source_id": "sub-spotify",
                "occurrence_key": "subscription:sub-spotify:2026-08-10",
            }
        )
        == "subscription:sub-spotify:2026-08-10"
    )


def _answer(*, as_table: bool = False):
    run = AttributionRun.open(run_id="run-posthoc", session_id="session-posthoc")
    payload = {
        "items": [
            {
                "transaction_id": "txn-april",
                "transaction_date": "2026-04-12",
                "amount": "155.92",
            },
            {
                "transaction_id": "txn-may",
                "transaction_date": "2026-05-18",
                "amount": "1099.80",
            },
        ]
    }
    content_hash = tool_result_payload_hash(
        tool_name="quant_expense_trend",
        payload=payload,
    )
    april, may = run.ingest_tool_result(
        call_id="call-expense-trend",
        tool_name="quant_expense_trend",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="April app expense",
                display_value="HKD 155.92",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("155.92"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-04",
                ),
                source_revision="expense-trend-v1",
                locator="items.0.amount",
                confidence=0.71,
                metadata={
                    "period_start_date": "2026-04-01",
                    "period_end_date": "2026-04-30",
                    "raw_fields": ["App subscriptions"],
                    "transaction_id": "txn-april",
                    "source_content_hash": content_hash,
                    "source_canonicalization_version": "tool-result-json-v1",
                },
            ),
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="May app expense",
                display_value="HKD 1,099.80",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("1099.80"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    temporal_scope="2026-05",
                ),
                source_revision="expense-trend-v1",
                locator="items.1.amount",
                confidence=0.83,
                metadata={
                    "period_start_date": "2026-05-01",
                    "period_end_date": "2026-05-31",
                    "raw_fields": ["App subscriptions"],
                    "transaction_id": "txn-may",
                    "source_content_hash": content_hash,
                    "source_canonicalization_version": "tool-result-json-v1",
                },
            ),
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown=(
            (
                "| Month | Expense |\n| --- | ---: |\n"
                f"| April | [value:{april.alias}] |\n"
                f"| May | [value:{may.alias}] |"
            )
            if as_table
            else f"App expense moved from [value:{april.alias}] to [value:{may.alias}]."
        ),
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-posthoc",
        user_id="user-posthoc",
        session_id="session-posthoc",
        run_id="run-posthoc",
        call_id="call-expense-trend",
        tool_name="quant_expense_trend",
        arguments={},
        payload=payload,
    )
    return answer, snapshot


def test_posthoc_verifies_inline_table_numbers_without_terminal_citations() -> None:
    answer, snapshot = _answer(as_table=True)

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-posthoc",
        source_snapshots=(snapshot,),
    )

    assert answer.attribution.citation_groups == ()
    assert result.status == "passed"
    assert result.checked_citation_count == 0
    assert result.checked_numeric_evidence_count == 2
    assert {item.status for item in result.evidence} == {"passed"}


def test_posthoc_snapshot_verifies_every_cited_number_deterministically() -> None:
    answer, snapshot = _answer()

    first = verify_answer_snapshot(
        answer,
        interaction_id="run-posthoc",
        source_snapshots=(snapshot,),
    )
    second = verify_answer_snapshot(
        answer,
        interaction_id="run-posthoc",
        source_snapshots=(snapshot,),
    )

    assert first == second
    assert first.status == "passed"
    assert first.checked_citation_count == 1
    assert first.checked_numeric_evidence_count == 2
    assert first.generated_confidence == 0.71
    assert first.verified_confidence == 1.0
    assert [item.verified_confidence for item in first.evidence] == [1.0, 1.0]
    assert first.citations[0].verified_confidence == 1.0
    assert first.verification_id.startswith("phv_")


def test_persisted_posthoc_json_restores_immutable_collections() -> None:
    answer, snapshot = _answer()
    result = verify_answer_snapshot(
        answer,
        interaction_id="run-posthoc",
        source_snapshots=(snapshot,),
    )
    payload = json.loads(result.model_dump_json())

    record = MemoryService._posthoc_verification_record_from_row(
        {
            "payload": payload,
            "verified_at": datetime(2026, 7, 21, tzinfo=timezone.utc),
        }
    )

    assert record.result == result
    assert isinstance(record.result.citations, tuple)
    assert isinstance(record.result.evidence, tuple)


def test_posthoc_snapshot_fails_invalid_period_without_mutating_confidence() -> None:
    answer, snapshot = _answer()
    target = answer.attribution.evidence[0]
    invalid = target.model_copy(
        update={
            "metadata": {
                **target.metadata,
                "period_start_date": "2026-04-30",
                "period_end_date": "2026-04-01",
            }
        }
    )
    graph_values = {
        field: getattr(answer.attribution, field)
        for field in type(answer.attribution).model_fields
        if field not in {"schema_version", "graph_hash", "evidence"}
    }
    graph = type(answer.attribution).create(
        **graph_values,
        evidence=(invalid, *answer.attribution.evidence[1:]),
    )
    invalid_answer = type(answer)(document=answer.document, attribution=graph)

    result = verify_answer_snapshot(
        invalid_answer,
        interaction_id="run-posthoc",
        source_snapshots=(snapshot,),
    )

    assert result.status == "failed"
    assert result.generated_confidence == 0.71
    assert result.verified_confidence == 0.0
    failed = next(
        item for item in result.evidence if item.evidence_id == invalid.evidence_id
    )
    assert failed.verified_confidence == 0.0
    assert "PERIOD_RANGE_INVALID" in failed.reason_codes
    assert answer.attribution.evidence[0].confidence == 0.71


def test_posthoc_preserves_generated_confidence_when_proof_is_missing() -> None:
    answer, _snapshot = _answer()

    result = verify_answer_snapshot(answer, interaction_id="run-posthoc")

    assert result.status == "unverifiable"
    assert result.verified_confidence is None
    assert all(item.verified_confidence is None for item in result.evidence)
    assert all(item.generated_confidence is not None for item in result.evidence)


def test_posthoc_fails_when_transaction_record_binding_changes() -> None:
    answer, snapshot = _answer()
    first_span = answer.attribution.evidence_spans[0]
    tampered_span = first_span.model_copy(update={"record_key": "txn-other"})
    graph_values = {
        field: getattr(answer.attribution, field)
        for field in type(answer.attribution).model_fields
        if field not in {"schema_version", "graph_hash", "evidence_spans"}
    }
    graph = type(answer.attribution).create(
        **graph_values,
        evidence_spans=(tampered_span, *answer.attribution.evidence_spans[1:]),
    )

    result = verify_answer_snapshot(
        type(answer)(document=answer.document, attribution=graph),
        interaction_id="run-posthoc",
        source_snapshots=(snapshot,),
    )

    assert result.status == "failed"
    assert "SOURCE_RECORD_KEY_MISMATCH" in result.evidence[0].reason_codes


def test_posthoc_binds_upcoming_amount_to_exact_payment_occurrence() -> None:
    scope_payload = {
        "entity_scope": "ledger:ledger-test",
        "as_of": "2026-07-22",
        "horizon_start": "2026-07-22",
        "horizon_date": "2026-08-21",
        "timezone": "Asia/Hong_Kong",
        "include_overdue": True,
        "source_types": ["subscription"],
    }
    scope_fingerprint = obligation_scope_fingerprint(scope_payload)
    payload = {
        "obligations": [
            {
                "source_type": "subscription",
                "source_id": "sub-spotify",
                "occurrence_key": "subscription:sub-spotify:2026-08-10",
                "name": "Spotify Premium",
                "amount": 19.41,
                "currency": "CNY",
                "due_date": "2026-08-10",
                "account_id": "card-cny",
                "account_name": "HSBC Pulse CNY",
                "status": "upcoming",
                "scope_fingerprint": scope_fingerprint,
                "detail_snapshot": {
                    "source_status": "active",
                    "frequency": "monthly",
                },
            }
        ],
        "summary": [],
        "query_scope": {**scope_payload, "scope_fingerprint": scope_fingerprint},
    }
    attached = _attach_evidence("ledger_upcoming_payments_read", payload)
    draft = EvidenceDraft.model_validate_json(json.dumps(attached["evidence"][0]))
    run = AttributionRun.open(run_id="run-upcoming", session_id="session-upcoming")
    handle = run.ingest_tool_result(
        call_id="call-upcoming",
        tool_name="ledger_upcoming_payments_read",
        drafts=(draft,),
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Spotify is due [value:{handle.alias}].",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-upcoming",
        user_id="user-upcoming",
        session_id="session-upcoming",
        run_id="run-upcoming",
        call_id="call-upcoming",
        tool_name="ledger_upcoming_payments_read",
        arguments={"horizon_days": 30},
        payload=payload,
        ledger_id="ledger-test",
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-upcoming",
        source_snapshots=(snapshot,),
    )

    assert result.status == "passed"
    assert "SOURCE_RECORD_KEY_BOUND" in {
        check.code for check in result.evidence[0].checks
    }
    assert "SOURCE_PAYLOAD_HASH_BOUND" in {
        check.code for check in result.evidence[0].checks
    }
    assert "RAW_FIELDS_RECOMPUTED" in {
        check.code for check in result.evidence[0].checks
    }
    assert "TEMPORAL_SCOPE_RECOMPUTED" in {
        check.code for check in result.evidence[0].checks
    }
    assert "OBLIGATION_SCOPE_RECOMPUTED" in {
        check.code for check in result.evidence[0].checks
    }

    wrong_ledger_result = verify_answer_snapshot(
        answer,
        interaction_id="run-upcoming",
        source_snapshots=(
            snapshot.model_copy(update={"ledger_id": "ledger-other"}),
        ),
    )
    assert wrong_ledger_result.status == "failed"
    assert "OBLIGATION_SCOPE_MISMATCH" in {
        check.code for check in wrong_ledger_result.evidence[0].checks
    }


def test_posthoc_replays_income_share_from_stored_decimal_formula() -> None:
    payload = {
        "income_breakdown": {
            "currency": "HKD",
            "period": "2026-05-01 to 2026-07-21",
            "start_date": "2026-05-01",
            "end_date": "2026-07-21",
            "total_income": "92500.00",
            "sources": [{"name": "Salary", "amount": "84000.00"}],
        }
    }
    attached = _attach_evidence("quant_deep_scan", payload)
    run = AttributionRun.open(run_id="run-share", session_id="session-share")
    drafts = [
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    ]
    handles = run.ingest_tool_result(
        call_id="call-share",
        tool_name="quant_deep_scan",
        drafts=drafts,
    )
    share_handle = next(
        handle
        for handle, draft in zip(handles, drafts, strict=True)
        if draft.label == "Income Share: Salary"
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Salary contributes [value:{share_handle.alias}] of income.",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-share",
        user_id="user-share",
        session_id="session-share",
        run_id="run-share",
        call_id="call-share",
        tool_name="quant_deep_scan",
        arguments={},
        payload=payload,
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-share",
        source_snapshots=(snapshot,),
    )

    assert result.status == "passed"
    assert result.evidence[0].verified_confidence == 1.0
    assert "FORMULA_INPUTS_VERIFIED" in {
        check.code for check in result.evidence[0].checks
    }
