from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.application.services.posthoc_verification import PostHocVerificationService
from vestry.attribution import AnswerAttributor, AttributionRun, ToolResultProofRef
from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import (
    AttributionRunSnapshot,
    CanonicalQuantity,
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
    EvidenceHandle,
)
from vestry.attribution.posthoc_verification import (
    required_tool_result_proof_refs,
    verify_answer_snapshot,
)
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_fingerprint,
    scope_payload_with_fingerprint,
)
from vestry.attribution.source_locator import (
    resolve_source_locator_context,
    source_record_identifier,
)
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import tool_result_payload_hash
from vestry.infrastructure.rag.memory import MemoryService
from vestry.ledger.payment_obligations import obligation_scope_fingerprint
from vestry.orchestrator.tools.evidence import _attach_evidence


def _quant_runtime_tool_defs(
    handlers: dict[str, object],
    *names: str,
):
    from vestry.orchestrator.tools.spec import _QUANT_TOOLS, _custom_tool_def

    schemas = {str(tool["name"]): tool for tool in _QUANT_TOOLS}
    return tuple(
        _custom_tool_def(
            schemas[name],
            handler=handlers[name],  # type: ignore[arg-type]
            group="quant",
        )
        for name in names
    )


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


def test_source_record_identifier_recognizes_producer_record_keys() -> None:
    assert (
        source_record_identifier(
            {
                "source_record_key": "goal-observation:factor-1:2026-08-10",
                "id": "nested-container-id",
            }
        )
        == "goal-observation:factor-1:2026-08-10"
    )
    assert (
        source_record_identifier({"scope_payload": {"ledger_id": "ledger-1"}}) is None
    )
    goal_scope = {
        "scope_kind": "goal_factor_observation",
        "goal_id": "goal-1",
        "factor_rule_id": "factor-1",
    }
    assert source_record_identifier(goal_scope) is None
    assert (
        source_record_identifier(
            {
                "ledger_id": "ledger-1",
                "goal_id": "goal-1",
                "scope_fingerprint": "a" * 64,
            }
        )
        is None
    )

    for container_name in ("query_scope", "derived_scope"):
        scope_field = resolve_source_locator_context(
            {
                "transaction_id": "tx-1",
                container_name: goal_scope,
            },
            f"{container_name}.goal_id",
        )
        assert scope_field.source_record is not None
        assert source_record_identifier(scope_field.source_record) == "tx-1"

    resolved = resolve_source_locator_context(
        {
            "records": [
                {
                    "transaction_id": "tx-1",
                    "observation": {
                        "scope_payload": {"ledger_id": "ledger-1"},
                        "amount": "12.00",
                    },
                }
            ]
        },
        "records.0.observation.amount",
    )
    assert resolved.source_record is not None
    assert source_record_identifier(resolved.source_record) == "tx-1"

    scope_field = resolve_source_locator_context(
        {
            "records": [
                {
                    "transaction_id": "tx-1",
                    "scope_payload": {
                        "scope_kind": "goal_factor_observation",
                        "goal_id": "goal-1",
                        "factor_rule_id": "factor-1",
                    },
                }
            ]
        },
        "records.0.scope_payload.goal_id",
    )
    assert scope_field.source_record is not None
    assert source_record_identifier(scope_field.source_record) == "tx-1"


