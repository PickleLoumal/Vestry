from __future__ import annotations

from copy import deepcopy

import pytest

from vestry.application.services.vql import build_catalog
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import scope_fingerprint
from vestry.attribution.source_locator import (
    canonical_observation_locator,
    format_source_locator,
    resolve_source_locator_context,
)
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence


@pytest.mark.parametrize("key", ["/balance", "/", "/a~b"])
def test_slash_prefixed_root_member_keeps_exact_source_after_canonicalization(key):
    record = {"id": "intended", "amount": "100.00"}
    # An unquoted leading slash changes the entire locator to JSON Pointer syntax.
    wrong_key = key[1:] + ".amount"
    payload = {key: record, wrong_key: "700.00"}
    pointer = "/" + key.replace("~", "~0").replace("/", "~1") + "/amount"
    original = resolve_source_locator_context(payload, pointer)
    assert original.value == "100.00"

    formatted = format_source_locator((key, "amount"))
    canonical = canonical_observation_locator(payload, pointer)
    assert canonical == formatted
    restored = resolve_source_locator_context(payload, canonical)
    assert restored.value == original.value
    assert restored.path == original.path
    assert restored.source_record is record
    assert canonical_observation_locator(payload, canonical) == canonical


@pytest.mark.parametrize("key", ["/balance", "/", "/a~b"])
def test_derived_locator_keeps_slash_prefixed_parent(key):
    payload = {key: {"amount": "100.00"}}
    pointer = "/" + key.replace("~", "~0").replace("/", "~1") + "/computed"
    canonical = canonical_observation_locator(payload, pointer, derived=True)
    assert canonical == format_source_locator((key, "computed"))
    assert canonical_observation_locator(payload, canonical, derived=True) == canonical
    # A derived leaf need not exist, but its parent must remain the original record.
    assert (
        resolve_source_locator_context(payload, format_source_locator((key,))).value
        is payload[key]
    )


@pytest.mark.parametrize(
    "nested_id", [{"category_id": "category-1"}, {"statement_id": "statement-1"}]
)
def test_payment_detail_keeps_its_declared_occurrence_and_full_record_proof(nested_id):
    scope = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "as_of": "2026-10-02",
        "horizon_start": "2026-10-02",
        "horizon_date": "2026-11-01",
        "timezone": "Asia/Hong_Kong",
        "include_overdue": True,
        "source_types": ["installment"],
    }
    fingerprint = scope_fingerprint(scope)
    occurrence = {
        "source_type": "installment",
        "payment_effect": "debt_charge",
        "source_id": "plan-1",
        "occurrence_key": "installment:plan-1:2026-10-15",
        "name": "Installment",
        "amount": "100.00",
        "currency": "HKD",
        "due_date": "2026-10-15",
        "scope_fingerprint": fingerprint,
        "detail_snapshot": {
            **nested_id,
            "fee_per_period": "3.00",
            "remaining_payments": 2,
        },
    }
    total = {
        "source_type": "installment",
        "payment_effect": "debt_charge",
        "currency": "HKD",
        "amount": "100.00",
        "count": 1,
    }
    payload = {
        "obligations": [occurrence],
        "source_currency_totals": [total],
        "query_scope": {**scope, "scope_fingerprint": fingerprint},
    }
    attached = materialize_tool_evidence(
        "vql",
        payload,
        ToolEvidenceSpec(extractors=build_catalog(None).resolve("payment").extractors),
    )
    drafts = tuple(
        EvidenceDraft.model_validate_json(item.model_dump_json())
        for item in attached.drafts
    )
    run = AttributionRun.open(run_id="record-run", session_id="record-session")
    handles = run.ingest_tool_result(
        call_id="record-call", tool_name="vql", drafts=drafts
    )
    answer = AnswerAttributor.compile(
        raw_markdown="\n\n".join(
            value_anchor(handle.alias, handle.display_value) for handle in handles
        ),
        evidence=run.freeze(),
    )
    snapshot = ToolResultSnapshot.capture(
        interaction_id=run.run_id,
        user_id="record-user",
        session_id=run.session_id,
        run_id=run.run_id,
        call_id="record-call",
        tool_name="vql",
        arguments={},
        payload=payload,
        ledger_id="ledger-test",
    )
    result = verify_answer_snapshot(
        answer, interaction_id=run.run_id, source_snapshots=(snapshot,)
    )
    assert result.status == "passed", [
        (item.status, item.reason_codes) for item in result.evidence
    ]
    assert all(item.verified_confidence == 1.0 for item in result.evidence)
    detail_ids = {
        item.evidence_id
        for item in answer.attribution.evidence
        if ".detail_snapshot." in item.locator
    }
    summary_ids = {
        item.evidence_id
        for item in answer.attribution.evidence
        if item.locator == "source_currency_totals.0.amount"
    }
    for item in result.evidence:
        checks = {check.code for check in item.checks}
        if item.evidence_id in detail_ids:
            assert {"SOURCE_RECORD_KEY_BOUND", "RAW_FIELDS_RECOMPUTED"} <= checks
        if item.evidence_id in summary_ids:
            assert "RAW_FIELDS_RECOMPUTED" in checks

    # Keeping the numeric field unchanged must not let different raw record
    # contents pass as the producer's captured occurrence.
    changed = deepcopy(payload)
    changed["obligations"][0]["name"] = "Another payment"
    changed_snapshot = ToolResultSnapshot.capture(
        interaction_id=run.run_id,
        user_id="record-user",
        session_id=run.session_id,
        run_id=run.run_id,
        call_id="record-call",
        tool_name="vql",
        arguments={},
        payload=changed,
        ledger_id="ledger-test",
    )
    rejected = verify_answer_snapshot(
        answer, interaction_id=run.run_id, source_snapshots=(changed_snapshot,)
    )
    assert rejected.status == "failed"
    assert any("RAW_FIELDS_MISMATCH" in item.reason_codes for item in rejected.evidence)


def test_declared_record_must_be_an_ancestor_of_the_selected_field():
    funding = {
        "source_record_key": "goal-funding:goal-1:2026-10-02",
        "funding_account": {"id": "account-1", "current_balance": "31000.00"},
    }
    payload = {"goals": [{"id": "goal-1", "funding": funding}, {"id": "goal-other"}]}
    resolved = resolve_source_locator_context(
        payload,
        "goals.0.funding.funding_account.current_balance",
        record_key=funding["source_record_key"],
    )
    assert resolved.value == "31000.00"
    assert resolved.source_record is funding
    assert resolved.field_parent is funding["funding_account"]
    unrelated = resolve_source_locator_context(
        payload,
        "goals.0.funding.funding_account.current_balance",
        record_key="goal-other",
    )
    assert unrelated.source_record is None


def test_anonymous_summary_has_a_source_record_without_inventing_an_entity_id():
    row = {
        "amount": "703.08",
        "currency": "CNY",
        "count": 3,
        "source_type": "installment",
        "payment_effect": "debt_charge",
    }
    resolved = resolve_source_locator_context(
        {"source_currency_totals": [row]}, "source_currency_totals.0.amount"
    )
    assert resolved.value == "703.08"
    assert resolved.source_record is row
