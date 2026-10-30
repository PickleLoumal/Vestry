"""Calendar collections load as sets across inventory and payment analytics."""

import os
from collections import Counter
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    SubscriptionModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_two_thousand_subscription_schedules_are_loaded_in_three_queries(
    card_case,
):
    case = card_case
    ids = [uuid4() for _ in range(2000)]
    async with session_scope() as session:
        session.add_all(
            [
                SubscriptionModel(
                    id=identifier,
                    ledger_id=case["ledger"],
                    name=f"Plan {index:04}",
                    amount=Decimal("10.25"),
                    currency="HKD",
                    account_id=UUID(case["cash"]),
                    tags=[],
                    auto_post=False,
                )
                for index, identifier in enumerate(ids)
            ]
        )
        await session.flush()
        session.add_all(
            [
                SubscriptionScheduleRevisionModel(
                    subscription_id=identifier,
                    frequency="monthly",
                    subscription_date=date(2026, 10, 1),
                    effective_from=date(2026, 10, 1),
                    timezone="Asia/Hong_Kong",
                )
                for identifier in ids
            ]
        )
        session.add_all(
            [
                SubscriptionPauseModel(
                    subscription_id=identifier, paused_from=date(2026, 10, 5)
                )
                for identifier in ids[:5]
            ]
        )

    repository = LedgerSubscriptionRepository(
        market_data_provider=case["transactions"]._market_data_provider
    )
    db = await initialize_ledger_engine()
    statements = []

    def observe(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(db.sync_engine, "before_cursor_execute", observe)
    try:
        results = await repository.list(as_of=date(2026, 10, 17), active_only=False)
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observe)
    assert len(results) == 2000
    assert sum(row["active"] for row in results) == 1995
    collections = Counter(
        table
        for statement in statements
        for table in (
            "subscription_schedule_revisions",
            "subscription_occurrence_bindings",
            "subscription_pauses",
        )
        if f"FROM {table}" in statement
    )
    assert list(collections.values()) == [1, 1, 1]
    assert len(statements) == 6  # Tenant context, ledger, contracts, three collections.
    by_id = {row["id"]: row for row in results}
    for identifier in (ids[0], ids[-1]):
        assert (
            await repository.get_by_id(str(identifier), as_of=date(2026, 10, 17))
            == by_id[str(identifier)]
        )

    payments = await repository.list_payment_occurrences(
        start=date(2026, 10, 17), end=date(2026, 11, 17), as_of=date(2026, 10, 17)
    )
    assert len(payments) == 1995
    assert all(p["due_date"] == "2026-11-01" for p in payments)
    async with session_scope() as session:
        analytics = LedgerAnalyticsRepository(
            market_data_provider=case["transactions"]._market_data_provider
        )
        projected = await analytics._subscription_payment_projections(
            session=session,
            ledger_id=case["ledger"],
            start=date(2026, 10, 17),
            end=date(2026, 11, 17),
        )
    assert projected == [(Decimal("10.25"), "HKD", date(2026, 11, 1))] * 1995
