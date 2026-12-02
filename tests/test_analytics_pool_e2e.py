"""Real HTTP / PostgreSQL pool regression; only FX latency/data are controlled."""

import asyncio
import json
import os
import socket
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.test_budget_currency_e2e import budget_database  # noqa: F401
from vestry.ledger import db
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.market.models import DatedFxRate
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
    get_market_data_engine,
)
from vestry.presentation.routers import (
    accounts,
    budgets,
    categories,
    ledgers,
    financial,
    transactions,
)


@pytest.fixture
async def api(budget_database, monkeypatch):  # noqa: F811
    _, runtime = budget_database
    engine = create_async_engine(
        runtime.dsn("vestry_ledger").replace("postgresql://", "postgresql+asyncpg://")
    )
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(
        db,
        "_session_factory",
        async_sessionmaker(engine, expire_on_commit=False, autoflush=False),
    )
    app = FastAPI()
    for name, router in [
        ("accounts", accounts.router),
        ("categories", categories.router),
        ("transactions", transactions.router),
        ("budgets", budgets.router),
        ("ledgers", ledgers.router),
        ("financial", financial.router),
    ]:
        app.include_router(router, prefix="/" + name)
    actor = uuid4()

    async def identity(request: Request):
        return CurrentUser(
            id=UUID(request.headers.get("x-test-actor", str(actor))),
            username="synthetic",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )

    @app.middleware("http")
    async def scope(request, call_next):
        with ledger_owner_scope(request.headers.get("x-test-actor", str(actor))):
            return await call_next(request)

    app.dependency_overrides[get_current_user] = identity
    app.dependency_overrides[get_market_data_engine] = lambda: (
        transactions.get_market_data_engine()
    )
    monkeypatch.setattr(
        transactions,
        "get_market_data_engine",
        lambda: CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    monkeypatch.setattr(
        financial, "get_market_data_engine", lambda: transactions.get_market_data_engine()
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
    serving = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(5):
            while not server.started:
                if serving.done():
                    await serving
                await asyncio.sleep(0.01)
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            follow_redirects=True,
            trust_env=False,
            timeout=30,
        ) as client:
            yield client
    finally:
        server.should_exit = True
        await asyncio.wait_for(serving, 5)
        sock.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_slow_fx_does_not_hold_connections_or_block_other_pages(api, monkeypatch):
    original = db._engine
    engine = create_async_engine(
        original.url,
        pool_size=4,
        max_overflow=int(os.environ.get("ABLATION_OVERFLOW", "2")),
        pool_timeout=float(os.environ.get("ABLATION_POOL_TIMEOUT", "0.25")),
    )
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(
        db,
        "_session_factory",
        async_sessionmaker(
            engine,
            expire_on_commit=False,
            autoflush=False,
        ),
    )
    peak = 0

    def checked_out(*_):
        nonlocal peak
        peak = max(peak, engine.pool.checkedout())

    event.listen(engine.sync_engine, "checkout", checked_out)
    release = asyncio.Event()
    entered = asyncio.Event()
    calls = []

    class SlowFx:
        async def get_historical_fx_pair_rates(
            self, base, quote, *, as_of_dates, **_options
        ):
            calls.append((base, quote, as_of_dates))
            if len(calls) >= 6:
                entered.set()
            delay = float(os.environ.get("ABLATION_PROVIDER_DELAY", "0"))
            if delay:
                await asyncio.sleep(delay)
            else:
                await release.wait()
            return {day: DatedFxRate(day, 0.125) for day in as_of_dates}

    monkeypatch.setattr(transactions, "get_market_data_engine", lambda: SlowFx())
    try:
        r = await api.post(
            "/accounts/",
            json={
                "name": "Pool test cash",
                "currency_code": "HKD",
                "opening_balance": "0",
            },
        )
        assert r.status_code == 200, r.text
        account = r.json()["account"]["id"]
        r = await api.post(
            "/categories/", json={"name": "Pool test food", "category_type": "expense"}
        )
        assert r.status_code == 200, r.text
        category = r.json()["id"]
        for month in (6, 7, 8, 9):
            r = await api.post(
                "/transactions",
                json={
                    "type": "expense",
                    "amount": "80",
                    "currency": "HKD",
                    "description": "Synthetic slow FX",
                    "date": f"2026-{month:02d}-02",
                    "source_account_id": account,
                    "category_id": category,
                },
            )
            assert r.status_code == 200, r.text
        r = await api.get("/ledgers")
        assert r.status_code == 200, r.text
        ledger = r.json()["items"][0]["id"]
        r = await api.patch("/ledgers/" + ledger, json={"reporting_currency": "USD"})
        assert r.status_code == 200, r.text
        started = time.perf_counter()
        reads = [
            asyncio.create_task(api.get("/transactions/summary")) for _ in range(6)
        ]
        await asyncio.wait_for(entered.wait(), 5)
        held = engine.pool.checkedout()
        probe_started = time.perf_counter()
        probe = await api.get("/transactions/business-tags")
        probe_ms = (time.perf_counter() - probe_started) * 1000
        extra_reads = [
            asyncio.create_task(
                api.post("/financial/report", json={"cash_flow_months": 12})
            ),
            asyncio.create_task(api.get("/financial/category-matrix?months=12")),
            asyncio.create_task(api.get("/transactions/list?page=1&limit=500")),
        ]
        release.set()
        responses = await asyncio.gather(*reads)
        extras = await asyncio.gather(*extra_reads)
        for response in extras:
            assert response.status_code == 200, response.text
        metrics = extras[0].json()["metrics"]
        assert sum(Decimal(str(row["expense"])) for row in metrics["cash_flow"]) == 40
        assert metrics["net_worth"]["reporting_currency"] == "USD"
        assert metrics["net_worth"]["net_worth"] == -40
        matrix = extras[1].json()
        assert matrix["currency"] == "USD"
        assert sum(Decimal(str(value)) for value in matrix["net_series"]) == -40
        warm_calls = len(calls)
        warm = await api.get("/transactions/summary")
        other = await api.get(
            "/transactions/summary", headers={"x-test-actor": str(uuid4())}
        )
        result = {
            "case": os.environ.get("ABLATION_CASE", "fixed"),
            "probe_status": probe.status_code,
            "probe_ms": round(probe_ms, 2),
            "connections_during_fx": held,
            "peak_connections": peak,
            "provider_calls": len(calls),
            "provider_dates": [len(x[2]) for x in calls],
            "reports": [r.status_code for r in responses],
            "financial_report_matrix_transactions": [r.status_code for r in extras],
            "totals": [r.json().get("expense") for r in responses],
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            "warm_no_provider_calls": len(calls) == warm_calls,
        }
        print("POOL_EXPERIMENT " + json.dumps(result), flush=True)
        if os.environ.get("ABLATION_RESULT"):
            Path(os.environ["ABLATION_RESULT"]).write_text(json.dumps(result, indent=2))
        assert probe.status_code == 200, probe.text
        assert held == 0
        assert all(
            r.status_code == 200 and r.json()["expense"] == 40 for r in responses
        )
        assert warm.status_code == 200 and warm.json()["expense"] == 40
        assert other.status_code == 200 and other.json()["expense"] == 0
        assert len(calls) == warm_calls

        saved = await api.put(
            "/budgets/plan",
            json={
                "scope": "from_month",
                "month": "2026-06",
                "total_amount": "100",
                "currency": "USD",
                "allocations": [],
            },
        )
        assert saved.status_code == 200, saved.text
        plan = await api.get(
            "/budgets/plan",
            params={"month": "2026-06", "as_of_date": "2026-06-30"},
        )
        assert plan.status_code == 200, plan.text
        assert (
            plan.json()["total_amount"],
            plan.json()["spent"],
            plan.json()["remaining"],
        ) == (100, 10, 90)
        history = await api.get(
            "/budgets/plan/history",
            params={
                "start_month": "2026-06-01",
                "end_month": "2026-09-01",
                "as_of_date": "2026-09-30",
                "assume_total": "999",
            },
        )
        assert history.status_code == 200, history.text
        assert [point["total_amount"] for point in history.json()["points"]] == [
            100
        ] * 4
        assert [point["spent"] for point in history.json()["points"]] == [10] * 4
    finally:
        release.set()
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_failure", ["missing", "timeout"])
async def test_failed_fx_returns_no_amount_and_leaves_pool_available(
    api, provider_failure
):
    from datetime import date

    from sqlalchemy import func, select

    from vestry.domain.fx import MissingFxRatesError
    from vestry.ledger.models import FxRateModel
    from vestry.ledger.repositories.fx import LedgerFxService

    class UnavailableFx:
        async def get_historical_fx_pair_rates(self, *_args, **_kwargs):
            if provider_failure == "timeout":
                raise TimeoutError("controlled provider timeout")
            return {}

        async def get_fx_pair_rate(self, *_args, **_kwargs):
            raise AssertionError("A live quote cannot replace a historical rate")

    actor = str(uuid4())
    service = LedgerFxService(owner_user_id=actor, market_data_provider=UnavailableFx())
    with ledger_owner_scope(actor):
        with pytest.raises(MissingFxRatesError):
            await service.convert_amount(
                Decimal("80"), "USD", "HKD", as_of=date(2026, 9, 2)
            )
        assert db._engine.pool.checkedout() == 0
        async with db.session_scope() as session:
            ledger_id = await service._resolve_ledger_id(session)
            assert (
                await session.scalar(
                    select(func.count())
                    .select_from(FxRateModel)
                    .where(FxRateModel.ledger_id == ledger_id)
                )
                == 0
            )
        response = await api.get("/transactions/business-tags")
        assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.usefixtures("api")
async def test_explicit_fx_session_preserves_caller_rollback():
    from datetime import date

    from sqlalchemy import select

    from vestry.ledger.models import LedgerModel
    from vestry.ledger.repositories.fx import LedgerFxService

    class FixedFx:
        async def get_historical_fx_pair_rates(self, *_args, as_of_dates, **_options):
            return {day: DatedFxRate(day, 7.8) for day in as_of_dates}

    actor = str(uuid4())
    service = LedgerFxService(owner_user_id=actor, market_data_provider=FixedFx())
    with ledger_owner_scope(actor):
        with pytest.raises(RuntimeError, match="rollback probe"):
            async with db.session_scope() as session:
                ledger_id = await service._resolve_ledger_id(session)
                rates = await service.ensure_historical_rates(
                    (("USD", "HKD", date(2026, 9, 2)),),
                    session=session,
                    ledger_id=ledger_id,
                )
                assert rates[("USD", "HKD", date(2026, 9, 2))] == Decimal("7.8")
                raise RuntimeError("rollback probe")
        async with db.session_scope() as session:
            assert (
                await session.scalar(
                    select(LedgerModel.id).where(LedgerModel.owner_user_id == actor)
                )
                is None
            )


@pytest.mark.asyncio
async def test_budget_display_fx_releases_connections_for_other_pages(api, monkeypatch):
    from tests.test_budget_currency_e2e import seed_api

    ledger = await seed_api(api)
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    class SlowBudgetFx:
        async def get_historical_fx_pair_rates(
            self, _base, _quote, *, as_of_dates, **_options
        ):
            nonlocal calls
            calls += 1
            if calls == 6:
                entered.set()
            await release.wait()
            return {day: DatedFxRate(day, 0.1) for day in as_of_dates}

    monkeypatch.setattr(transactions, "get_market_data_engine", lambda: SlowBudgetFx())
    response = await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "GBP"})
    assert response.status_code == 200, response.text
    reads = [
        asyncio.create_task(
            api.get(
                "/budgets/plan",
                params={
                    "month": "2026-09",
                    "as_of_date": "2026-09-15",
                },
            )
        )
        for _ in range(6)
    ]
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert db._engine.pool.checkedout() == 0
        assert (await api.get("/transactions/business-tags")).status_code == 200
    finally:
        release.set()
        responses = await asyncio.gather(*reads)
    assert all(response.status_code == 200 for response in responses), [
        r.text for r in responses
    ]
    assert all(
        (r.json()["total_amount"], r.json()["spent"], r.json()["remaining"])
        == (10, 2.5, 7.5)
        for r in responses
    )


