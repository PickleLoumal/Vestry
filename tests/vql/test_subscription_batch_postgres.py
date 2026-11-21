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


async def test_subscription_editor_example_reads_one_contract_through_sdk(
    card_case, monkeypatch
):
    import asyncio
    import sys

    from tests.support.vql_publication import NativeRuntime
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.application.services.ledger_reads import LedgerReadService
    from vestry.application.services.vql import build_domain_engine
    from vestry.runtime.skills.registry import SkillRegistry
    from vestry.vql.sdk import ledger_client

    today = date(2026, 11, 17)
    provider = card_case["transactions"]._market_data_provider
    repository = LedgerSubscriptionRepository(market_data_provider=provider)
    contracts = await repository.apply_changes(
        [
            {
                "action": "create",
                "name": name,
                "amount": "88.00",
                "currency": "HKD",
                "account_id": card_case["cash"],
                "tags": [],
                "auto_post": False,
                "schedule": {
                    "frequency": "monthly",
                    "subscription_date": today,
                    "timezone": "Asia/Hong_Kong",
                },
            }
            for name in ("Selected", "Another")
        ],
        as_of=today,
    )
    selected_id = str(contracts[0]["id"])
    next_start = date(2026, 12, 20)
    await repository.apply_changes(
        [
            {
                "action": "update",
                "subscription_id": selected_id,
                "schedule_change": {
                    "frequency": "quarterly",
                    "timezone": "Europe/London",
                    "subscription_date": next_start,
                },
            }
        ],
        as_of=today,
    )

    async def unexpected_inventory(*_args, **_kwargs):
        pytest.fail("The documented ID lookup expanded the full subscription inventory")

    monkeypatch.setattr(
        LedgerReadService, "subscriptions_summary", unexpected_inventory
    )
    runtime = NativeRuntime(build_domain_engine(provider))
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    monkeypatch.setitem(sys.modules, "ledger_client", ledger_client)
    body = SkillRegistry.default().load_source_file_markdown(
        "subscription-editor", "lookup.md"
    )
    example = body.split("```python\n")[1].split("```")[0]
    scope = {"subscription_id": selected_id, "as_of": today.isoformat()}
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", str(await bridge.start()))
    try:
        await asyncio.to_thread(exec, example, scope)
    finally:
        await bridge.close()

    tables = scope["result"]["items"]
    assert tables.keys() == {"selected"}
    table = tables["selected"]
    assert table["row_count"].value == 1
    (row,) = table["rows"]
    assert row["id"].value == selected_id
    assert row["amount"].value == Decimal("88.00")
    assert row["amount"].ref
    assert row["schedule.frequency"].value == "quarterly"
    assert row["schedule.timezone"].value == "Europe/London"
    assert row["schedule.subscription_date"].value == next_start
    assert row["schedule.subscription_date"].ref
