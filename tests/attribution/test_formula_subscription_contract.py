import json
from decimal import Decimal

import pytest

from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.references import (
    EvidenceRecordIndex,
    ModelEvidenceReferenceIndex,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.model_projection import project_subscriptions_for_model


def test_regular_installment_payment_has_cadence_but_debt_and_final_payment_do_not():
    from vestry.agents.ledger.evidence import extract_installments_read_evidence

    observations = extract_installments_read_evidence(
        {
            "total": 1,
            "items": [
                {
                    "id": "plan",
                    "name": "Plan",
                    "account_id": "card",
                    "status": "active",
                    "frequency": "monthly",
                    "progress_basis": "schedule",
                    "currency": "HKD",
                    "regular_payment_amount": "100",
                    "final_payment_amount": "95",
                    "remaining_amount": "395",
                }
            ],
        }
    )
    by_locator = {o.locator: o for o in observations}
    assert by_locator["items.0.regular_payment_amount"].per_unit == "month"
    assert by_locator["items.0.final_payment_amount"].per_unit is None
    assert by_locator["items.0.remaining_amount"].per_unit is None


@pytest.mark.parametrize(
    "tool_name", ["ledger_subscriptions_read", "subscription_search"]
)
def test_subscription_projection_groups_alias_with_cadence(tool_name: str) -> None:
    source = {
        "subscriptions": [
            {
                "id": "sub-adobe",
                "name": "Adobe Photography Plan",
                "amount": 148.0,
                "currency": "HKD",
                "frequency": "monthly",
                "source_url": "https://www.adobe.com/pricing",
                "account_id": "account-card",
                "account_name": "Card",
                "card_network": "visa",
                "card_last4": "1234",
                "tags": [],
                "auto_post": False,
                "active": True,
            }
        ],
        "count": 1,
        "active_only": True,
        "frequency_currency_totals": [
            {
                "active": True,
                "frequency": "monthly",
                "currency": "HKD",
                "amount": 148.0,
                "count": 1,
            }
        ],
        "duplicate_groups": [],
    }
    source["subscriptions"][0].update(
        {
            "next_due_date": "2026-10-20",
            "category_id": "category-software",
            "category": "Apps / Productivity",
            "version": 4,
            "schedule": {"frequency": "monthly", "subscription_date": "2026-01-20"},
            "pause_intervals": [{"start": "2026-08-01", "end": "2026-08-31"}],
        }
    )
    if tool_name == "subscription_search":
        source["subscriptions"][0].pop("frequency")
        source.pop("duplicate_groups")
    attached = _attach_evidence(tool_name, source)
    run = AttributionRun.open(run_id="run-subscription", session_id="session-sub")
    drafts = [
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    ]
    handles = run.ingest_tool_result(
        call_id="call-subscriptions",
        tool_name=tool_name,
        drafts=drafts,
    )
    snapshot = run.freeze()
    items = {item.evidence_id: item for item in snapshot.evidence}
    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    materialized = {
        **attached,
        "evidence": [
            {
                **MaterializedToolEvidence(
                    model_ref=references.reference_for_evidence_id(handle.evidence_id),
                    handle=handle,
                    item=items[handle.evidence_id],
                ).model_dump(mode="json"),
            }
            for handle in handles
        ],
    }

    projected = project_subscriptions_for_model(materialized)
    category = projected["subscriptions"][0]["category"]
    assert category["value_marker"] == value_anchor(
        category["ref"], "Apps / Productivity"
    )
    charge = projected["subscriptions"][0]["current_charge"]
    charge_handle = next(
        handle
        for handle in handles
        if references.reference_for_evidence_id(handle.evidence_id) == charge["ref"]
    )
    evidence_item = items[charge_handle.evidence_id]

    frequency = projected["subscriptions"][0]["frequency"]
    assert frequency["value_marker"] == value_anchor(frequency["ref"], "monthly")
    if tool_name == "subscription_search":
        assert frequency == projected["subscriptions"][0]["schedule"]["frequency"]
    assert charge["value_marker"] == value_anchor(
        charge["ref"], charge_handle.display_value
    )
    assert "display_value" not in charge
    assert charge["per_unit"] == "month"
    assert projected["count"]["value_marker"] == (
        value_anchor(projected["count"]["ref"], "1")
    )
    projected_item = projected["subscriptions"][0]
    for field, value in (
        ("active", "true"),
        ("auto_post", "false"),
        ("next_due_date", "2026-10-20"),
        ("name", "Adobe Photography Plan"),
    ):
        cell = projected_item[field]
        assert cell["value_marker"] == value_anchor(cell["ref"], value)
    records = EvidenceRecordIndex.from_snapshot(snapshot).records
    assert len(records) == 1
    assert records[0].record_id == "sub-adobe"
    assert {field.field_id for field in records[0].fields} >= {
        "name",
        "amount",
        "active",
        "next_due_date",
        "auto_post",
    }
    assert all(
        field.evidence.origin_call_id == "call-subscriptions"
        for field in records[0].fields
    )
    assert projected_item["category_id"] == "category-software"
    for field, value in source["subscriptions"][0]["schedule"].items():
        cell = projected_item["schedule"][field]
        assert cell["value_marker"] == value_anchor(cell["ref"], value)
    assert (
        projected_item["pause_intervals"]
        == source["subscriptions"][0]["pause_intervals"]
    )
    assert projected_item["version"] == 4
    assert evidence_item.quantity is not None
    assert evidence_item.quantity.decimal_value == Decimal("148.00")
    assert evidence_item.quantity.per_unit == "month"
    assert evidence_item.quantity.entity_scope == "subscription:sub-adobe"
    # Reuse the producer's reconciled groups instead of asking the model to
    # reconstruct their membership and counts from individual records.
    group = projected["frequency_currency_totals"][0]
    assert group["amount"]["per_unit"] == "month"
    assert group["amount"]["unit"] == "HKD"
    assert group["count"]["value_marker"] == value_anchor(group["count"]["ref"], "1")
    assert source["frequency_currency_totals"][0]["amount"] == 148.0
    assert "formula_value" not in json.dumps(projected)
    assert "decimal_value" not in json.dumps(projected)
    assert evidence_item.quantity is not None
    assert evidence_item.quantity.per_unit == "month"
    assert evidence_item.quantity.entity_scope == "subscription:sub-adobe"
