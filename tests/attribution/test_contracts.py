from __future__ import annotations

import hashlib
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributionGraphSnapshot,
    AttributionRunSnapshot,
    CanonicalLiteral,
    CanonicalQuantity,
    DecimalExpressionDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
    EvidenceIdentity,
    LiteralSemanticKey,
)
from vestry.attribution.run import AttributionRun, EvidenceIdentityConflict
from vestry.attribution.scope import (
    canonical_scope_payload,
    scope_payload_with_fingerprint,
)


def test_evidence_identity_is_run_scoped_and_quantity_is_decimal_on_the_wire() -> None:
    first = EvidenceIdentity.from_parts(
        run_id="run-a",
        call_id="call-1",
        ordinal=0,
    )
    second = EvidenceIdentity.from_parts(
        run_id="run-b",
        call_id="call-1",
        ordinal=0,
    )

    assert first.evidence_id != second.evidence_id
    assert first.evidence_id.startswith("ev_run-a:")
    assert second.evidence_id.startswith("ev_run-b:")

    quantity = CanonicalQuantity(
        decimal_value=Decimal("0.30"),
        dimension="currency",
        canonical_unit="HKD",
        currency="HKD",
    )
    assert quantity.model_dump(mode="json")["decimal_value"] == "0.30"

    with pytest.raises(ValidationError):
        CanonicalQuantity(
            decimal_value=0.1 + 0.2,
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
        )


def test_typed_literal_is_exact_and_mutually_exclusive_with_quantity() -> None:
    literal = CanonicalLiteral(
        lexical_value="2026-07-05",
        datatype="date",
        semantic_key=LiteralSemanticKey(
            field_id="transaction_date",
            entity_id="transaction:tx-1",
            period_id="2026-07-05",
        ),
    )
    draft = EvidenceDraft(
        source="ledger",
        kind="fact",
        label="Transaction date",
        display_value="2026-07-05",
        literal=literal,
        source_revision="ledger-v1",
        locator="items.0.transaction_date",
    )

    assert draft.literal == literal
    with pytest.raises(ValidationError, match="display_value"):
        EvidenceDraft(
            source="ledger",
            kind="fact",
            label="Transaction date",
            display_value="2026年7月5日",
            literal=literal,
            source_revision="ledger-v1",
            locator="items.0.transaction_date",
        )
    with pytest.raises(ValidationError, match="one canonical value type"):
        EvidenceDraft(
            source="ledger",
            kind="fact",
            label="Invalid mixed value",
            display_value="2026-07-05",
            literal=literal,
            quantity=CanonicalQuantity(
                decimal_value=Decimal("1"),
                dimension="count",
                canonical_unit="count",
            ),
            source_revision="ledger-v1",
            locator="items.0.transaction_date",
        )


def test_attribution_run_does_not_dedupe_equal_values_from_different_sources() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    quantity = CanonicalQuantity(
        decimal_value=Decimal("10000.00"),
        dimension="currency",
        canonical_unit="HKD",
        currency="HKD",
        temporal_scope="2026-06",
    )
    balance = EvidenceDraft(
        source="quant",
        kind="fact",
        label="Balance",
        display_value="HKD 10,000.00",
        quantity=quantity,
        source_revision="ledger-v7",
        locator="accounts/asset-1/balance",
    )
    spending = balance.model_copy(
        update={
            "label": "Spending",
            "locator": "transactions/2026-06/expense-total",
        }
    )

    first = run.ingest_tool_result(
        call_id="call-1", tool_name="ledger", drafts=[balance]
    )
    second = run.ingest_tool_result(
        call_id="call-2", tool_name="ledger", drafts=[spending]
    )
    retry = run.ingest_tool_result(
        call_id="call-1", tool_name="ledger", drafts=[balance]
    )

    assert first[0].evidence_id != second[0].evidence_id
    assert retry[0].evidence_id == first[0].evidence_id
    assert len(run.freeze().evidence) == 2

    changed_retry = balance.model_copy(
        update={"source_revision": "ledger-v8", "display_value": "HKD 9,999.00"}
    )
    with pytest.raises(EvidenceIdentityConflict, match="changed across retries"):
        run.ingest_tool_result(
            call_id="call-1",
            tool_name="ledger",
            drafts=[changed_retry],
        )


