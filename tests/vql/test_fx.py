from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import DateTime, Numeric, String, column, insert, select, text, values

from tests.support.vql_database import relational_session
from tests.support.vql_projection import runtime_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql import build_catalog
from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.ledger.models import FxRateModel
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.results import result_observations

card_case = _card_case


@pytest.mark.asyncio
async def test_native_fx_uses_invoking_owner_and_preserves_dated_directional_proof(
    monkeypatch,
):
    owners = []

    async def read(service, *, as_of, known_at):
        assert known_at is None
        owners.append(service._owner_user_id)
        assert as_of == date(2026, 10, 15)
        relation = (
            values(
                column("id", String),
                column("base_currency", String),
                column("quote_currency", String),
                column("rate", Numeric),
                column("observed_at", DateTime(timezone=True)),
                column("source", String),
            )
            .data(
                [
                    (
                        "rate-1",
                        "CNY",
                        "HKD",
                        Decimal("1.0934567890"),
                        datetime(2026, 10, 13, 12, tzinfo=UTC),
                        "seed",
                    )
                ]
            )
            .alias("fixture_rates")
        )
        return select(relation), {
            "ledger_id": service._owner_user_id,
            "reporting_currency": "HKD",
        }

    monkeypatch.setattr(LedgerFxService, "rate_observation_relation", read)
    engine = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    plan = {
        "queries": [
            {
                "name": "fx",
                "domain": "financial",
                "view": "fx",
                "parameters": {"as_of": "2026-10-15"},
            }
        ],
        "views": [
            {
                "name": "fx_max",
                "source": "fx",
                "aggregates": [
                    {"name": "maximum_rate", "op": "max", "field": "rate"},
                ],
            }
        ],
        "outputs": ["fx", "fx_max"],
    }
    for owner in ("owner-a", "owner-b"):
        with ledger_owner_scope(owner):
            bundle = await engine.execute(plan)
        assert bundle["items"]["fx"]["scope"]["ledger_id"] == owner
    assert owners == ["owner-a", "owner-b"]
    snapshot, _ = materialize(bundle)
    value = next(e for e in snapshot.evidence if e.locator.endswith(".rate"))
    assert value.quantity.decimal_value == Decimal("1.0934567890")
    assert value.quantity.currency == "HKD"
    assert value.quantity.per_unit == "CNY"
    assert value.quantity.temporal_scope == "2026-10-13T12:00:00+00:00"
    assert value.kind == "fact"
    computed = next(e for e in snapshot.evidence if e.kind == "calculation")
    formula = next(
        f for f in snapshot.formulas if f.output_evidence_id == computed.evidence_id
    )
    assert value.evidence_id in formula.input_evidence_ids
    handle = next(h for h in snapshot.handles if h.evidence_id == computed.evidence_id)
    answer = AnswerAttributor.compile(
        raw_markdown=value_anchor(handle.alias), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="owner-b",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=plan,
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verified.status == "passed", verified.model_dump(mode="json")


@pytest.mark.asyncio
async def test_native_fx_filters_after_dated_snapshot_and_never_selects_an_older_rate(
    card_case, monkeypatch
):
    from vestry.application.services.vql import build_domain_engine
    from vestry.ledger.db import session_scope

    async with session_scope() as session:
        session.add_all(
            [
                FxRateModel(
                    ledger_id=card_case["ledger"],
                    base_currency=base,
                    quote_currency="HKD",
                    rate=Decimal(rate),
                    as_of=datetime(2026, 10, day, 12, tzinfo=UTC),
                    source="fixture",
                )
                for base, day, rate in (
                    ("USD", 12, "9"),
                    ("USD", 16, "7.8"),
                    ("USD", 18, "10"),
                    ("EUR", 9, "9"),
                )
            ]
        )

    def no_materialized_source(*_args, **_kwargs):
        raise AssertionError("FX selection must operate on its source SELECT")

    monkeypatch.setattr(
        "vestry.postgres_relations.PostgresRelations.bind_values",
        no_materialized_source,
    )
    service = build_domain_engine(card_case["transactions"]._market_data_provider)
    bundle = await service.execute(
        {
            "queries": [
                {
                    "name": "fx",
                    "domain": "financial",
                    "view": "fx",
                    "parameters": {"as_of": "2026-10-17"},
                }
            ],
            "views": [
                {
                    "name": "expensive",
                    "source": "fx",
                    "where": [{"field": "rate", "op": "gt", "value": "8"}],
                }
            ],
            "outputs": ["fx", "expensive"],
        }
    )
    items = runtime_datasets(bundle)
    assert items["expensive"]["rows"] == []
    assert len(items["fx"]["rows"]) == 1
    row = items["fx"]["rows"][0]
    assert row["base_currency"]["value"] == "USD"
    assert Decimal(row["rate"]["value"]) == Decimal("7.8")
    assert row["observed_at"]["value"] == "2026-10-16T12:00:00+00:00"
    assert items["fx"]["scope"]["as_of"] == "2026-10-17"


@pytest.mark.asyncio
async def test_batch_fx_selection_matches_point_read_with_temporal_and_identity_ties():
    ledger_id = uuid4()
    created = datetime(2026, 9, 10, tzinfo=UTC)
    records = [
        (1, "USD", datetime(2026, 9, 2, tzinfo=UTC), created, "7.8"),
        (2, "EUR", datetime(2026, 9, 2, 23, 59, 59, 999999, tzinfo=UTC), created, "9"),
        (5, "USD", created, created, "8.1"),
        # Most recently created revision wins even with a smaller UUID.
        (3, "USD", created, created + timedelta(seconds=1), "8.2"),
        # Normalized pair shares one identity; UUID breaks equal creation times.
        (4, "usd", created, created + timedelta(seconds=1), "8.3"),
    ]
    async with relational_session() as session:
        await session.execute(
            text(
                "CREATE TEMP TABLE fx_rates (LIKE public.fx_rates INCLUDING ALL) "
                "ON COMMIT DROP"
            )
        )
        await session.execute(
            insert(FxRateModel).values(date_basis="observation"),
            [
                {
                    "id": UUID(int=i),
                    "ledger_id": ledger_id,
                    "base_currency": base,
                    "quote_currency": "HKD",
                    "as_of": as_of,
                    "created_at": stamp,
                    "rate": Decimal(rate),
                    "source": "selection-test",
                }
                for i, base, as_of, stamp, rate in records
            ]
            + [
                {
                    "id": uuid4(),
                    "ledger_id": uuid4(),
                    "base_currency": "USD",
                    "quote_currency": "HKD",
                    "as_of": created,
                    "created_at": created,
                    "rate": Decimal(99),
                    "source": "other-ledger",
                }
            ],
        )
        service = LedgerFxService(market_data_provider=None)
        days = {date(2026, 9, d) for d in (1, 2, 9, 10)}
        batch = await service._load_dated_observations(session, ledger_id, days)
        batch = {
            day: {pair: observation.rate for pair, observation in rows.items()}
            for day, rows in batch.items()
        }
        assert batch[date(2026, 9, 1)] == {}
        assert batch[date(2026, 9, 2)] == {
            ("USD", "HKD"): Decimal("7.8"),
            ("EUR", "HKD"): Decimal(9),
        }
        assert batch[date(2026, 9, 9)] == {("EUR", "HKD"): Decimal(9)}
        assert batch[date(2026, 9, 10)] == {("USD", "HKD"): Decimal("8.3")}
        for day in days:
            statement = service._stored_rate_statement(
                ledger_id, datetime.combine(day, time.max, UTC), max_age_days=7
            )
            rows = (await session.scalars(statement)).all()
            assert batch[day] == {
                (r.base_currency.upper(), r.quote_currency.upper()): r.rate
                for r in rows
            }
            if day == date(2026, 9, 10):
                assert rows[0].id == UUID(int=4)
                assert rows[0].source == "selection-test"
                assert rows[0].as_of == created


@pytest.mark.asyncio
async def test_two_thousand_fx_dates_select_latest_rows_in_one_database_request():
    from sqlalchemy import event

    ledger_id = uuid4()
    first = date(2020, 1, 1)
    days = [first + timedelta(days=i) for i in range(2000)]
    async with relational_session() as session:
        await session.execute(
            text(
                "CREATE TEMP TABLE fx_rates (LIKE public.fx_rates INCLUDING ALL) "
                "ON COMMIT DROP"
            )
        )
        await session.execute(
            insert(FxRateModel).values(date_basis="observation"),
            [
                {
                    "id": uuid4(),
                    "ledger_id": ledger_id,
                    "base_currency": "USD",
                    "quote_currency": "HKD",
                    "as_of": datetime.combine(day, time(hour), UTC),
                    "rate": Decimal("7.8") + Decimal(hour) / 100,
                    "source": "batch-test",
                }
                for day in days
                for hour in range(8)
            ],
        )
        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)

        connection = await session.connection()
        event.listen(connection.sync_connection, "before_cursor_execute", capture)
        service = LedgerFxService(market_data_provider=None)
        snapshots = await service._load_dated_observations(session, ledger_id, days)
        snapshots = {
            day: {pair: observation.rate for pair, observation in rows.items()}
            for day, rows in snapshots.items()
        }
        assert len(statements) == 1
        assert "LATERAL" in statements[0] and "DISTINCT ON" in statements[0]
        assert snapshots == {day: {("USD", "HKD"): Decimal("7.87")} for day in days}