def test_posthoc_rejects_scope_owned_by_an_unrelated_record() -> None:
    query_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "goal_factor_observation",
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "factor_rule_id": "factor-A",
        }
    )
    unrelated_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "goal_factor_observation",
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "factor_rule_id": "factor-B",
        }
    )
    payload = {
        "query_scope": query_scope,
        "record": {"factor_rule_id": "factor-A", "value": "20"},
        "unrelated_factor": {
            "factor_rule_id": "factor-B",
            "scope_payload": canonical_scope_payload(unrelated_scope),
            "scope_fingerprint": unrelated_scope["scope_fingerprint"],
        },
    }
    run = AttributionRun.open(
        run_id="run-cross-scope",
        session_id="session-cross-scope",
    )
    handle = run.ingest_tool_result(
        call_id="call-cross-scope",
        tool_name="sample",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="observation",
                label="Factor A boundary",
                display_value="20",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20"),
                    dimension="scalar",
                    canonical_unit="scalar",
                ),
                source_revision="revision-A",
                locator="record.value",
                metadata={
                    "source_record_key": "factor-A",
                    "scope_kind": "goal_factor_observation",
                    "scope_payload": canonical_scope_payload(unrelated_scope),
                    "scope_fingerprint": unrelated_scope["scope_fingerprint"],
                    "source_content_hash": tool_result_payload_hash(
                        tool_name="sample",
                        payload=payload,
                    ),
                    "source_canonicalization_version": "tool-result-json-v1",
                },
            ),
        ),
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Boundary {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-cross-scope",
        user_id="user-cross-scope",
        session_id="session-cross-scope",
        run_id="run-cross-scope",
        call_id="call-cross-scope",
        tool_name="sample",
        arguments={},
        payload=payload,
        ledger_id="ledger-1",
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-cross-scope",
        source_snapshots=(snapshot,),
    )

    assert result.status == "failed"
    assert "QUERY_SCOPE_MISMATCH" in result.evidence[0].reason_codes


def test_posthoc_requires_exact_canonical_quantity_replay() -> None:
    payload = {"value": "1.24"}
    run = AttributionRun.open(
        run_id="run-exact-quantity",
        session_id="session-exact-quantity",
    )
    (handle,) = run.ingest_tool_result(
        call_id="call-exact-quantity",
        tool_name="sample",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="observation",
                label="Exact source value",
                display_value="1.2",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("1.2"),
                    dimension="scalar",
                    canonical_unit="scalar",
                ),
                source_revision="revision-1",
                locator="value",
                metadata={
                    "source_content_hash": tool_result_payload_hash(
                        tool_name="sample",
                        payload=payload,
                    ),
                    "source_canonicalization_version": "tool-result-json-v1",
                },
            ),
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown=f"Value {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-exact-quantity",
        user_id="user-exact-quantity",
        session_id="session-exact-quantity",
        run_id="run-exact-quantity",
        call_id="call-exact-quantity",
        tool_name="sample",
        arguments={},
        payload=payload,
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-exact-quantity",
        source_snapshots=(snapshot,),
    )

    assert result.status == "failed"
    assert "SOURCE_QUANTITY_MISMATCH" in result.evidence[0].reason_codes


def test_empty_goal_portfolio_has_recomputable_generation_time_proof() -> None:
    query_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "goal_portfolio",
            "ledger_id": "ledger-goals",
            "entity_scope": "ledger:ledger-goals",
            "tool_name": "goal_portfolio_read",
            "as_of": "2026-08-10",
            "timezone": "Asia/Shanghai",
            "reporting_currency": "HKD",
            "arguments": {"lifecycle_states": ["active", "paused"]},
        }
    )
    payload = {
        "availability": "available",
        "query_scope": query_scope,
        "goals": [],
        "total": 0,
    }
    attached = _attach_evidence("goal_portfolio_read", payload)
    draft = EvidenceDraft.model_validate_json(json.dumps(attached["evidence"][0]))
    run = AttributionRun.open(
        run_id="run-empty-goals",
        session_id="session-empty-goals",
    )
    handle = run.ingest_tool_result(
        call_id="call-empty-goals",
        tool_name="goal_portfolio_read",
        drafts=(draft,),
    )[0]
    annotation = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"The portfolio contains {annotation} Goals.",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-empty-goals",
        user_id="user-empty-goals",
        session_id="session-empty-goals",
        run_id="run-empty-goals",
        call_id="call-empty-goals",
        tool_name="goal_portfolio_read",
        arguments={"lifecycle_states": ["active", "paused"]},
        payload=attached,
        ledger_id="ledger-goals",
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-empty-goals",
        source_snapshots=(snapshot,),
    )

    assert result.status == "passed"
    assert {check.code for check in result.evidence[0].checks} >= {
        "COUNT_SOURCE_RECOMPUTED",
        "QUERY_SCOPE_RECOMPUTED",
    }