@pytest.mark.asyncio
async def test_financial_report_shares_posted_flow_read_for_cashflow_breakdowns(
    api, monkeypatch
):
    from tests.test_budget_currency_e2e import seed_api

    await seed_api(api)
    monkeypatch.setattr(
        "vestry.application.services.financial_dashboard.ledger_business_date",
        lambda: date(2026, 12, 2),
    )
    bound = []

    def observe(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            bound.append((statement, _parameters))

    event.listen(db._engine.sync_engine, "before_cursor_execute", observe)
    started = time.perf_counter()
    try:
        response = await api.post(
            "/financial/report",
            json={"cash_flow_months": 12, "overview_anchor_date": "2026-09-30"},
        )
    finally:
        event.remove(db._engine.sync_engine, "before_cursor_execute", observe)
    assert response.status_code == 200, response.text
    scans = [
        sql
        for sql, _ in bound
        if "postings.posting_role" in sql and "journal_entries.transaction_id" in sql
    ]
    fx_reads = sum("fx_requirements" in sql for sql in scans)
    flow_reads = len(scans) - fx_reads
    result = {
        "flow_scans": len(scans),
        "fx_requirement_statements": fx_reads,
        "flow_data_statements": flow_reads,
        "total_selects": len(bound),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
    }
    print("QUANT_SQL", result)
    if path := os.environ.get("QUANT_SQL_RESULT"):
        Path(path).write_text(json.dumps(result, indent=2))
    metrics = response.json()["metrics"]
    assert sum(Decimal(row["expense"]) for row in metrics["cash_flow"]) == 50
    expense = metrics["expense_overview_1m"]
    assert expense["current_window_total_expense"] == 25
    assert expense["prior_window_total_expense"] == 25
    assert metrics["income_overview_1m"]["current_window_total_income"] == 0
    assert 0 < fx_reads <= 3
    assert 0 < flow_reads <= 3

    if plan_path := os.environ.get("SQL_PLAN_RESULT"):
        selected = next(
            (sql, parameters)
            for sql, parameters in bound
            if "postings.posting_role" in sql
            and "journal_entries.transaction_id" in sql
        )
        async with db._engine.connect() as connection:
            plan = (
                await connection.exec_driver_sql(
                    "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + selected[0],
                    selected[1],
                )
            ).scalar_one()
            indexes = (
                (
                    await connection.exec_driver_sql(
                        "SELECT tablename, indexname, indexdef FROM pg_indexes "
                        "WHERE schemaname = 'public' "
                        "AND tablename IN ('budgets', 'postings', 'journal_entries') "
                        "ORDER BY tablename, indexname"
                    )
                )
                .mappings()
                .all()
            )
        Path(plan_path).write_text(
            json.dumps(
                {"plan": plan, "indexes": [dict(row) for row in indexes]},
                indent=2,
                default=str,
            )
        )


@pytest.mark.asyncio
async def test_vql_cashflow_projects_exactly_the_requested_health_window(api):
    from tests.test_budget_currency_e2e import seed_api
    from vestry.application.services.vql import build_domain_engine

    actor = str(uuid4())
    api.headers["x-test-actor"] = actor
    await seed_api(api, expense="25.07")
    engine = build_domain_engine(CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER)

    async def execute(*views, flow_period="last_3_complete_months"):
        queries = [
            {
                "name": view,
                "domain": "financial",
                "view": view,
                "parameters": {
                    "as_of": "2026-10-01",
                    "period": flow_period
                    if view.startswith("cashflow")
                    else "last_3_complete_months",
                },
            }
            for view in views
        ]
        with ledger_owner_scope(actor):
            return await engine.execute({"queries": queries})

    def flow_data(bundle):
        return next(
            node["data"]
            for node in bundle["sources"]
            if node["producer"] == "financial.cashflow"
        )

    alone = await execute("cashflow", "cashflow_summary")
    direct = flow_data(alone)
    assert Decimal(direct["cash_flow_summary"]["expense_total"]) == Decimal("50.14")
    assert alone["reads"]["executed"] == 1
    for views in (
        ("health", "cashflow", "cashflow_summary"),
        ("cashflow_summary", "cashflow", "health"),
    ):
        joint = await execute(*views)
        assert joint["reads"] == {"executed": 1, "reused": 1}
        actual = flow_data(joint)
        for field in ("cash_flow_summary", "cash_flow", "query_scope", "availability"):
            assert actual[field] == direct[field]
        health_node = next(
            n for n in joint["sources"] if n["producer"] == "financial.health"
        )
        assert actual["source_revision"] == health_node["revision"]
    different = await execute("health", "cashflow_summary", flow_period="last_month")
    assert different["reads"]["executed"] == 2
    assert Decimal(
        flow_data(different)["cash_flow_summary"]["expense_total"]
    ) == Decimal("25.07")

    with ledger_owner_scope(actor):
        comparisons = await engine.execute(
            {
                "queries": [
                    {
                        "name": kind,
                        "domain": "financial",
                        "view": kind + "_mtd",
                        "parameters": {"as_of": "2026-09-03"},
                    }
                    for kind in ("income", "expense")
                ]
            }
        )
    assert comparisons["reads"]["executed"] == 1
    metrics = comparisons["sources"][0]["data"]["metrics"]
    assert Decimal(metrics["expense_mtd_month"]["current_mtd_expense"]) == Decimal(
        "25.07"
    )
    assert Decimal(metrics["income_mtd_month"]["current_mtd_income"]) == 0
    assert metrics["expense_mtd_month"]["prior_period"]["end_date"] == "2026-08-03"
