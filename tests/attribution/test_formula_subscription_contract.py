import json

from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.model_projection import project_subscriptions_for_model


def test_subscription_projection_groups_alias_with_cadence() -> None:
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
                "frequency": "monthly",
                "currency": "HKD",
                "amount": 148.0,
                "count": 1,
            }
        ],
        "duplicate_groups": [],
    }
    attached = _attach_evidence("ledger_subscriptions_read", source)
    run = AttributionRun.open(run_id="run-subscription", session_id="session-sub")
    drafts = [
        EvidenceDraft.model_validate_json(json.dumps(item))
        for item in attached["evidence"]
    ]
    handles = run.ingest_tool_result(
        call_id="call-subscriptions",
        tool_name="ledger_subscriptions_read",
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
    charge = projected["subscriptions"][0]["current_charge"]
    charge_handle = next(
        handle
        for handle in handles
        if references.reference_for_evidence_id(handle.evidence_id) == charge["ref"]
    )
    evidence_item = items[charge_handle.evidence_id]

    assert projected["subscriptions"][0]["frequency"] == "monthly"
    assert charge["value"] == "HKD 148.00"
    assert projected["count"]["value"] == "1"
    projected_total = projected["frequency_currency_totals"][0]
    assert projected_total["frequency"] == "monthly"
    assert projected_total["currency"] == "HKD"
    assert projected_total["count"]["value"] == "1"
    assert projected_total["amount"]["ref"].startswith("v")
    assert projected_total["amount"]["value"] == "HKD 148.00"
    assert evidence_item.quantity is not None
    assert evidence_item.quantity.per_unit == "month"
    assert evidence_item.quantity.entity_scope == "subscription:sub-adobe"
