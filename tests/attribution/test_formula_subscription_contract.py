from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.vql.observation_storage import observation_records


def test_regular_installment_payment_has_cadence_but_debt_and_final_payment_do_not():
    from vestry.application.services.ledger_evidence import (
        extract_installments_read_evidence,
    )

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


@pytest.mark.asyncio
async def test_subscription_projection_groups_alias_with_cadence() -> None:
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
    from dataclasses import replace

    from tests.vql.test_domain_protocol import materialize, restored_rows
    from vestry.application.services.vql import build_catalog
    from vestry.vql.catalog import Catalog
    from vestry.vql.engine import DomainQueryEngine

    async def read(_args):
        return source

    relation = replace(build_catalog(None).resolve("subscription"), execute=read)
    result = await DomainQueryEngine(
        Catalog([relation]), session_scope=relational_session
    ).execute(
        {
            "queries": [
                {
                    "name": "subscriptions",
                    "domain": "subscription",
                    "parameters": {"as_of": "2026-10-14"},
                }
            ],
            "outputs": ["subscriptions"],
        }
    )
    snapshot, projected = materialize(result)
    values = restored_rows(projected, "subscriptions")[0]
    assert values["amount"]["per_unit"] == "month"
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    frequency = index.evidence_for_reference(values["frequency"]["ref"])
    assert frequency.literal.lexical_value == values["frequency"]["value"] == "monthly"
    amount = next(
        e for e in snapshot.evidence if e.locator.endswith("subscriptions.0.amount")
    )
    assert amount.quantity.decimal_value == Decimal("148.00")
    assert amount.quantity.per_unit == "month"
    assert amount.quantity.entity_scope == "subscription:sub-adobe"
    assert any(
        o["locator"].endswith("schedule.subscription_date")
        for o in observation_records(result)
    )
    assert any(
        e.locator.endswith("subscriptions.0.next_due_date") for e in snapshot.evidence
    )
    assert (
        result["sources"][0]["data"]["frequency_currency_totals"]
        == source["frequency_currency_totals"]
    )
