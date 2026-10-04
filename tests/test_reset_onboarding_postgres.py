"""Reset regression against real schemas in a newly created, disposable database.

Set VESTRY_TEST_RAG_POSTGRES_DSN to a PostgreSQL server with
CREATE DATABASE permission. Application rows in that database are never touched.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import asyncpg
import pytest

from scripts import reset_onboarding
from vestry.automation.events import AutomationDomainEvent
from vestry.automation.postgres import PostgresAutomationStore
from vestry.automation.service import AutomationService
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.tenancy import ledger_owner_scope


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize("has_automation", [False, True])
async def test_reset_removes_events_and_deliveries_only_for_target_owner(
    has_automation: bool,
) -> None:
    admin_dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN", "").strip()
    if not admin_dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for reset integration")

    database = f"vestry_reset_test_{uuid4().hex}"
    admin = await asyncpg.connect(admin_dsn, timeout=5.0)
    memory = None
    try:
        await admin.execute(f'CREATE DATABASE "{database}" TEMPLATE template0')
        parsed = urlsplit(admin_dsn)
        dsn = urlunsplit(parsed._replace(path=f"/{database}"))
        memory = RuntimeStore(
            dsn=dsn,
        )
        await memory.initialize()

        store = PostgresAutomationStore(memory=memory)
        now = datetime.now(UTC)
        service = AutomationService(store=store, clock=lambda: now)
        owner = str(reset_onboarding.TARGET_AUTH_USER_ID)
        other_owner = "other-reset-test-user"
        for user_id in (owner, other_owner):
            with ledger_owner_scope(user_id):
                async with memory._connection() as connection:
                    await connection.execute(
                        "INSERT INTO memory.chat_suggestions (user_id) VALUES ($1)",
                        user_id,
                    )
                if has_automation:
                    await service.create_automation(
                        user_id=user_id,
                        name="Purchase follow-up",
                        instruction="Review the matching purchase.",
                        triggers={
                            "version": 1,
                            "root": {
                                "kind": "event",
                                "event_type": "ledger.transaction.created",
                                "condition": {
                                    "op": "compare",
                                    "field": "description",
                                    "operator": "contains",
                                    "value": "Test purchase",
                                },
                                "coalesce_seconds": 300,
                            },
                        },
                    )
                runs = await store.ingest_event(
                    AutomationDomainEvent(
                        id=uuid4(),
                        user_id=user_id,
                        event_type="ledger.transaction.created",
                        source_ref="transaction:reset-test",
                        occurred_at=now,
                        payload={"description": "Test purchase"},
                    )
                )
                assert len(runs) == int(has_automation)

        inventory = await reset_onboarding.inspect_rag(dsn, owner)
        assert inventory.owned_counts["memory.automation_events.user_id"] == 1
        async with memory._connection() as connection:
            other_before = await reset_onboarding._runtime_owned_counts(
                connection, other_owner
            )
            deliveries_before = await connection.fetchval(
                "SELECT COUNT(*) FROM memory.automation_event_deliveries"
            )
            assert deliveries_before == 2 * int(has_automation)

        deleted = await reset_onboarding.reset_rag(dsn, owner, inventory)
        assert deleted["memory.automation_events"] == 1
        assert (await reset_onboarding.inspect_rag(dsn, owner)).owned_counts == {}
        async with memory._connection() as connection:
            assert (
                await reset_onboarding._runtime_owned_counts(connection, other_owner)
                == other_before
            )
            assert await connection.fetchval(
                "SELECT COUNT(*) FROM memory.automation_event_deliveries"
            ) == int(has_automation)

        # Repeating a completed reset must also converge to empty.
        empty = await reset_onboarding.inspect_rag(dsn, owner)
        await reset_onboarding.reset_rag(dsn, owner, empty)
        assert (await reset_onboarding.inspect_rag(dsn, owner)).owned_counts == {}
    finally:
        if memory is not None:
            await memory.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
        await admin.close()