def _answer(
    *,
    as_table: bool = False,
    run_id: str = "run-posthoc",
    call_id: str = "call-expense-trend",
):
    run = AttributionRun.open(run_id=run_id, session_id="session-posthoc")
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
        call_id=call_id,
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
    annotation_2 = value_anchor(april.alias, april.display_value)
    annotation_3 = value_anchor(may.alias, may.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=(
            (
                "| Month | Expense |\n| --- | ---: |\n"
                f"| April | {annotation_2} |\n"
                f"| May | {annotation_3} |"
            )
            if as_table
            else f"App expense moved from {annotation_2} to {annotation_3}."
        ),
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id=run_id,
        user_id="user-posthoc",
        session_id="session-posthoc",
        run_id=run_id,
        call_id=call_id,
        tool_name="quant_expense_trend",
        arguments={},
        payload=payload,
    )
    return answer, snapshot


def _run_snapshot_from_answer(answer) -> AttributionRunSnapshot:
    graph = answer.attribution
    return AttributionRunSnapshot(
        run_id=graph.run_id,
        session_id=graph.session_id,
        sources=graph.sources,
        evidence=graph.evidence,
        evidence_spans=graph.evidence_spans,
        handles=tuple(
            EvidenceHandle.create(
                evidence_id=item.evidence_id,
                display_value=item.display_value,
            )
            for item in graph.evidence
        ),
        formulas=graph.formulas,
    )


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


@pytest.mark.asyncio
async def test_posthoc_resolves_generation_proof_for_cross_turn_evidence() -> None:
    previous_answer, previous_proof = _answer()
    current_run = AttributionRun.open(
        run_id="run-followup",
        session_id="session-posthoc",
    )
    (previous_value,) = current_run.import_snapshot(
        _run_snapshot_from_answer(previous_answer),
        evidence_ids=(previous_answer.attribution.evidence[0].evidence_id,),
    )
    annotation_4 = value_anchor(previous_value.alias, previous_value.display_value)
    current_answer = AnswerAttributor.compile(
        raw_markdown=f"Still {annotation_4}.",
        evidence=current_run.freeze(),
    )

    class Store:
        def __init__(self) -> None:
            self.requested_refs: tuple[ToolResultProofRef, ...] = ()

        async def get_interaction(self, **_kwargs):
            return SimpleNamespace(
                document=current_answer.document,
                attribution=current_answer.attribution,
            )

        async def recover_completed_interaction_from_events(self, **_kwargs):
            raise AssertionError("persisted interaction should be used")

        async def get_tool_result_snapshots_for_proofs(self, *, proof_refs, **_kwargs):
            self.requested_refs = proof_refs
            return (previous_proof,)

        async def save_posthoc_verification(self, result, **_kwargs):
            return SimpleNamespace(result=result)

    store = Store()
    record = await PostHocVerificationService(store).verify(
        session_id="session-posthoc",
        interaction_id="run-followup",
        user_id="user-posthoc",
    )

    assert record.result.status == "passed"
    assert store.requested_refs == (
        ToolResultProofRef(
            run_id="run-posthoc",
            call_id="call-expense-trend",
        ),
    )


def test_posthoc_distinguishes_same_call_id_across_origin_runs() -> None:
    first_answer, first_proof = _answer(
        run_id="run-origin-a",
        call_id="shared-call",
    )
    second_answer, second_proof = _answer(
        run_id="run-origin-b",
        call_id="shared-call",
    )
    current_run = AttributionRun.open(
        run_id="run-followup",
        session_id="session-posthoc",
    )
    first = current_run.import_snapshot(
        _run_snapshot_from_answer(first_answer),
        evidence_ids=(first_answer.attribution.evidence[0].evidence_id,),
    )[0]
    second = current_run.import_snapshot(
        _run_snapshot_from_answer(second_answer),
        evidence_ids=(second_answer.attribution.evidence[1].evidence_id,),
    )[0]
    annotation_5 = value_anchor(first.alias, first.display_value)
    annotation_6 = value_anchor(second.alias, second.display_value)
    current_answer = AnswerAttributor.compile(
        raw_markdown=(f"First {annotation_5}, then {annotation_6}."),
        evidence=current_run.freeze(),
    )

    result = verify_answer_snapshot(
        current_answer,
        interaction_id="run-followup",
        source_snapshots=(first_proof, second_proof),
    )

    assert result.status == "passed"


