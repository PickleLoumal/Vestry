"""Selected record fields bind without global equal-label/number guessing."""

from decimal import Decimal

import pytest

from vestry.attribution.contracts import (
    CanonicalLiteral,
    CanonicalQuantity,
    DecimalExpressionDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
    LiteralSemanticKey,
)
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.runtime.loop.execution import _compile_answer_for_delivery


def record(run, call, record_id, name, *, account_id=None, entity_type="subscription"):
    fields = ("amount", "name")
    run.ingest_tool_result(
        call_id=call,
        tool_name="ledger",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=field,
                display_value=value,
                locator=f"items.0.{field}",
                source_revision=f"{call}-revision",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(100),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                )
                if field == "amount"
                else None,
                literal=CanonicalLiteral(
                    lexical_value=value,
                    datatype="string",
                    semantic_key=LiteralSemanticKey(
                        field_id=f"{entity_type}_name",
                        entity_id=f"{entity_type}:{record_id}",
                    ),
                )
                if field == "name"
                else None,
                metadata={
                    "entity_type": entity_type,
                    "account_id": account_id,
                    "authoring_record": {
                        "schema_id": f"ledger.{entity_type}.v1",
                        "record_id": record_id,
                        "field_id": field,
                        "field_label": field,
                        "field_order": i,
                        "required_field_ids": fields,
                    },
                },
            )
            for i, (field, value) in enumerate(
                zip(fields, ("100 HKD", name), strict=True)
            )
        ),
    )


@pytest.mark.parametrize("table", [True, False])
def test_explicit_amount_anchors_exact_record_and_foreign_key_fields(table):
    run = AttributionRun.open(run_id="r", session_id="s")
    record(run, "sub", "sub-1", "Service", account_id="card-1")
    record(run, "account", "card-1", "Card", entity_type="account")
    record(run, "unrelated", "sub-2", "Other Service", account_id="card-2")
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    selected = refs.reference_for_evidence_id(snapshot.evidence[0].evidence_id)
    text = f"Service [100 HKD](value:{selected}) Card, Other Service"
    if table:
        text = (
            "| Name | Amount | Account | Other |\n|---|---|---|---|\n"
            f"| Service | [100 HKD](value:{selected}) | Card | Other Service |"
        )
    answer, _ = _compile_answer_for_delivery(
        draft=text, snapshot=snapshot, visibility="user"
    )
    bound = {b.evidence_id for e in answer.attribution.edges for b in e.bindings}
    assert snapshot.evidence[1].evidence_id in bound
    assert snapshot.evidence[3].evidence_id in bound
    assert snapshot.evidence[5].evidence_id not in bound
    assert "Service" in answer.document.plain_text
    assert "Card" in answer.document.plain_text
    # This remains structural attribution, not certification of surrounding prose.
    assert not any(
        a.status == "verified_direct" for a in answer.attribution.assessments
    )


def test_unselected_same_amount_wrong_account_and_conflicting_name_stay_unbound():
    run = AttributionRun.open(run_id="r", session_id="s")
    record(run, "sub", "sub-1", "Service", account_id="card-1")
    record(run, "account", "card-1", "Original", entity_type="account")
    record(run, "updated", "card-1", "Renamed", entity_type="account")
    record(run, "wrong", "card-2", "Wrong", entity_type="account")
    snapshot = run.freeze()
    for text in (
        "Service costs 100 HKD on Wrong.",
        "Service [100 HKD](value:v1) on Original, Renamed and Wrong.",
    ):
        answer, _ = _compile_answer_for_delivery(
            draft=text, snapshot=snapshot, visibility="user"
        )
        bound = {b.evidence_id for e in answer.attribution.edges for b in e.bindings}
        assert not bound.intersection(i.evidence_id for i in snapshot.evidence[2:])
        if "value:" not in text:
            assert not bound


@pytest.mark.parametrize("aggregate", [False, True])
def test_derived_amount_selects_only_one_source_record(aggregate):
    from vestry.attribution.contracts import EvidenceHandle

    run = AttributionRun.open(run_id="r", session_id="s")
    record(run, "sub", "sub-1", "Service", account_id="card-1")
    record(run, "account", "card-1", "Card", entity_type="account")
    record(run, "other", "sub-2", "Other", account_id="card-2")
    source = run.freeze()
    inputs = (
        (source.evidence[0], source.evidence[4]) if aggregate else (source.evidence[0],)
    )
    run.ingest_tool_result(
        call_id="calc",
        tool_name="analysis_exec",
        drafts=(
            EvidenceDraft(
                source="calc",
                kind="calculation",
                label="Monthly",
                display_value="200 HKD",
                locator="values.0.value",
                source_revision="calc",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(200),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                derivation=DecimalExpressionDerivationDraft(
                    expression="x0+x1" if aggregate else "x0*2",
                    inputs=tuple(
                        EvidenceDerivationInput(
                            alias=EvidenceHandle.create(
                                evidence_id=item.evidence_id,
                                display_value=item.display_value,
                            ).alias
                        )
                        for item in inputs
                    ),
                ),
            ),
        ),
    )
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    selected = refs.reference_for_evidence_id(snapshot.evidence[-1].evidence_id)
    answer, _ = _compile_answer_for_delivery(
        draft=f"Service [200 HKD](value:{selected}) on Card.",
        snapshot=snapshot,
        visibility="user",
    )
    bound = {b.evidence_id for edge in answer.attribution.edges for b in edge.bindings}
    assert (source.evidence[1].evidence_id in bound) is not aggregate
    assert (source.evidence[3].evidence_id in bound) is not aggregate
