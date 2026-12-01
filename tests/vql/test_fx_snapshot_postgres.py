"""Market-cache misses cannot write through a financial read snapshot."""

import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.db import ledger_read_snapshot_scope, session_scope
from vestry.ledger.models import FxPublicationModel, FxRateModel
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.market.models import DatedFxRate

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("explicit_session", [False, True])
@pytest.mark.parametrize("historical", [False, True])
async def test_fx_cache_has_its_own_commit_while_ledger_snapshot_is_unchanged(
    card_case, explicit_session, historical
):
    class Provider:
        async def get_fx_pair_rate(self, base, quote):
            return SimpleNamespace(
                base_currency=base,
                quote_currency=quote,
                rate=Decimal("0.96"),
                rate_as_of="2026-10-16",
            )

        async def get_historical_fx_pair_rates(
            self, base, quote, *, as_of_dates, max_lookback_days
        ):
            assert (base, quote, max_lookback_days) == ("EUR", "CHF", 7)
            return {day: DatedFxRate(day, 0.96) for day in as_of_dates}

    ledger = card_case["ledger"]
    fx = LedgerFxService(market_data_provider=Provider(), ledger_id=str(ledger))
    count = (
        select(func.count())
        .select_from(FxRateModel)
        .where(
            FxRateModel.ledger_id == ledger,
            FxRateModel.base_currency == "EUR",
            FxRateModel.quote_currency == "CHF",
        )
    )
    async with ledger_read_snapshot_scope() as snapshot:
        before = await snapshot.scalar(count)
        rate = await fx.get_rate(
            "EUR",
            "CHF",
            as_of=date(2026, 10, 16) if historical else None,
            session=snapshot if explicit_session else None,
            ledger_id=ledger,
        )
        assert rate == Decimal("0.96")
        assert await snapshot.scalar(text("SHOW transaction_read_only")) == "on"
        assert await snapshot.scalar(count) == before
    async with session_scope() as session:
        assert await session.scalar(count) == before + 1


async def test_market_close_preserves_day_and_orientation_across_valuation_dates(
    card_case,
):
    """An older direct quote and a newer inverse cannot shadow each other on reload."""
    from datetime import UTC, datetime

    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.vql import build_domain_engine

    monday, friday = date(2026, 7, 6), date(2026, 7, 10)
    first, second = date(2026, 7, 13), date(2026, 7, 14)

    class Provider:
        async def get_historical_fx_pair_rates(
            self, base, quote, *, as_of_dates, max_lookback_days
        ):
            assert (base, quote, max_lookback_days) == ("CHF", "SGD", 7)
            assert as_of_dates == (first, second)
            return {
                first: DatedFxRate(monday, 1.25),
                second: DatedFxRate(friday, 0.5, inverted=True),
            }

    provider = Provider()
    ledger_id = card_case["ledger"]
    async with session_scope() as session:
        session.add(
            FxRateModel(
                ledger_id=ledger_id,
                base_currency="CHF",
                quote_currency="SGD",
                rate=Decimal("9"),
                as_of=datetime(2026, 7, 13, tzinfo=UTC),
                source="market_data",
                date_basis="valuation_request",
            )
        )
    fx = LedgerFxService(market_data_provider=provider, ledger_id=str(ledger_id))
    requests = tuple(("CHF", "SGD", day) for day in (first, second))
    expected = {requests[0]: Decimal("1.25"), requests[1]: Decimal("2")}
    assert await fx.ensure_historical_rates(requests, ledger_id=ledger_id) == expected
    assert await fx.ensure_historical_rates(requests, ledger_id=ledger_id) == expected

    assert await fx.get_rate("CHF", "SGD", as_of=first) == Decimal("1.25")

    engine = build_domain_engine(provider)

    async def observations(day):
        result = await engine.execute(
            {
                "queries": [
                    {
                        "name": "rates",
                        "domain": "financial",
                        "view": "fx",
                        "parameters": {"as_of": day},
                    }
                ],
                "views": [
                    {
                        "name": "selection",
                        "source": "rates",
                        "where": [
                            {
                                "field": "base_currency",
                                "op": "in",
                                "value": ["CHF", "SGD"],
                            }
                        ],
                        "columns": [
                            "base_currency",
                            "quote_currency",
                            "rate",
                            "observed_at",
                        ],
                    }
                ],
            }
        )
        return {
            (row["base_currency"], row["quote_currency"]): row["observed_at"][:10]
            for row in scalar_datasets(result)["selection"]["rows"]
        }

    assert await observations(first.isoformat()) == {
        ("CHF", "SGD"): monday.isoformat(),
        ("SGD", "CHF"): friday.isoformat(),
    }
    assert await observations(second.isoformat()) == {
        ("SGD", "CHF"): friday.isoformat()
    }
    assert await observations("2026-07-18") == {}


async def test_historical_cutoff_never_fetches_unrecorded_quotes(card_case):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock

    provider = SimpleNamespace(get_historical_fx_pair_rates=AsyncMock(return_value={}))
    ledger = card_case["ledger"]
    fx = LedgerFxService(market_data_provider=provider, ledger_id=str(ledger))
    day = date(2026, 7, 1)
    async with session_scope() as session:
        session.add(
            FxRateModel(
                ledger_id=ledger,
                base_currency="CHF",
                quote_currency="SGD",
                rate=Decimal(2),
                as_of=datetime(2026, 7, 1, tzinfo=UTC),
                created_at=datetime(2026, 7, 3, tzinfo=UTC),
                source="delayed-close",
            )
        )
    request = ("CHF", "SGD", day)
    assert (
        await fx.ensure_historical_rates(
            [request], ledger_id=ledger, known_at=datetime(2026, 7, 2, tzinfo=UTC)
        )
        == {}
    )
    # An imported recorded date cannot predate the ledger's first publication.
    assert (
        await fx.ensure_historical_rates(
            [request], ledger_id=ledger, known_at=datetime(2026, 7, 3, tzinfo=UTC)
        )
        == {}
    )
    async with session_scope() as session:
        published_at = await session.scalar(
            select(FxPublicationModel.published_at)
            .where(FxPublicationModel.ledger_id == ledger)
            .order_by(FxPublicationModel.through_revision.desc())
            .limit(1)
        )
    assert await fx.ensure_historical_rates(
        [request], ledger_id=ledger, known_at=published_at
    ) == {request: Decimal(2)}
    # A recent publication cannot make an old price fresh at valuation.
    assert (
        await fx.ensure_historical_rates(
            [("CHF", "SGD", date(2026, 7, 20))], ledger_id=ledger, known_at=published_at
        )
        == {}
    )
    provider.get_historical_fx_pair_rates.assert_not_awaited()


