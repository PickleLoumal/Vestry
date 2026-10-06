import json
from decimal import Decimal

import pytest

from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.orchestrator.tools.model_projection import project_subscriptions_for_model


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
    charge = projected["subscriptions"][0]["current_charge"]
    charge_handle = next(
        handle
        for handle in handles
        if references.reference_for_evidence_id(handle.evidence_id) == charge["ref"]
    )
    evidence_item = items[charge_handle.evidence_id]

    assert projected["subscriptions"][0]["frequency"] == "monthly"
    assert charge["value_marker"] == f"[148.00 HKD/month](value:{charge['ref']})"
    assert charge["per_unit"] == "month"
    assert projected["count"]["value_marker"] == (
        f"[1](value:{projected['count']['ref']})"
    )
    projected_item = projected["subscriptions"][0]
    assert projected_item["active"] is True
    assert projected_item["auto_post"] is False
    assert projected_item["next_due_date"] == "2026-10-20"
    assert projected_item["category_id"] == "category-software"
    assert projected_item["schedule"] == source["subscriptions"][0]["schedule"]
    assert (
        projected_item["pause_intervals"]
        == source["subscriptions"][0]["pause_intervals"]
    )
    assert projected_item["version"] == 4
    assert evidence_item.quantity is not None
    assert evidence_item.quantity.decimal_value == Decimal("148.00")
    assert evidence_item.quantity.per_unit == "month"
    assert evidence_item.quantity.entity_scope == "subscription:sub-adobe"
    projected_total = projected["frequency_currency_totals"][0]
    assert projected_total["active"] is True
    assert projected_total["frequency"] == "monthly"
    assert projected_total["currency"] == "HKD"
    assert projected_total["count"]["value_marker"] == (
        f"[1](value:{projected_total['count']['ref']})"
    )
    assert projected_total["amount"]["ref"].startswith("v")
    assert projected_total["amount"]["value_marker"] == (
        f"[148.00 HKD/month](value:{projected_total['amount']['ref']})"
    )
    assert "formula_value" not in json.dumps(projected)
    assert "decimal_value" not in json.dumps(projected)
    assert evidence_item.quantity is not None
    assert evidence_item.quantity.per_unit == "month"
    assert evidence_item.quantity.entity_scope == "subscription:sub-adobe"