def test_posthoc_verifies_producer_formula_from_its_input_proofs() -> None:
    payload = {"gross": "100.00", "travel": "20.00"}
    content_hash = tool_result_payload_hash(tool_name="ledger", payload=payload)
    run = AttributionRun.open(
        run_id="run-auto-formula",
        session_id="session-posthoc",
    )
    gross, travel = run.ingest_tool_result(
        call_id="call-auto-formula-inputs",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Gross spend",
                display_value="HKD 100.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="gross",
                metadata={
                    "source_content_hash": content_hash,
                    "source_canonicalization_version": "tool-result-json-v1",
                },
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Travel spend",
                display_value="HKD 20.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("20.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="ledger-v1",
                locator="travel",
                metadata={
                    "source_content_hash": content_hash,
                    "source_canonicalization_version": "tool-result-json-v1",
                },
            ),
        ],
    )
    formula_payload = {"remainder": "80.00"}
    (remainder,) = run.ingest_tool_result(
        call_id="call-explicit-formula",
        tool_name="quant_eval_formula",
        drafts=[
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Remainder",
                display_value="HKD 80.00",
                source_revision="formula-v1",
                locator="remainder",
                metadata={
                    "source_content_hash": tool_result_payload_hash(
                        tool_name="quant_eval_formula", payload=formula_payload
                    ),
                    "source_canonicalization_version": "tool-result-json-v1",
                },
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("80.00"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                derivation=EvidenceDerivationDraft(
                    expression="x0 - x1",
                    inputs=(
                        EvidenceDerivationInput(alias=gross.alias),
                        EvidenceDerivationInput(alias=travel.alias),
                    ),
                ),
            )
        ],
    )
    annotation_7 = value_anchor(remainder.alias, remainder.display_value)
    origin_answer = AnswerAttributor.compile(
        raw_markdown=f"Remainder is {annotation_7}.",
        evidence=run.freeze(),
    )
    formula_output_id = origin_answer.attribution.formulas[0].output_evidence_id
    current_run = AttributionRun.open(
        run_id="run-auto-formula-followup",
        session_id="session-posthoc",
    )
    (imported_output,) = current_run.import_snapshot(
        _run_snapshot_from_answer(origin_answer),
        evidence_ids=(formula_output_id,),
    )
    annotation_8 = value_anchor(imported_output.alias, imported_output.display_value)
    current_answer = AnswerAttributor.compile(
        raw_markdown=f"Remainder is {annotation_8}.",
        evidence=current_run.freeze(),
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="run-auto-formula",
        user_id="user-posthoc",
        session_id="session-posthoc",
        run_id="run-auto-formula",
        call_id="call-auto-formula-inputs",
        tool_name="ledger",
        arguments={},
        payload=payload,
    )

    formula_proof = ToolResultSnapshot.capture(
        interaction_id="run-auto-formula",
        user_id="user-posthoc",
        session_id="session-posthoc",
        run_id="run-auto-formula",
        call_id="call-explicit-formula",
        tool_name="quant_eval_formula",
        arguments={},
        payload=formula_payload,
    )
    result = verify_answer_snapshot(
        current_answer,
        interaction_id="run-auto-formula-followup",
        source_snapshots=(proof, formula_proof),
    )

    assert result.status == "passed"
    assert {
        (ref.run_id, ref.call_id)
        for ref in required_tool_result_proof_refs(current_answer.attribution)
    } == {
        ("run-auto-formula", "call-auto-formula-inputs"),
        ("run-auto-formula", "call-explicit-formula"),
    }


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
    annotation_9 = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Spotify is due {annotation_9}.",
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
        source_snapshots=(snapshot.model_copy(update={"ledger_id": "ledger-other"}),),
    )
    assert wrong_ledger_result.status == "failed"
    assert "OBLIGATION_SCOPE_MISMATCH" in {
        check.code for check in wrong_ledger_result.evidence[0].checks
    }


