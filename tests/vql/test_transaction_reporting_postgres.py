"""Native posted valuation shares dated FX, SQL selection and exact evidence."""

import os
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_native_sources_postgres import replay
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, FxRateModel
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.vql.observation_storage import observation_records

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def seed(case):
    async with session_scope() as session:
        cash = await session.scalar(
            select(AccountModel).where(AccountModel.id == case["cash"])
        )
        cash.currency = "CNY"
        session.add_all(
            [
                FxRateModel(
                    ledger_id=case["ledger"],
                    as_of=datetime(2026, 9, day, tzinfo=UTC),
                    base_currency="CNY",
                    quote_currency="HKD",
                    rate=rate,
                    source="test",
                )
                for day, rate in [(21, Decimal("1.25")), (22, Decimal("1.10"))]
            ]
        )
    await write(
        case,
        [
            payload(
                case, i, currency="CNY", date="2026-09-21" if i < 2 else "2026-09-22"
            )
            for i in range(3)
        ]
        + [payload(case, 3, source_account_id=case["card"], amount="2.03")],
    )


def query(*, currencies=None, reporting=True):
    return {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "views": [
            {
                "name": "chosen",
                "source": "tx",
                "where": (
                    [{"field": "currency", "op": "in", "value": currencies}]
                    if currencies
                    else []
                ),
                "columns": ["transaction_id", "transaction_date", "amount", "currency"]
                + (
                    ["reporting_amount.amount", "reporting_amount.currency"]
                    if reporting
                    else []
                ),
                "order_by": [{"field": "transaction_date"}, {"field": "amount"}],
            }
        ],
    }


async def test_dated_valuation_matches_canonical_cashflow_and_keeps_quote_edges(
    card_case,
):
    await seed(card_case)
    provider = card_case["transactions"]._market_data_provider
    engine = build_domain_engine(provider)
    program = query()
    program["views"].append(
        {
            "name": "total",
            "source": "chosen",
            "aggregates": [
                {"name": "amount", "op": "sum", "field": "reporting_amount.amount"}
            ],
        }
    )
    program["outputs"] = ["chosen", "total"]
    bundle = await engine.execute(program)
    data = scalar_datasets(bundle)
    amounts = [Decimal(r["reporting_amount.amount"]) for r in data["chosen"]["rows"]]
    assert sorted(amounts) == sorted(map(Decimal, ["1.54", "1.54", "1.35", "2.03"]))
    assert Decimal(data["total"]["rows"][0]["amount"]) == Decimal("6.46")
    repo = LedgerAnalyticsRepository(market_data_provider=provider)
    async with session_scope() as session:
        canonical = await repo.load_posted_flow_rows(
            session=session, ledger_id=card_case["ledger"], base_currency="HKD"
        )
    assert sum(r["amount_base"] for r in canonical) == Decimal("6.46")
    capture = bundle["sources"][0]["data"]
    assert len(capture["reporting_rates"]) == 2
    assert len(capture["items"]) == 4
    derived = [
        o
        for o in observation_records(bundle)
        if o["locator"].endswith("reporting_amount.amount")
    ]
    assert len(derived) == 4
    assert all(o.get("derivation") for o in derived)
    replay(bundle)


@pytest.mark.parametrize("reporting", [False, True])
async def test_original_projection_or_currency_selection_never_loads_unneeded_fx(
    card_case, monkeypatch, reporting
):
    await seed(card_case)

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("unneeded FX resolution")

    monkeypatch.setattr(LedgerFxService, "ensure_historical_rates", forbidden)
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    bundle = await engine.execute(
        query(currencies=["HKD"] if reporting else None, reporting=reporting)
    )
    rows = scalar_datasets(bundle)["chosen"]["rows"]
    assert len(rows) == (1 if reporting else 4)
    if reporting:
        assert Decimal(rows[0]["reporting_amount.amount"]) == Decimal("2.03")
    replay(bundle)


async def test_two_aliases_share_source_without_discarding_distinct_predicates(
    card_case,
):
    await seed(card_case)
    program = query()
    program["queries"].append({"name": "other", "domain": "transaction"})
    program["views"] = [
        {
            "name": name,
            "source": source,
            "where": [{"field": "currency", "op": "eq", "value": currency}],
            "aggregates": [
                {"name": "amount", "op": "sum", "field": "reporting_amount.amount"}
            ],
        }
        for name, source, currency in [("cny", "tx", "CNY"), ("hkd", "other", "HKD")]
    ]
    program["outputs"] = ["cny", "hkd"]
    bundle = await build_domain_engine(
        card_case["transactions"]._market_data_provider
    ).execute(program)
    data = scalar_datasets(bundle)
    assert Decimal(data["cny"]["rows"][0]["amount"]) == Decimal("4.43")
    assert Decimal(data["hkd"]["rows"][0]["amount"]) == Decimal("2.03")
    assert len(bundle["read_sources"]) == 1
    assert len(bundle["sources"][bundle["read_sources"][0]]["data"]["items"]) == 4
    replay(bundle)


