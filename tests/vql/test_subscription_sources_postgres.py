"""Calendar relations use source SQL and retain every selected field's proof."""

import json
import os
import time
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_native_sources_postgres import replay
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
)

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.fixture
async def calendar_case(card_case):
    ids = [uuid4() for _ in range(2000)]
    revisions = [uuid4() for _ in ids]
    transactions = await write(card_case, [payload(card_case, i) for i in range(2)])
    async with session_scope() as session:
        session.add_all(
            [
                SubscriptionModel(
                    id=identifier,
                    ledger_id=card_case["ledger"],
                    name=f"Plan {index:04}",
                    amount=Decimal("10.25"),
                    currency="HKD",
                    account_id=UUID(card_case["cash"]),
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
                    id=revision,
                    subscription_id=identifier,
                    frequency="weekly" if index < 20 else "monthly",
                    subscription_date=date(2026, 10, 1),
                    effective_from=date(2026, 10, 1),
                    timezone="Asia/Hong_Kong",
                )
                for index, (identifier, revision) in enumerate(
                    zip(ids, revisions, strict=True)
                )
            ]
        )
        session.add_all(
            [
                SubscriptionPauseModel(
                    subscription_id=identifier,
                    paused_from=date(2026, 10, 5),
                    resumed_on=None if index < 5 else date(2026, 10, 17),
                )
                for index, identifier in enumerate(ids[:10])
            ]
        )
        await session.flush()
        session.add_all(
            [
                SubscriptionOccurrenceBindingModel(
                    subscription_id=ids[index],
                    schedule_revision_id=revisions[index],
                    occurrence_key=f"{revisions[index]}:2026-10-01",
                    due_date=date(2026, 10, 1),
                    transaction_id=transaction.id,
                )
                for index, transaction in enumerate(transactions)
            ]
        )
    return card_case, ids


async def test_calendar_filter_join_group_captures_only_selected_members(
    calendar_case, monkeypatch
):
    case, ids = calendar_case

    def no_dto(*_args, **_kwargs):
        raise AssertionError("Native calendar queries must not load/rebind inventories")

    for path in (
        "vestry.application.services.ledger_reads.LedgerReadService.subscriptions_summary",
        "vestry.ledger.repositories.subscription.LedgerSubscriptionRepository.list",
        "vestry.postgres_relations.PostgresRelations.bind_values",
    ):
        monkeypatch.setattr(path, no_dto)
    engine = build_domain_engine(case["transactions"]._market_data_provider)
    db = await initialize_ledger_engine()
    statements = []

    def observed(_conn, _cursor, sql, _params, _context, _many):
        statements.append(sql)

    event.listen(db.sync_engine, "before_cursor_execute", observed)
    started = time.perf_counter()
    try:
        bundle = await engine.execute(
            {
                "queries": [
                    {
                        "name": view,
                        "domain": "subscription",
                        "view": view,
                        "parameters": {"as_of": "2026-10-17", "active_only": False},
                    }
                    for view in ("schedule", "pauses", "bindings")
                ],
                "joins": [
                    {
                        "name": "joined",
                        "left": "schedule",
                        "right": "pauses",
                        "on": {"subscription_id": "subscription_id"},
                        "cardinality": "one_to_many",
                    }
                ],
                "views": [
                    {
                        "name": "selected",
                        "source": "joined",
                        "where": [{"field": "left.frequency", "value": "weekly"}],
                        "columns": [
                            "left.subscription_id",
                            "left.frequency",
                            "right.pause_id",
                            "right.paused_from",
                            "right.resumed_on",
                        ],
                    },
                    {
                        "name": "counts",
                        "source": "selected",
                        "group_by": ["left.frequency"],
                        "aggregates": [{"name": "contracts", "op": "count"}],
                    },
                ],
                "outputs": ["selected", "counts", "bindings"],
            }
        )
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observed)
    elapsed_ms = (time.perf_counter() - started) * 1000
    results = scalar_datasets(bundle)
    selected = results["selected"]["rows"]
    assert {r["left.subscription_id"] for r in selected} == set(map(str, ids[:20]))
    # A missing right record has no source cell; a recorded open pause owns a
    # null resumed_on cell. Keep these distinct in the evidence contract.
    assert sum("right.pause_id" in r for r in selected) == 10
    assert sum(r.get("right.resumed_on") == "2026-10-17" for r in selected) == 5
    assert (
        sum("right.resumed_on" in r and r["right.resumed_on"] is None for r in selected)
        == 5
    )
    assert results["counts"]["rows"] == [
        {"left.frequency": "weekly", "contracts": "20"}
    ]
    assert len(results["bindings"]["rows"]) == 2
    sources = {s["producer"]: s for s in bundle["sources"]}
    assert len(sources["subscription.schedule"]["data"]["items"]) == 20
    assert len(sources["subscription.pauses"]["data"]["items"]) == 10
    assert len(sources["subscription.bindings"]["data"]["items"]) == 2
    sql = [
        statement for statement in statements if statement.startswith("WITH source_")
    ]
    assert len(sql) == 1
    assert "subscription_schedule_revisions" in sql[0]
    assert "subscription_pauses" in sql[0]
    assert "subscription_occurrence_bindings" in sql[0]
    proof = replay(bundle)
    print(
        json.dumps(
            {
                "contracts": 2000,
                "selected": 20,
                "elapsed_ms": elapsed_ms,
                "sql": sql,
                "proof": proof.model_dump(mode="json"),
            }
        )
    )

    # The resume day is active; open pauses stay excluded. Full results are not
    # paginated or truncated, and every field remains independently replayable.
    active = await engine.execute(
        {
            "queries": [
                {
                    "name": "all",
                    "domain": "subscription",
                    "view": "schedule",
                    "parameters": {"as_of": "2026-10-17", "active_only": True},
                }
            ]
        }
    )
    assert active["items"]["all"]["row_count"] == 1995
    active_ids = {r["subscription_id"] for r in scalar_datasets(active)["all"]["rows"]}
    assert active_ids == set(map(str, ids[5:]))
    replay(active)
