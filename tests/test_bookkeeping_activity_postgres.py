"""Real ledger projection, timezone boundaries, revisions and deletion."""

import os
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import event

from tests.test_credit_card_lifecycle_postgres import PROVIDER
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.business_date import actor_timezone_scope
from vestry.ledger.models import TransactionAggregateModel
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tenancy import ledger_owner_scope

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_booking_activity_uses_original_created_time_and_counts_transfer_once(
    card_case, monkeypatch
):
    c = card_case
    monkeypatch.setattr(
        "vestry.ledger.repositories.transaction.ledger_business_date",
        lambda **_kwargs: date(2026, 10, 4),
    )

    def booking_time(_mapper, _connection, target):
        target.created_at = datetime(2026, 10, 3, 16, 30, tzinfo=UTC)

    event.listen(TransactionAggregateModel, "before_insert", booking_time)
    try:
        expense = (
            await c["transactions"].create(
                {
                    "type": "expense",
                    "category_id": c["expense_category"],
                    "tags": ["Daily Expenses"],
                    "source_account_id": c["cash"],
                    "amount": "10",
                    "currency": "HKD",
                    "date": "2025-01-01",
                    "description": "Backdated booking",
                }
            )
        )["transaction"]
        (
            await c["transactions"].create(
                {
                    "type": "transfer",
                    "source_account_id": c["cash"],
                    "destination_account_id": c["card"],
                    "amount": "20",
                    "currency": "HKD",
                    "date": "2026-10-03",
                    "description": "Transfer",
                }
            )
        )["transaction"]
    finally:
        event.remove(TransactionAggregateModel, "before_insert", booking_time)
    with actor_timezone_scope("Asia/Hong_Kong"):
        response = await c["http"].get("/transactions/activity?days=3")
    assert response.status_code == 200, response.text
    assert response.json()["days"] == [
        {"date": "2026-10-02", "count": 0},
        {"date": "2026-10-03", "count": 0},
        {"date": "2026-10-04", "count": 2},
    ]
    revised = await c["transactions"].revise(
        expense["id"], {"description": "Edited booking"}
    )
    with actor_timezone_scope("UTC"):
        utc = await c["http"].get("/transactions/activity?days=3")
    assert utc.json()["days"][1]["count"] == 2
    assert sum(day["count"] for day in utc.json()["days"]) == 2
    deleted = await c["http"].delete(
        f"/transactions/{expense['id']}",
        params={
            "expected_journal_entry_id": revised["transaction"]["journal_entry_id"]
        },
    )
    assert deleted.status_code == 200, deleted.text
    with actor_timezone_scope("Asia/Hong_Kong"):
        after = await c["http"].get("/transactions/activity?days=3")
    assert after.json()["days"][-1]["count"] == 1
    with ledger_owner_scope(str(uuid4())), actor_timezone_scope("Asia/Hong_Kong"):
        other = await LedgerTransactionRepository(
            market_data_provider=PROVIDER
        ).bookkeeping_activity(days=3)
    assert all(day["count"] == 0 for day in other["days"])
    assert (await c["http"].get("/transactions/activity?days=367")).status_code == 422