def test_ingested_evidence_has_a_revisioned_source_span() -> None:
    run = AttributionRun.open(run_id="run-a", session_id="session-a")
    handle = run.ingest_tool_result(
        call_id="call-1",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                source_revision="ledger-v7",
                locator="accounts/asset-1/balance",
            )
        ],
    )[0]

    snapshot = run.freeze()
    item = snapshot.evidence[0]
    span = snapshot.evidence_spans[0]
    source = snapshot.sources[0]

    assert item.evidence_id == handle.evidence_id
    assert item.source_span_ids == (span.span_id,)
    assert span.source_id == source.source_id
    assert span.source_revision == source.source_revision == "ledger-v7"
    assert span.locator == "accounts/asset-1/balance"


def test_cross_turn_evidence_keeps_global_identity_and_gets_a_new_local_alias() -> None:
    previous = AttributionRun.open(run_id="run-previous", session_id="session-a")
    previous_handle = previous.ingest_tool_result(
        call_id="call-previous",
        tool_name="ledger",
        drafts=[_cash_balance_draft(locator="accounts.cash.balance")],
    )[0]

    current = AttributionRun.open(run_id="run-current", session_id="session-a")
    imported = current.import_snapshot(
        previous.freeze(), evidence_ids=(previous_handle.evidence_id,)
    )

    assert imported[0].alias.startswith("e_")
    assert imported[0].evidence_id == previous_handle.evidence_id
    snapshot = current.freeze()
    assert snapshot.run_id == "run-current"
    assert snapshot.evidence[0].origin_run_id == "run-previous"


def test_imported_aliases_follow_the_run_frontier_without_rehashing_identity():
    previous = AttributionRun.open(run_id="previous", session_id="session-a")
    old = previous.ingest_tool_result(
        call_id="old-read",
        tool_name="ledger",
        drafts=[_cash_balance_draft(locator="old.balance")],
    )[0]
    current = AttributionRun.open(run_id="current", session_id="session-a")
    own = current.ingest_tool_result(
        call_id="new-read",
        tool_name="ledger",
        drafts=[_cash_balance_draft(locator="new.balance")],
    )[0]
    imported = current.import_snapshot(
        previous.freeze(), evidence_ids=(old.evidence_id,)
    )
    assert old.alias == own.alias
    assert imported[0].alias != old.alias
    assert imported[0].evidence_id == old.evidence_id
    assert current.evidence_for_alias(own.alias).origin_run_id == "current"
    assert current.evidence_for_alias(imported[0].alias).origin_run_id == "previous"
    snapshot = current.freeze()
    assert AttributionRun.from_snapshot(snapshot).freeze() == snapshot
    assert (
        current.import_snapshot(previous.freeze(), evidence_ids=(old.evidence_id,))
        == imported
    )


def test_replayed_policy_threshold_remains_scope_neutral_in_new_formula() -> None:
    origin = AttributionRun.open(run_id="run-policy-origin", session_id="session-a")
    target = origin.ingest_tool_result(
        call_id="call-policy-origin",
        tool_name="retrieved_profile",
        drafts=[
            EvidenceDraft(
                source="user",
                source_authority="historical_profile",
                kind="fact",
                label="Savings-rate target",
                display_value="15%",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("15"),
                    dimension="percentage",
                    canonical_unit="percent",
                    semantic_role="policy_threshold",
                ),
                source_revision="profile-v1",
                locator="profile.savings_rate_target",
            )
        ],
    )[0]
    replayed = AttributionRunSnapshot.model_validate_json(
        origin.freeze().model_dump_json()
    )

    current = AttributionRun.open(run_id="run-policy-current", session_id="session-a")
    (imported_target,) = current.import_snapshot(
        replayed,
        evidence_ids=(target.evidence_id,),
    )
    scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-current",
            "entity_scope": "ledger:ledger-current",
            "range": "2026-07",
        }
    )
    income = current.ingest_tool_result(
        call_id="call-current-income",
        tool_name="quant_get_cashflow",
        drafts=[
            EvidenceDraft(
                source="quant",
                kind="fact",
                label="Monthly income",
                display_value="HKD 40,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("40000"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="cashflow-v1",
                locator="cashflow.income",
                metadata={
                    "scope_payload": canonical_scope_payload(scope),
                    "scope_fingerprint": scope["scope_fingerprint"],
                },
            )
        ],
    )[0]
    composed_scope = scope_payload_with_fingerprint(
        {
            "scope_kind": "formula_composition",
            "ledger_id": "ledger-current",
            "input_scopes": [canonical_scope_payload(scope)],
            "unscoped_parameters": ["policy_threshold"],
        }
    )
    output = current.ingest_tool_result(
        call_id="call-current-formula",
        tool_name="quant_eval_formula",
        drafts=[
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Savings target",
                display_value="HKD 6,000.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("6000"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="formula-v1",
                locator="results.0.computed",
                metadata={
                    "scope_payload": canonical_scope_payload(composed_scope),
                    "scope_fingerprint": composed_scope["scope_fingerprint"],
                },
                derivation=DecimalExpressionDerivationDraft(
                    expression="x0 * x1",
                    inputs=(
                        EvidenceDerivationInput(evidence_id=income.evidence_id),
                        EvidenceDerivationInput(evidence_id=imported_target.evidence_id),
                    ),
                ),
            )
        ],
    )[0]
    snapshot = current.freeze()

    assert snapshot.evidence[0].quantity is not None
    assert snapshot.evidence[0].quantity.semantic_role == "policy_threshold"
    assert snapshot.evidence[-1].metadata["scope_payload"]["ledger_id"] == (
        "ledger-current"
    )
    assert snapshot.formulas[-1].input_evidence_ids == (
        income.evidence_id,
        target.evidence_id,
    )
    assert snapshot.formulas[-1].output_evidence_id == output.evidence_id


