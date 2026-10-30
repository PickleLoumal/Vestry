"""Only explicit field identities bind; adjacent record text is not repaired."""

from decimal import Decimal

import pytest

from vestry.attribution.contracts import (
    CanonicalLiteral,
    CanonicalQuantity,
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
@pytest.mark.parametrize("explicit_fields", [True, False])
def test_only_explicit_fields_bind_in_a_record(table, explicit_fields):
    run = AttributionRun.open(run_id="r", session_id="s")
    record(run, "sub", "sub-1", "Service", account_id="card-1")
    record(run, "account", "card-1", "Card", entity_type="account")
    record(run, "unrelated", "sub-2", "Other Service", account_id="card-2")
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    selected = refs.reference_for_evidence_id(snapshot.evidence[0].evidence_id)
    name = "Service"
    account = "Card"
    if explicit_fields:
        name = (
            "[value:"
            + refs.reference_for_evidence_id(snapshot.evidence[1].evidence_id)
            + "]"
        )
        account = (
            "[value:"
            + refs.reference_for_evidence_id(snapshot.evidence[3].evidence_id)
            + "]"
        )
    text = f"{name} [100 HKD](value:{selected}) {account}, Other Service"
    if table:
        text = (
            "| Name | Amount | Account | Other |\n|---|---|---|---|\n"
            f"| {name} | [100 HKD](value:{selected}) | {account} | Other Service |"
        )
    answer = _compile_answer_for_delivery(
        draft=text, snapshot=snapshot, visibility="user"
    )
    bound = {b.evidence_id for e in answer.attribution.edges for b in e.bindings}
    assert (snapshot.evidence[1].evidence_id in bound) is explicit_fields
    assert (snapshot.evidence[3].evidence_id in bound) is explicit_fields
    assert snapshot.evidence[5].evidence_id not in bound
    assert "Service" in answer.document.plain_text
    assert "Card" in answer.document.plain_text
    # This remains structural attribution, not certification of surrounding prose.
    if not explicit_fields:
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
        answer = _compile_answer_for_delivery(
            draft=text, snapshot=snapshot, visibility="user"
        )
        bound = {b.evidence_id for e in answer.attribution.edges for b in e.bindings}
        assert not bound.intersection(i.evidence_id for i in snapshot.evidence[2:])
        if "value:" not in text:
            assert not bound
