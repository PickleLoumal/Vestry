"""Set DML scaling, recurrence transitions and rollback on the real ledger database."""

import os
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from time import perf_counter

import pytest
from sqlalchemy import event

from tests.test_credit_card_lifecycle_postgres import (
    PROVIDER,
    TODAY,
)
from tests.test_credit_card_lifecycle_postgres import (
    card_case as _card_case,
)
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def measured(operation):
    engine = await initialize_ledger_engine()
    calls = Counter()

    def observe(_conn, _cursor, sql, _parameters, _context, _many):
        calls[sql.split()[0].upper()] += 1

    event.listen(engine.sync_engine, "before_cursor_execute", observe)
    start = perf_counter()
    try:
        result = await operation()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observe)
    metrics = {"seconds": round(perf_counter() - start, 4), "sql": dict(calls)}
    print(metrics)
    return result, metrics


@pytest.mark.parametrize("count", [1, 2000])
async def test_subscription_set_lifecycle(card_case, count):
    repo = LedgerSubscriptionRepository(market_data_provider=PROVIDER)
    created, metrics = await measured(
        lambda: repo.apply_changes(
            [
                {
                    "action": "create",
                    "name": f"Set {i}",
                    "amount": "10.25",
                    "currency": "HKD",
                    "account_id": card_case["cash"],
                    "tags": [],
                    "auto_post": False,
                    "schedule": {
                        "frequency": "monthly",
                        "subscription_date": TODAY,
                        "timezone": "Asia/Hong_Kong",
                    },
                }
                for i in range(count)
            ],
            as_of=TODAY,
        )
    )
    assert len(created) == count
    assert metrics["sql"] == {"SELECT": 3, "INSERT": 2}
    updated, metrics = await measured(
        lambda: repo.apply_changes(
            [
                {
                    "action": "update",
                    "subscription_id": row["id"],
                    "expected_version": row["version"],
                    "patch": {"amount": "15.75"},
                    "active": False,
                }
                for row in created
            ],
            as_of=TODAY,
        )
    )
    assert len(updated) == count and all(not row["active"] for row in updated)
    assert all(row["amount"] == Decimal("15.75") for row in updated)
    assert metrics["sql"].get("UPDATE") == 1 and metrics["sql"].get("INSERT") == 1
    resumed, metrics = await measured(
        lambda: repo.apply_changes(
            [
                {
                    "action": "update",
                    "subscription_id": row["id"],
                    "expected_version": row["version"],
                    "active": True,
                }
                for row in updated
            ],
            as_of=TODAY + timedelta(days=1),
        )
    )
    assert all(row["active"] for row in resumed)
    assert metrics["sql"].get("UPDATE") == 3
    removed, metrics = await measured(
        lambda: repo.apply_changes(
            [
                {
                    "action": "delete",
                    "subscription_id": row["id"],
                    "expected_version": row["version"],
                }
                for row in resumed
            ],
            as_of=TODAY + timedelta(days=1),
        )
    )
    assert len(removed) == count and all(row["deleted"] for row in removed)
    assert metrics["sql"].get("DELETE") == 1


@pytest.mark.parametrize("count", [1, 2000])
@pytest.mark.usefixtures("card_case")
async def test_category_set_lifecycle(count):
    repo = LedgerCategoryRepository()
    created, metrics = await measured(
        lambda: repo.create_many([{"name": f"Set category {i}"} for i in range(count)])
    )
    assert len(created) == count and metrics["sql"].get("INSERT") == 1
    changed, metrics = await measured(
        lambda: repo.apply_changes(
            [
                {"action": "update", "category_id": row["id"], "name": f"Updated {i}"}
                for i, row in enumerate(created)
            ]
        )
    )
    assert len(changed) == count and metrics["sql"].get("UPDATE") == 1
    assert all(row["name"] == f"Updated {i}" for i, row in enumerate(changed))
    deleted, metrics = await measured(
        lambda: repo.delete_many([row["id"] for row in changed])
    )
    assert deleted == count and metrics["sql"].get("DELETE") == 1
    assert not {row["id"] for row in changed} & {
        row["id"] for row in await repo.list_categories()
    }


async def test_subscription_failure_rolls_back_entire_set(card_case):
    repo = LedgerSubscriptionRepository(market_data_provider=PROVIDER)
    with pytest.raises(ValueError):
        await repo.apply_changes(
            [
                {
                    "action": "create",
                    "name": "valid",
                    "amount": "1.25",
                    "currency": "HKD",
                    "account_id": card_case["cash"],
                    "schedule": {
                        "frequency": "monthly",
                        "subscription_date": TODAY,
                        "timezone": "Asia/Hong_Kong",
                    },
                },
                {
                    "action": "create",
                    "name": "invalid",
                    "amount": "-1.25",
                    "currency": "HKD",
                    "account_id": card_case["cash"],
                    "schedule": {
                        "frequency": "monthly",
                        "subscription_date": TODAY,
                        "timezone": "Asia/Hong_Kong",
                    },
                },
            ],
            as_of=TODAY,
        )
    assert not await repo.list(as_of=TODAY)


@pytest.mark.usefixtures("card_case")
async def test_missing_category_rolls_back_other_removals():
    from uuid import uuid4

    repo = LedgerCategoryRepository()
    row = await repo.create(name="Retained after rejected set")
    with pytest.raises(ValueError, match="not found"):
        await repo.delete_many([row["id"], str(uuid4())])
    assert await repo.get_by_id(row["id"])
