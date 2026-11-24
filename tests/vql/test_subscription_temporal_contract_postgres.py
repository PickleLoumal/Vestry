"""Current accepted terms and dated pause observations are distinct coordinates."""

import os
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    SubscriptionModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
)
from vestry.query_session import QuerySession, query_session_scope
from vestry.vql.observation_storage import observation_records

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_current_terms_do_not_claim_observation_date_history(card_case):
    identifier = uuid4()
    async with session_scope() as session:
        session.add(
            SubscriptionModel(
                id=identifier,
                ledger_id=UUID(str(card_case["ledger"])),
                name="Accepted replacement",
                amount=Decimal("120"),
                currency="HKD",
                account_id=UUID(card_case["cash"]),
                auto_post=False,
            )
        )
        await session.flush()
        session.add_all(
            [
                SubscriptionScheduleRevisionModel(
                    subscription_id=identifier,
                    frequency=frequency,
                    subscription_date=start,
                    effective_from=start,
                    effective_until=end,
                    timezone="Asia/Hong_Kong",
                )
                for frequency, start, end in (
                    ("monthly", date(2026, 9, 1), date(2026, 11, 1)),
                    ("yearly", date(2026, 11, 1), None),
                )
            ]
        )
        session.add(
            SubscriptionPauseModel(
                subscription_id=identifier,
                paused_from=date(2026, 10, 10),
                resumed_on=date(2026, 10, 15),
            )
        )
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    relation = engine.catalog.resolve("subscription")
    assert relation.temporal_basis == "current_contract_with_dated_projection"
    assert "schedule.frequency" not in relation.columns
    for field in ("amount", "currency", "frequency"):
        assert relation.columns[field]["temporal_basis"] == "current_accepted_contract"
    assert (
        relation.columns["active"]["temporal_basis"]
        == "pause_intervals_at_observation_date"
    )
    assert (
        relation.columns["next_due_date"]["temporal_basis"]
        == "schedule_projection_at_observation_date"
    )
    with query_session_scope(QuerySession(), str(card_case["ledger"])):
        for day, active in (
            ("2026-10-05", True),
            ("2026-10-11", False),
            ("2026-10-16", True),
        ):
            for fields in (("amount", "frequency"), ("amount", "frequency", "active")):
                bundle = await engine.execute(
                    {
                        "queries": [
                            {
                                "name": "contracts",
                                "domain": "subscription",
                                "parameters": {"as_of": day, "active_only": False},
                            }
                        ],
                        "views": [
                            {
                                "name": "selected",
                                "source": "contracts",
                                "columns": list(fields),
                            }
                        ],
                        "outputs": ["selected"],
                    }
                )
                (row,) = scalar_datasets(bundle)["selected"]["rows"]
                assert Decimal(row["amount"]) == 120 and row["frequency"] == "yearly"
                if "active" in fields:
                    assert row["active"] is active
                amount = next(
                    o
                    for o in observation_records(bundle)
                    if o.get("locator") == "sources.0.data.subscriptions.0.amount"
                )
                assert amount["per_unit"] == "year"
                assert (
                    bundle["items"]["selected"]["columns"]["amount"]["temporal_basis"]
                    == "current_accepted_contract"
                )
                assert_proof(bundle, "selected")