def test_posthoc_verifies_unavailable_budget_and_generic_query_scope() -> None:
    query_scope = {
        "ledger_id": "ledger-budget-test",
        "month": "2026-07",
        "as_of": "2026-07-22",
        "timezone": "Asia/Hong_Kong",
        "reporting_currency": "HKD",
        "category_grain": "root_expense",
        "respect_budget_exclusion": True,
    }
    fingerprint = scope_fingerprint(query_scope)
    payload = {
        "availability": "unavailable",
        "unavailable_reason": "no_effective_plan",
        "issues": [],
        "query_scope": query_scope,
        "scope_fingerprint": fingerprint,
        "ledger_id": "ledger-budget-test",
        "timezone": "Asia/Hong_Kong",
        "month": "2026-07",
        "source_revision": None,
        "source_type": "empty",
        "effective_month": None,
    }
    attached = _attach_evidence("budget_get_plan", payload)
    assert len(attached["evidence"]) == 1
    draft = EvidenceDraft.model_validate_json(json.dumps(attached["evidence"][0]))
    run = AttributionRun.open(run_id="run-budget", session_id="session-budget")
    handle = run.ingest_tool_result(
        call_id="call-budget",
        tool_name="budget_get_plan",
        drafts=(draft,),
    )[0]
    annotation_10 = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Budget status: {annotation_10}.",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-budget",
        user_id="user-budget",
        session_id="session-budget",
        run_id="run-budget",
        call_id="call-budget",
        tool_name="budget_get_plan",
        arguments={"month": "2026-07", "as_of": "2026-07-22"},
        payload=payload,
        ledger_id="ledger-budget-test",
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-budget",
        source_snapshots=(snapshot,),
    )

    assert result.status == "passed"
    assert result.checked_numeric_evidence_count == 0
    check_codes = {check.code for check in result.evidence[0].checks}
    assert "SOURCE_VALUE_RECOMPUTED" in check_codes
    assert "QUERY_SCOPE_RECOMPUTED" in check_codes


