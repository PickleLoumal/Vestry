from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import session_scope
from vestry.ledger.models import SubscriptionModel, SubscriptionScheduleRevisionModel
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.postgres_relations import PostgresRelations

card_case = _card_case


@pytest.mark.asyncio
@pytest.mark.parametrize("display_intermediate", [False, True])
async def test_intermediate_projection_matches_native_source_demand(
    card_case, monkeypatch, display_intermediate
):
    identifier = uuid4()
    async with session_scope() as session:
        session.add(
            SubscriptionModel(
                id=identifier,
                ledger_id=card_case["ledger"],
                name="Projected contract",
                amount=Decimal("10.25"),
                currency="HKD",
                account_id=UUID(card_case["cash"]),
                tags=[],
                auto_post=False,
            )
        )
        await session.flush()
        session.add(
            SubscriptionScheduleRevisionModel(
                id=uuid4(),
                subscription_id=identifier,
                frequency="monthly",
                subscription_date=TODAY,
                effective_from=TODAY,
                timezone="Asia/Hong_Kong",
            )
        )

    if not display_intermediate:

        def forbidden(*_args, **_kwargs):
            raise AssertionError("An unused display field cannot expand the source")

        monkeypatch.setattr(LedgerSubscriptionRepository, "list", forbidden)
        monkeypatch.setattr(PostgresRelations, "bind_values", forbidden)

    bundle = await build_domain_engine(
        card_case["transactions"]._market_data_provider
    ).execute(
        {
            "queries": [
                {
                    "name": "contracts",
                    "domain": "subscription",
                    "parameters": {"as_of": TODAY.isoformat()},
                }
            ],
            "views": [
                {
                    "name": "selected",
                    "source": "contracts",
                    "columns": ["name", "amount", "category_path"],
                },
                {
                    "name": "totals",
                    "source": "selected",
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                },
            ],
            "outputs": ["totals", *(["selected"] if display_intermediate else [])],
        }
    )
    data = scalar_datasets(bundle)
    assert Decimal(data["totals"]["rows"][0]["total"]) == Decimal("10.25")
    if display_intermediate:
        assert "category_path" in data["selected"]["columns"]
        assert len(data["selected"]["rows"]) == 1
    assert_proof(bundle, "totals")