async def test_pending_writers_cannot_allocate_out_of_commit_order(card_case):
    import asyncio
    import os
    from uuid import uuid4

    import asyncpg

    ledger = card_case["ledger"]
    dsn = os.environ["VESTRY_TEST_POSTGRES_DSN"]
    first = await asyncpg.connect(dsn)
    second = await asyncpg.connect(dsn)
    observer = await asyncpg.connect(dsn)
    insert = """
        INSERT INTO fx_rates(id,ledger_id,base_currency,quote_currency,rate,
                             as_of,date_basis,source)
        VALUES ($1,$2,'CHF','SGD',$3,'2026-07-01','observation','test')
        RETURNING recorded_revision
    """
    try:
        writer = first.transaction()
        await writer.start()
        abandoned = await first.fetchval(insert, uuid4(), ledger, Decimal(5))
        later = asyncio.create_task(
            second.fetchval(insert, uuid4(), ledger, Decimal(7))
        )
        async with asyncio.timeout(8):
            while not await observer.fetchval(
                "SELECT $1=ANY(pg_blocking_pids($2))",
                first.get_server_pid(),
                second.get_server_pid(),
            ):
                await asyncio.sleep(0.01)
        assert not later.done()
        await writer.rollback()
        actual = await later
        assert actual > abandoned
        committed = await observer.fetch(
            "SELECT rate, recorded_revision FROM fx_rates WHERE ledger_id=$1 "
            "AND source='test' AND base_currency='CHF'",
            ledger,
        )
        assert [tuple(row) for row in committed] == [(Decimal(7), actual)]
    finally:
        await first.close()
        await second.close()
        await observer.close()


async def test_publication_migration_preserves_baseline_and_excludes_later_backfill():
    from datetime import UTC, datetime
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path
    from uuid import uuid4

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    from tests.support.vql_database import relational_session

    migration_file = (
        Path(__file__).resolve().parents[2]
        / "alembic/versions/20261201_0136_fx_publications.py"
    )
    spec = spec_from_file_location("fx_publications_migration", migration_file)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)

    def upgrade(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

    ledger = uuid4()
    cutoff = datetime(2026, 7, 4, tzinfo=UTC)
    schema = f"fx_migration_{uuid4().hex}"
    async with relational_session() as session:
        await session.execute(text(f"CREATE SCHEMA {schema}"))
        await session.execute(text(f"SET LOCAL search_path TO {schema}, public"))
        await session.execute(text("CREATE TABLE ledgers (id uuid PRIMARY KEY)"))
        await session.execute(
            text("""CREATE TABLE ledger_mutation_frontiers
            (LIKE public.ledger_mutation_frontiers INCLUDING ALL)""")
        )
        await session.execute(
            text("CREATE TABLE fx_rates (LIKE public.fx_rates INCLUDING DEFAULTS)")
        )
        await session.execute(
            text("ALTER TABLE fx_rates DROP COLUMN recorded_revision")
        )
        await session.execute(text("INSERT INTO ledgers VALUES (:id)"), {"id": ledger})
        insert = text("""INSERT INTO fx_rates(id,ledger_id,base_currency,quote_currency,
                 rate,as_of,created_at,date_basis,source)
            VALUES (:id,:ledger,'CHF','HKD',:rate,'2026-07-01',:created,
                    'observation','migration-test')""")
        for rate, day in [(2, 2), (3, 6)]:
            await session.execute(
                insert,
                {
                    "id": uuid4(),
                    "ledger": ledger,
                    "rate": rate,
                    "created": datetime(2026, 7, day, tzinfo=UTC),
                },
            )
        before = await session.scalar(
            text("""SELECT rate FROM fx_rates
            WHERE ledger_id=:ledger AND created_at<=:cut AND as_of<=:cut
            ORDER BY as_of DESC,created_at DESC,id DESC LIMIT 1"""),
            {"ledger": ledger, "cut": cutoff},
        )
        await (await session.connection()).run_sync(upgrade)
        through = await session.scalar(
            text("""SELECT through_revision FROM fx_publications
            WHERE ledger_id=:ledger AND published_at<=:cut"""),
            {"ledger": ledger, "cut": cutoff},
        )
        assert through == 0 and before == 2
        select_rate = LedgerFxService._stored_rate_statement(
            ledger, cutoff, known_at=cutoff, through_revision=through
        ).with_only_columns(FxRateModel.rate)
        assert await session.scalar(select_rate) == before
        await session.execute(
            insert,
            {
                "id": uuid4(),
                "ledger": ledger,
                "rate": 9,
                "created": datetime(2026, 7, 3, tzinfo=UTC),
            },
        )
        assert await session.scalar(select_rate) == before
        assert (
            await session.scalar(
                text("SELECT recorded_revision FROM fx_rates WHERE rate=9")
            )
            > 0
        )