async def test_different_presentations_reuse_the_same_native_valuation_source(
    card_case,
):
    from sqlalchemy import event

    from vestry.ledger.db import initialize_ledger_engine
    from vestry.query_session import QuerySession, query_session_scope

    await seed(card_case)
    db = await initialize_ledger_engine()
    requirements = []

    def observed(_conn, _cursor, sql, *_args):
        if sql.startswith("SELECT DISTINCT upper(fx_requirements.currency)"):
            requirements.append(sql)

    event.listen(db.sync_engine, "before_cursor_execute", observed)
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    try:
        with query_session_scope(QuerySession(), str(card_case["ledger"])):
            for field in ["description", "source_account", "entry_kind"]:
                program = query()
                program["views"][0]["columns"].append(field)
                result = await engine.execute(program)
                assert len(scalar_datasets(result)["chosen"]["rows"]) == 4
                replay(result)
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observed)
    assert len(requirements) == 1


async def test_known_at_freezes_posted_valuation_and_public_fx_across_a_backfill(
    card_case,
):
    await seed(card_case)
    provider = card_case["transactions"]._market_data_provider
    engine = build_domain_engine(provider)
    async with session_scope() as session:
        cutoff = await session.scalar(select(func.clock_timestamp()))

    async def read(known_at):
        params = {"as_of": "2026-09-21"}
        if known_at:
            params["known_at"] = known_at.isoformat()
        program = query(currencies=["CNY"])
        program["queries"][0]["parameters"] = params
        program["queries"].append(
            {"name": "fx", "domain": "financial", "view": "fx", "parameters": params}
        )
        program["views"].append(
            {
                "name": "rate",
                "source": "fx",
                "where": [{"field": "base_currency", "op": "eq", "value": "CNY"}],
                "columns": ["rate"],
            }
        )
        program["outputs"] = ["chosen", "rate"]
        bundle = await engine.execute(program)
        tables = scalar_datasets(bundle)
        amounts = [
            Decimal(r["reporting_amount.amount"]) for r in tables["chosen"]["rows"]
        ]
        quote = Decimal(tables["rate"]["rows"][0]["rate"])
        return amounts, quote

    original = ([Decimal("1.54")] * 2, Decimal("1.25"))
    assert await read(cutoff) == original
    async with session_scope() as session:
        correction = FxRateModel(
            ledger_id=card_case["ledger"],
            as_of=datetime(2026, 9, 21, tzinfo=UTC),
            base_currency="CNY",
            quote_currency="HKD",
            rate=Decimal(2),
            source="revised-close",
        )
        session.add(correction)
        await session.flush()
        assert correction.created_at > cutoff
    assert await read(cutoff) == original
    assert await read(None) == ([Decimal("2.46")] * 2, Decimal(2))


@pytest.mark.parametrize(
    "connected", [False, True], ids=["missing-bridge", "two-leg-rate"]
)
async def test_same_request_can_use_fetched_quote_as_cross_rate(card_case, connected):
    from vestry.domain.fx import MissingFxRatesError
    from vestry.market.models import DatedFxRate

    class Provider:
        def __init__(self):
            self.calls = []

        async def get_historical_fx_pair_rates(
            self, base, quote, *, as_of_dates, max_lookback_days
        ):
            assert max_lookback_days == 7
            self.calls.append((base, quote))
            if (base, quote) == ("JPY", "HKD"):
                return {day: DatedFxRate(day, 0.05) for day in as_of_dates}
            return {}

    async with session_scope() as session:
        for key, currency in [("cash", "NOK"), ("card", "JPY")]:
            account = await session.scalar(
                select(AccountModel).where(AccountModel.id == card_case[key])
            )
            account.currency = currency
        if connected:
            session.add(
                FxRateModel(
                    ledger_id=card_case["ledger"],
                    base_currency="NOK",
                    quote_currency="JPY",
                    rate=Decimal(15),
                    as_of=datetime(2026, 9, 21, tzinfo=UTC),
                )
            )
    await write(
        card_case,
        [
            payload(card_case, 0, currency="NOK", amount="100"),
            payload(
                card_case,
                1,
                source_account_id=card_case["card"],
                currency="JPY",
                amount="100",
            ),
        ],
    )
    provider = Provider()
    engine = build_domain_engine(provider)
    program = query(currencies=["NOK", "JPY"])
    if connected:
        for _ in range(2):
            rows = scalar_datasets(await engine.execute(program))["chosen"]["rows"]
            assert {
                row["currency"]: Decimal(row["reporting_amount.amount"]) for row in rows
            } == {"NOK": Decimal("75.00"), "JPY": Decimal("5.00")}
    else:
        with pytest.raises(MissingFxRatesError, match="NOK/HKD"):
            await engine.execute(program)
    assert provider.calls == [("JPY", "HKD"), ("NOK", "HKD")]