def test_graph_hash_rejects_legacy_defaults_and_authenticates_new_semantics() -> None:
    run = AttributionRun.open(run_id="run-legacy", session_id="session-legacy")
    handle = run.ingest_tool_result(
        call_id="call-legacy",
        tool_name="ledger",
        drafts=[_cash_balance_draft(locator="accounts.cash.balance")],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Cash is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    legacy = answer.attribution.model_dump(mode="json")
    for item in legacy["evidence"]:
        item.pop("source_authority")
        item.pop("presentations")
        item.pop("literal")
        if item["quantity"] is not None:
            item["quantity"].pop("semantic_key")
            item["quantity"].pop("semantic_role")
    legacy["graph_hash"] = _payload_hash(
        {key: value for key, value in legacy.items() if key != "graph_hash"}
    )

    with pytest.raises(ValidationError, match="hash mismatch"):
        AttributionGraphSnapshot.model_validate_json(json.dumps(legacy))

    legacy["evidence"][0]["source_authority"] = "historical_profile"
    with pytest.raises(ValidationError, match="hash mismatch"):
        AttributionGraphSnapshot.model_validate_json(
            json.dumps(legacy, ensure_ascii=False)
        )

    authenticated_role = answer.attribution.model_dump(mode="json")
    authenticated_role["evidence"][0]["quantity"]["semantic_role"] = "policy_threshold"
    with pytest.raises(ValidationError, match="hash mismatch"):
        AttributionGraphSnapshot.model_validate_json(
            json.dumps(authenticated_role, ensure_ascii=False)
        )


def _payload_hash(payload: object) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _cash_balance_draft(*, locator: str) -> EvidenceDraft:
    return EvidenceDraft(
        source="ledger",
        kind="fact",
        label="Cash balance",
        display_value="HKD 10,000.00",
        quantity=CanonicalQuantity(
            decimal_value=Decimal("10000.00"),
            dimension="currency",
            canonical_unit="HKD",
            currency="HKD",
        ),
        source_revision="ledger:42",
        locator=locator,
    )


def test_evidence_occurrence_coordinates_do_not_collide_or_hash(monkeypatch):
    import vestry.attribution.contracts as contracts

    def unexpected_hash(_value):
        raise AssertionError("An occurrence identity needs no content digest")

    monkeypatch.setattr(contracts, "canonical_json_hash", unexpected_hash)
    coordinates = [
        ("a:b", "c", 0),
        ("a", "b:c", 0),
        ("a", "b:c", 1),
        ("a%3Ab", "c", 0),
        ("a_b", "c", 0),
        ("a", "b_c", 0),
        ("运行", "调用", 0),
    ]
    ids = [
        EvidenceIdentity.from_parts(run_id=r, call_id=c, ordinal=i).evidence_id
        for r, c, i in coordinates
    ]
    assert len(set(ids)) == len(coordinates)
    assert (
        EvidenceIdentity.from_parts(run_id="a:b", call_id="c", ordinal=0).evidence_id
        == ids[0]
    )