def test_posthoc_replays_budget_execution_scope_formula() -> None:
    query_scope = {
        "ledger_id": "ledger-budget-test",
        "month": "2026-07",
        "as_of": "2026-07-22",
        "timezone": "Asia/Hong_Kong",
        "reporting_currency": "HKD",
        "category_grain": "root_expense",
        "respect_budget_exclusion": True,
    }
    payload = {
        "availability": "available",
        "query_scope": query_scope,
        "scope_fingerprint": scope_fingerprint(query_scope),
        "source_revision": "budget-revision-1",
        "ledger_id": "ledger-budget-test",
        "timezone": "Asia/Hong_Kong",
        "month": "2026-07",
        "currency": "HKD",
        "total_amount": 20_000,
        "allocated_amount": 500,
        "tag_allocated_amount": 0,
        "spent": 1_015.12,
        "remaining": 18_984.88,
        "period_day_count": 31,
        "elapsed_day_count": 22,
        "remaining_day_count": 9,
        "categories": [
            {
                "category_id": "cat-shopping",
                "category_name": "Shopping",
                "allocated_amount": 500,
                "spent": 1_015.12,
                "remaining": -515.12,
                "utilization_pct": 203.02,
                "overspend_amount": 515.12,
                "overspend_pct": 103.02,
                "allocation_pct": 2.5,
                "period_daily_budget_amount": 16.13,
                "daily_budget_amount": -57.24,
            }
        ],
        "tags": [],
    }
    attached = _attach_evidence("budget_analyze_execution", payload)
    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    )
    run = AttributionRun.open(run_id="run-execution", session_id="session-budget")
    handles = run.ingest_tool_result(
        call_id="call-execution",
        tool_name="budget_analyze_execution",
        drafts=drafts,
    )
    snapshot = run.freeze()
    remaining_item = next(
        item
        for item in snapshot.evidence
        if item.locator.endswith("/categories/cat-shopping/remaining")
    )
    remaining_handle = next(
        handle for handle in handles if handle.evidence_id == remaining_item.evidence_id
    )
    annotation_11 = value_anchor(remaining_handle.alias, remaining_handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Shopping is {annotation_11}.",
        evidence=snapshot,
    )
    source_snapshot = ToolResultSnapshot.capture(
        interaction_id="run-execution",
        user_id="user-budget",
        session_id="session-budget",
        run_id="run-execution",
        call_id="call-execution",
        tool_name="budget_analyze_execution",
        arguments={"month": "2026-07", "as_of": "2026-07-22"},
        payload=payload,
        ledger_id="ledger-budget-test",
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-execution",
        source_snapshots=(source_snapshot,),
    )

    assert result.status == "passed", result.model_dump(mode="json")
    assert result.checked_numeric_evidence_count == 1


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
    annotation_12 = value_anchor(share_handle.alias, share_handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Salary contributes {annotation_12} of income.",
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


@pytest.mark.asyncio
async def test_posthoc_replays_quant_expense_category_with_canonical_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The manual replay path must retain category grain, range, and identity."""

    from types import SimpleNamespace

    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    category_id = "11111111-1111-1111-1111-111111111111"
    raw_result = {
        "report": {"meta": {"query_type": "expense_breakdown"}},
        "health": {"status": "healthy"},
        "expense_breakdown": {
            "period": "2026-07-01 to 2026-07-22",
            "start_date": "2026-07-01",
            "end_date": "2026-07-22",
            "total_expense": "1015.12",
            "currency": "HKD",
            "categories": [
                {
                    "category_id": category_id,
                    "root_category_id": category_id,
                    "name": "Shopping",
                    "path": "Shopping",
                    "amount": "1015.12",
                    "percentage": "100.00",
                    "currency": "HKD",
                    "category_view": "root",
                }
            ],
            "filters": {
                "categories": ["Shopping"],
                "exclude_categories": None,
                "min_amount": None,
                "max_amount": None,
                "group_by": "category",
                "sort_by": "amount",
                "category_match": "root",
                "category_view": "root",
                "exclude_from_ei": True,
            },
        },
        "summary_text": "Expense breakdown retrieved from the ledger.",
    }

    async def fake_expenses_impl(*, agent, **arguments):
        del agent, arguments
        return raw_result

    class Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-quant-range"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    monkeypatch.setattr(
        "vestry.agents.quant.tools.quant_get_expenses_impl",
        fake_expenses_impl,
    )
    arguments = {
        "period": "this_month",
        "categories": ["Shopping"],
        "category_match": "root",
        "category_view": "root",
        "top_n": 0,
    }
    payload = await build_quant_handlers(SimpleNamespace(sql_repo=Repo()))[
        "quant_get_expenses"
    ](dict(arguments))
    payload = _attach_evidence("quant_get_expenses", payload)

    query_scope = payload["query_scope"]
    assert query_scope["category_range"] == {
        "include": ["Shopping"],
        "exclude": [],
        "match": "root",
        "view": "root",
    }
    assert query_scope["exclude_from_ei"] is True

    drafts = tuple(
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in payload["evidence"]
    )
    category_draft = next(
        draft for draft in drafts if draft.label == "Expense: Shopping"
    )
    assert category_draft.locator == (
        f"expense_breakdown.categories.{category_id}.amount"
    )
    assert category_draft.metadata["source_record_key"] == category_id
    assert category_draft.metadata["raw_fields_binding"] == "source_record"

    run = AttributionRun.open(
        run_id="run-quant-range",
        session_id="session-quant-range",
    )
    handle = run.ingest_tool_result(
        call_id="call-quant-range",
        tool_name="quant_get_expenses",
        drafts=(category_draft,),
    )[0]
    annotation_13 = value_anchor(handle.alias, handle.display_value)
    answer = AnswerAttributor.compile(
        raw_markdown=f"Shopping spent {annotation_13}.",
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-quant-range",
        user_id="user-quant-range",
        session_id="session-quant-range",
        run_id="run-quant-range",
        call_id="call-quant-range",
        tool_name="quant_get_expenses",
        arguments=arguments,
        payload=payload,
        ledger_id="ledger-quant-range",
    )

    result = verify_answer_snapshot(
        answer,
        interaction_id="run-quant-range",
        source_snapshots=(snapshot,),
    )

    assert result.status == "passed"
    assert result.evidence[0].verified_confidence == 1.0
    assert {check.code for check in result.evidence[0].checks} >= {
        "SOURCE_RECORD_KEY_BOUND",
        "RAW_FIELDS_RECOMPUTED",
        "QUERY_SCOPE_RECOMPUTED",
    }


@pytest.mark.asyncio
async def test_quant_formula_runtime_persists_replayable_inputs_scopes_and_constants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise source reads -> formula runtime -> snapshots -> manual posthoc."""

    from copy import deepcopy
    from types import SimpleNamespace

    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    category_id = "11111111-1111-1111-1111-111111111111"

    def breakdown(kind: str, amount: str) -> dict[str, object]:
        key = f"{kind}_breakdown"
        label = "Shopping" if kind == "expense" else "Salary"
        return {
            "report": {"meta": {"query_type": key}},
            "health": {"status": "healthy"},
            key: {
                "period": "2026-07-01 to 2026-07-22",
                "start_date": "2026-07-01",
                "end_date": "2026-07-22",
                f"total_{kind}": amount,
                "currency": "HKD",
                ("categories" if kind == "expense" else "sources"): [
                    {
                        "category_id": (
                            category_id if kind == "expense" else "salary-id"
                        ),
                        "root_category_id": (
                            category_id if kind == "expense" else "salary-id"
                        ),
                        "name": label,
                        "path": label,
                        "amount": amount,
                        "percentage": "100.00",
                        "currency": "HKD",
                        "category_view": "root",
                    }
                ],
                "filters": {
                    "categories": [label],
                    "exclude_categories": None,
                    "min_amount": None,
                    "max_amount": None,
                    "group_by": "category",
                    "sort_by": "amount",
                    "category_match": "root",
                    "category_view": "root",
                    "exclude_from_ei": True,
                },
            },
            "summary_text": f"{kind.title()} breakdown retrieved from the ledger.",
        }

    async def fake_expenses_impl(*, agent, **arguments):
        del agent, arguments
        return breakdown("expense", "1015.12")

    async def fake_income_impl(*, agent, **arguments):
        del agent, arguments
        return breakdown("income", "30000.00")

    class Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-formula-runtime"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    monkeypatch.setattr(
        "vestry.agents.quant.tools.quant_get_expenses_impl",
        fake_expenses_impl,
    )
    monkeypatch.setattr(
        "vestry.agents.quant.tools.quant_get_income_impl",
        fake_income_impl,
    )
    agent = SimpleNamespace(sql_repo=Repo())
    quant_handlers = build_quant_handlers(agent)
    run = AttributionRun.open(
        run_id="run-formula-runtime",
        session_id="session-formula-runtime",
    )
    snapshots: list[ToolResultSnapshot] = []

    async def retain(snapshot: ToolResultSnapshot) -> None:
        snapshots.append(snapshot)

    runtime = build_runtime_tool_handlers(
        custom_tool_handlers={
            name: quant_handlers[name]
            for name in ("quant_get_expenses", "quant_get_income", "quant_eval_formula")
        },
        tool_defs=_quant_runtime_tool_defs(
            quant_handlers,
            "quant_get_expenses",
            "quant_get_income",
            "quant_eval_formula",
        ),
        attribution_run=run,
        source_snapshot_sink=retain,
        snapshot_user_id="user-formula-runtime",
        snapshot_ledger_id="ledger-formula-runtime",
    )
    expense_output = (
        await runtime["quant_get_expenses"](
            {
                "period": "this_month",
                "categories": ["Shopping"],
                "category_match": "root",
                "category_view": "root",
                "top_n": 0,
            },
            call_id="call-expense-runtime",
        )
    ).public_payload()
    income_output = (
        await runtime["quant_get_income"](
            {
                "period": "this_month",
                "categories": ["Salary"],
                "category_match": "root",
                "category_view": "root",
                "top_n": 0,
            },
            call_id="call-income-runtime",
        )
    ).public_payload()

    def ref_for(output: dict[str, object], label: str) -> str:
        for raw in output["evidence"]:  # type: ignore[index]
            if raw["item"]["label"] == label:
                return str(raw["model_ref"])
        raise AssertionError(label)

    expense_ref = ref_for(expense_output, "Expense: Shopping")
    income_ref = ref_for(income_output, "Income: Salary")
    formula_output = (
        await runtime["quant_eval_formula"](
            {
                "formulas": [
                    {
                        "label": "Shopping daily pace",
                        "formula": "shopping / elapsed_days",
                        "unit": "currency",
                        "currency": "HKD",
                        "per_unit": "day",
                    },
                    {
                        "label": "Income daily pace",
                        "formula": "income / elapsed_days",
                        "unit": "currency",
                        "currency": "HKD",
                        "per_unit": "day",
                    },
                ],
                "extra_context": {
                    "shopping": {"evidence_ref": expense_ref},
                    "income": {"evidence_ref": income_ref},
                    "elapsed_days": {
                        "value": 22,
                        "dimension": "day",
                        "provenance": "analysis_horizon",
                        "start_date": "2026-07-01",
                        "end_date": "2026-07-22",
                        "day_count": "inclusive",
                    },
                },
            },
            call_id="call-formula-runtime",
        )
    ).public_payload()
    formula_annotations = {
        raw["item"]["label"]: value_anchor(
            raw["handle"]["alias"], raw["item"]["display_value"]
        )
        for raw in formula_output["evidence"]
        if raw["item"]["kind"] == "calculation"
    }
    horizon_annotation = next(
        value_anchor(raw["handle"]["alias"], raw["item"]["display_value"])
        for raw in formula_output["evidence"]
        if raw["item"]["label"] == "elapsed_days"
    )
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"Shopping pace {formula_annotations['Shopping daily pace']}; "
            f"income pace {formula_annotations['Income daily pace']}."
        ),
        evidence=run.freeze(),
    )

    passed = verify_answer_snapshot(
        answer,
        interaction_id="run-formula-runtime",
        source_snapshots=tuple(snapshots),
    )
    assert passed.status == "passed"
    for evidence_result in passed.evidence:
        codes = {check.code for check in evidence_result.checks}
        assert "FORMULA_INPUTS_VERIFIED" in codes
        assert "QUERY_SCOPE_RECOMPUTED" in codes

    horizon_answer = AnswerAttributor.compile(
        raw_markdown=f"Elapsed horizon {horizon_annotation}.",
        evidence=run.freeze(),
    )
    horizon_result = verify_answer_snapshot(
        horizon_answer,
        interaction_id="run-formula-runtime",
        source_snapshots=tuple(snapshots),
    )
    assert horizon_result.status == "passed"
    assert "FORMULA_CONSTANT_RECOMPUTED" in {
        check.code for check in horizon_result.evidence[0].checks
    }

    original_expense = next(
        item for item in snapshots if item.call_id == "call-expense-runtime"
    )
    bad_payload = deepcopy(original_expense.canonical_payload)
    bad_payload["expense_breakdown"]["categories"][0]["amount"] = "999.99"
    bad_expense = ToolResultSnapshot.capture(
        interaction_id=original_expense.interaction_id,
        user_id=original_expense.user_id,
        session_id=original_expense.session_id,
        run_id=original_expense.run_id,
        call_id=original_expense.call_id,
        tool_name=original_expense.tool_name,
        arguments=original_expense.canonical_arguments,
        payload=bad_payload,
        ledger_id=original_expense.ledger_id,
    )
    isolated = verify_answer_snapshot(
        answer,
        interaction_id="run-formula-runtime",
        source_snapshots=tuple(
            bad_expense if item.call_id == bad_expense.call_id else item
            for item in snapshots
        ),
    )
    results_by_label = {
        next(
            item.label
            for item in answer.attribution.evidence
            if item.evidence_id == result.evidence_id
        ): result
        for result in isolated.evidence
    }
    assert results_by_label["Shopping daily pace"].status == "failed"
    assert (
        "FORMULA_INPUT_PROOF_FAILED"
        in results_by_label["Shopping daily pace"].reason_codes
    )
    assert results_by_label["Income daily pace"].status == "passed"
