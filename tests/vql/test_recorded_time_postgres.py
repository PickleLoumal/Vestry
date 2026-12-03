"""Two independent time coordinates over real immutable ledger revisions."""

import os
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from tests.vql.test_transaction_batch_postgres import payload
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import session_scope
from vestry.ledger.models import JournalEntryModel

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_journal_business_time_and_recorded_time_survive_revision_and_void(
    card_case,
):
    case = card_case
    created = await case["transactions"].create(
        payload(case, amount="10", notes="Original note", tags=["Daily Expenses", "original"])
    )
    transaction_id = created["transaction"]["id"]

    async def revisions():
        async with session_scope() as session:
            return (
                await session.scalars(
                    select(JournalEntryModel)
                    .where(JournalEntryModel.transaction_id == UUID(transaction_id))
                    .order_by(JournalEntryModel.created_at)
                )
            ).all()

    original = (await revisions())[0]
    changed = await case["transactions"].revise(
        transaction_id,
        {
            "amount": "25",
            "date": "2026-09-22",
            "notes": "Revised note",
            "tags": ["Daily Expenses", "revised"],
        },
    )
    assert changed["success"]
    predecessor, updated = await revisions()
    assert predecessor.status_changed_at == updated.created_at
    service = build_domain_engine(case["transactions"]._market_data_provider)

    async def query(known_at, day, view="default"):
        result = await service.execute(
            {
                "queries": [
                    {
                        "name": "facts",
                        "domain": "transaction",
                        "view": view,
                        "parameters": {"as_of": day, "known_at": known_at.isoformat()},
                    }
                ],
                "views": [
                    {
                        "name": "coverage",
                        "source": "facts",
                        "aggregates": [{"name": "count", "op": "count"}],
                    }
                ],
                "outputs": ["facts", "coverage"],
            }
        )
        rows = scalar_datasets(result)["facts"]["rows"]
        assert_proof(result, "coverage")
        if rows and view == "default":
            assert_proof(result, "facts")
        return rows

    assert (
        await query(original.created_at - timedelta(microseconds=1), "2026-09-22") == []
    )
    immediately_before = await query(
        updated.created_at - timedelta(microseconds=1), "2026-09-22"
    )
    assert [Decimal(row["amount"]) for row in immediately_before] == [10]
    historical = await query(original.created_at, "2026-09-21")
    assert len(historical) == 1 and Decimal(historical[0]["amount"]) == 10
    assert historical[0]["notes"] == "Original note"
    assert await query(updated.created_at, "2026-09-21") == []
    current = await query(updated.created_at, "2026-09-22")
    assert len(current) == 1 and Decimal(current[0]["amount"]) == 25
    assert current[0]["notes"] == "Revised note"
    tags = await query(original.created_at, "2026-09-22", "tags")
    assert "original" in [r["tag"] for r in tags]
    assert "revised" not in [r["tag"] for r in tags]

    assert await case["transactions"].void(transaction_id)
    voided = (await revisions())[-1]
    assert await query(voided.status_changed_at, "2026-09-22") == []
    historical = await query(updated.created_at, "2026-09-22")
    assert len(historical) == 1 and Decimal(historical[0]["amount"]) == 25

    restored = await case["transactions"].restore(
        transaction_id, expected_journal_entry_id=str(voided.id)
    )
    assert restored["success"]
    latest = (await revisions())[-1]
    assert await query(voided.status_changed_at, "2026-09-22") == []
    active = await query(latest.created_at, "2026-09-22")
    assert len(active) == 1 and Decimal(active[0]["amount"]) == 25
    original_again = await query(original.created_at, "2026-09-22")
    assert len(original_again) == 1 and Decimal(original_again[0]["amount"]) == 10
