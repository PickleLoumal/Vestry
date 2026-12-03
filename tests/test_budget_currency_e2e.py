"""HTTP API -> real repositories -> migrated isolated PostgreSQL, without a browser.

Authentication identity and dated market quotes are controlled test dependencies.
No Budget/Ledger/analytics persistence or financial calculation is mocked.
"""

import asyncio
import os
import runpy
import socket
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.ledger import db
from vestry.ledger.models import LedgerModel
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
    transactions,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def budget_database(tmp_path_factory):
    home = tmp_path_factory.mktemp("budget-currency-pg")
    pg = EmbeddedPostgres(home, preferred_port=38712)
    try:
        runtime = pg.ensure_running()
        for name in ("vestry_ledger", "vestry_rag"):
            pg.ensure_database(runtime, name)
        env = {
            **os.environ,
            "VESTRY_RUNTIME_MODE": "local_app",
            "VESTRY_DATA_HOME": str(home),
            "LEDGER_DB_LOCAL_DSN": runtime.dsn("vestry_ledger"),
            "RUNTIME_DB_LOCAL_DSN": runtime.dsn("vestry_rag"),
            "LEDGER_DB_LOCAL_SCHEMA": "public",
            "VESTRY_SESSION_SECRET": "synthetic-test",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "",
        }

        def upgrade(revision):
            result = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", revision],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert result.returncode == 0, result.stdout + result.stderr

        upgrade("20261006_0112")
        # Historical snapshots are inserted under the actual 0.2.99 schema.
        pg.execute_sql(
            runtime,
            "vestry_ledger",
            """
            INSERT INTO ledgers(id, name, reporting_currency, owner_user_id)
            SELECT ('10000000-0000-0000-0000-' || lpad(n::text, 12, '0'))::uuid,
                   'Legacy fixture', CASE WHEN n=2 THEN 'USD' ELSE 'HKD' END,
                   '20000000-0000-0000-0000-' || lpad(n::text, 12, '0')
            FROM generate_series(1,5) n;
            INSERT INTO budgets(id, ledger_id, period_type, period_value, scope_type,
                amount, currency, budget_amount_original, budget_currency_original,
                comparison_amount_base, comparison_currency, comparison_policy)
            SELECT ('30000000-0000-0000-0000-' || lpad(n::text, 12, '0'))::uuid,
                   ('10000000-0000-0000-0000-' || lpad(n::text, 12, '0'))::uuid,
                   'template', '2026-08', 'total', 100,
                   CASE WHEN n IN (3,4) THEN 'USD' ELSE 'HKD' END,
                   100, CASE WHEN n IN (3,4,5) THEN 'USD' ELSE 'HKD' END,
                   CASE WHEN n IN (3,4) THEN 780 ELSE 100 END,
                   CASE WHEN n = 4 THEN 'HKD' ELSE '' END,
                   'fixed_at_create'
            FROM generate_series(1,5) n;
        """,
        )
        upgrade("head")
        upgrade("head")
        yield pg, runtime
    finally:
        pg.stop()


@pytest.fixture
async def api(budget_database, monkeypatch):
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

    class FixedFx:
        async def get_historical_fx_pair_rates(
            self, base, quote, *, as_of_dates, **_options
        ):
            hkd_values = {
                "HKD": Decimal("1"),
                "USD": Decimal("7.8"),
                "GBP": Decimal("10"),
            }
            rate = float(hkd_values[base] / hkd_values[quote])
            return {day: DatedFxRate(day, rate) for day in as_of_dates}

    provider = FixedFx()
    app.dependency_overrides[get_market_data_engine] = lambda: provider
    monkeypatch.setattr(
        transactions,
        "get_market_data_engine",
        lambda: provider,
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
            base_url=f"http://127.0.0.1:{port}", follow_redirects=True, trust_env=False
        ) as client:
            client.market_provider = provider
            yield client
    finally:
        server.should_exit = True
        await asyncio.wait_for(serving, 5)
        sock.close()
        await engine.dispose()


async def seed_api(client, *, expense="25", tags=None):
    response = await client.post(
        "/accounts/",
        json={"name": "Cash", "currency_code": "HKD", "opening_balance": "0"},
    )
    assert response.status_code == 200, response.text
    account = response.json()["account"]["id"]
    response = await client.post(
        "/categories/", json={"name": "Food", "category_type": "expense"}
    )
    assert response.status_code == 200, response.text
    category = response.json()["id"]
    for month in ("2026-08", "2026-09"):
        response = await client.post(
            "/transactions",
            json={
                "type": "expense",
                "amount": expense,
                "tags": tags or [],
                "currency": "HKD",
                "description": "Synthetic budget regression",
                "date": month + "-02",
                "source_account_id": account,
                "category_id": category,
            },
        )
        assert response.status_code == 200, response.text
    response = await client.put(
        "/budgets/plan",
        json={
            "scope": "from_month",
            "month": "2026-08",
            "total_amount": "100",
            "currency": "HKD",
            "allocations": [],
        },
    )
    assert response.status_code == 200, response.text
    ledger = (await client.get("/ledgers")).json()["items"][0]["id"]
    return ledger


@pytest.mark.asyncio
async def test_currency_change_preserves_plan_progress_and_history(api):
    ledger = await seed_api(api)
    query = {"month": "2026-09", "as_of_date": "2026-09-15"}
    before = await api.get("/budgets/plan", params=query)
    assert before.status_code == 200, before.text
    plan = before.json()
    assert (
        plan["total_amount"],
        plan["spent"],
        plan["remaining"],
        plan["utilization_pct"],
    ) == (100, 25, 75, 25)
    assert plan["source_type"] == "template" and plan["effective_month"] == "2026-08"
    history_query = {
        "start_month": "2026-08-01",
        "end_month": "2026-09-01",
        "as_of_date": "2026-09-15",
        "assume_total": "999",
    }
    history_before = await api.get("/budgets/plan/history", params=history_query)
    assert history_before.status_code == 200, history_before.text
    changed = await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "GBP"})
    assert changed.status_code == 200, changed.text
    converted = await api.get("/budgets/plan", params=query)
    assert converted.status_code == 200, converted.text
    assert (
        converted.json()["total_amount"],
        converted.json()["spent"],
        converted.json()["remaining"],
    ) == (10, 2.5, 7.5)
    assert converted.json()["currency"] == "GBP"
    history_gbp = await api.get("/budgets/plan/history", params=history_query)
    assert history_gbp.status_code == 200, history_gbp.text
    assert [p["total_amount"] for p in history_gbp.json()["points"]] == [10, 10]
    assert (
        await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "HKD"})
    ).status_code == 200
    assert (await api.get("/budgets/plan", params=query)).json() == plan
    assert (
        await api.get("/budgets/plan/history", params=history_query)
    ).json() == history_before.json()
    other = str(uuid4())
    assert (
        await api.patch(
            f"/ledgers/{ledger}",
            headers={"x-test-actor": other},
            json={"reporting_currency": "USD"},
        )
    ).status_code == 404
    isolated = await api.get(
        "/budgets/plan", headers={"x-test-actor": other}, params=query
    )
    assert isolated.json()["availability"] == "unavailable"


@pytest.mark.asyncio
async def test_legacy_migration_preserves_history_and_is_idempotent(api):
    from vestry.ledger.models import BudgetModel

    async def snapshot():
        async with db.session_scope() as session:
            rows = (
                await session.scalars(
                    select(BudgetModel)
                    .where(
                        BudgetModel.id.in_(
                            [
                                UUID(f"30000000-0000-0000-0000-{i:012}")
                                for i in range(1, 6)
                            ]
                        )
                    )
                    .order_by(BudgetModel.id)
                )
            ).all()
            return [
                {c.name: getattr(row, c.name) for c in BudgetModel.__table__.columns}
                for row in rows
            ]

    before = await snapshot()
    assert [r["comparison_currency"] for r in before] == ["HKD", "HKD", "", "HKD", ""]
    assert [r["comparison_amount_base"] for r in before] == [100, 100, 780, 780, 100]
    migration = runpy.run_path(
        str(ROOT / "alembic/versions/20261009_0113_budget_comparison_currency.py")
    )

    def repeat(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration["upgrade"]()
            migration["upgrade"]()

    async with db._engine.begin() as connection:
        await connection.run_sync(repeat)
    assert await snapshot() == before
    query = {"month": "2026-09", "as_of_date": "2026-09-15"}
    for i, total in [(1, 100), (2, 12.82), (4, 780)]:
        headers = {"x-test-actor": f"20000000-0000-0000-0000-{i:012}"}
        result = await api.get("/budgets/plan", headers=headers, params=query)
        assert result.status_code == 200, result.text
        assert result.json()["total_amount"] == total
        assert result.json()["effective_month"] == "2026-08"
        history = await api.get(
            "/budgets/plan/history",
            headers=headers,
            params={
                "start_month": "2026-08-01",
                "end_month": "2026-09-01",
                "as_of_date": "2026-09-15",
                "assume_total": "999",
            },
        )
        assert history.status_code == 200, history.text
        assert [p["total_amount"] for p in history.json()["points"]] == [total, total]
    for i in [3, 5]:
        result = await api.get(
            "/budgets/plan",
            headers={"x-test-actor": f"20000000-0000-0000-0000-{i:012}"},
            params=query,
        )
        assert result.status_code == 400, result.text
    # Restoring a matching reporting unit recovers old budgets without touching them.
    headers = {"x-test-actor": "20000000-0000-0000-0000-000000000002"}
    result = await api.patch(
        "/ledgers/10000000-0000-0000-0000-000000000002",
        headers=headers,
        json={"reporting_currency": "HKD"},
    )
    assert result.status_code == 200, result.text
    assert (await api.get("/budgets/plan", headers=headers, params=query)).json()[
        "total_amount"
    ] == 100
    assert await snapshot() == before


@pytest.mark.asyncio
async def test_plan_writer_refreshes_currency_after_waiting_for_setting(
    api, monkeypatch
):
    from vestry.ledger.repositories.budget import LedgerBudgetRepository

    response = await api.post(
        "/accounts/", json={"name": "Cash", "currency_code": "HKD"}
    )
    assert response.status_code == 200, response.text
    ledger = (await api.get("/ledgers")).json()["items"][0]["id"]
    loaded, resume = asyncio.Event(), asyncio.Event()
    original = LedgerBudgetRepository._resolve_ledger_id

    async def pause_after_lookup(self, session):
        result = await original(self, session)
        # Keep the actual identity-map row alive, as a caller-owned UoW can do.
        session.info["observed_ledger"] = await session.get(LedgerModel, result)
        loaded.set()
        await resume.wait()
        return result

    monkeypatch.setattr(
        LedgerBudgetRepository, "_resolve_ledger_id", pause_after_lookup
    )
    write = asyncio.create_task(
        api.put(
            "/budgets/plan",
            json={
                "scope": "from_month",
                "month": "2026-08",
                "total_amount": "100",
                "currency": "USD",
            },
        )
    )
    try:
        await asyncio.wait_for(loaded.wait(), 5)
        changed = await api.patch(
            f"/ledgers/{ledger}", json={"reporting_currency": "USD"}
        )
        assert changed.status_code == 200, changed.text
    finally:
        resume.set()
    result = await asyncio.wait_for(write, 5)
    assert result.status_code == 200, result.text
    assert result.json()["currency"] == "USD"


@pytest.mark.asyncio
async def test_concurrent_proposals_only_apply_one_revision(api):
    from datetime import date
    from decimal import Decimal

    from vestry.ledger.repositories.budget import LedgerBudgetRepository

    ledger = await seed_api(api)
    current = (
        await api.get(
            "/budgets/plan", params={"month": "2026-09", "as_of_date": "2026-09-15"}
        )
    ).json()
    async with db.session_scope() as session:
        owner = (await session.get(LedgerModel, UUID(ledger))).owner_user_id
    repo = LedgerBudgetRepository(
        owner_user_id=owner, market_data_provider=api.market_provider
    )
    results = await asyncio.gather(
        *[
            repo.save_plan_if_revision(
                scope="this_month",
                month="2026-09",
                total_amount=Decimal(amount),
                currency="HKD",
                expected_source_revision=current["source_revision"],
                expected_scope_fingerprint=current["scope_fingerprint"],
                as_of_date=date(2026, 9, 15),
            )
            for amount in ["120", "130"]
        ],
        return_exceptions=True,
    )
    successes = [r for r in results if isinstance(r, dict)]
    failures = [r for r in results if isinstance(r, Exception)]
    assert len(successes) == len(failures) == 1, results
    assert "changed after proposal" in str(failures[0])
    assert successes[0]["total_amount"] in [120, 130]
    assert successes[0]["spent"] == 25


@pytest.mark.asyncio
async def test_newest_template_is_not_silently_replaced_by_older_currency(api):
    from vestry.ledger.models import BudgetModel

    ledger = await seed_api(api)
    response = await api.put(
        "/budgets/plan",
        json={
            "scope": "from_month",
            "month": "2026-09",
            "total_amount": "200",
            "currency": "HKD",
        },
    )
    assert response.status_code == 200, response.text
    async with db.session_scope() as session:
        row = await session.scalar(
            select(BudgetModel).where(
                BudgetModel.ledger_id == UUID(ledger),
                BudgetModel.period_value == "2026-09",
            )
        )
        row.comparison_currency = (
            "USD"  # Frozen legacy inconsistency, not a current writer.
        )
        bad_id = str(row.id)
    query = {"month": "2026-10", "as_of_date": "2026-10-08"}
    projected = await api.get("/budgets/plan", params=query)
    assert projected.status_code == 200, projected.text
    assert projected.json()["total_amount"] == 1560
    assert projected.json()["effective_month"] == "2026-09"
    # Exact-month overrides still win, without deleting/relabeling the old template.
    response = await api.put(
        "/budgets/plan",
        json={
            "scope": "this_month",
            "month": "2026-10",
            "total_amount": "150",
            "currency": "HKD",
        },
    )
    assert response.status_code == 200, response.text
    assert (
        response.json()["total_amount"] == 150
        and response.json()["source_type"] == "override"
    )
    assert (
        await api.get(
            "/budgets/plan", params={"month": "2026-08", "as_of_date": "2026-08-15"}
        )
    ).json()["total_amount"] == 100
    async with db.session_scope() as session:
        row = await session.get(BudgetModel, UUID(bad_id))
        assert row.comparison_currency == "USD" and row.amount == 200


@pytest.mark.asyncio
async def test_category_undo_restores_original_budget_after_display_currency_switch(
    api,
):
    response = await api.post(
        "/categories", json={"name": "Undo fixture", "category_type": "expense"}
    )
    assert response.status_code == 200, response.text
    category = response.json()["id"]
    ledger = (await api.get("/ledgers")).json()["items"][0]["id"]
    # The category deletion path resets current/future allocations.
    from vestry.ledger.business_date import ledger_business_date

    month = ledger_business_date().isoformat()[:7]
    response = await api.put(
        "/budgets",
        json={
            "period_type": "month",
            "period_value": month,
            "amount": "100",
            "currency": "HKD",
            "category_id": category,
        },
    )
    assert response.status_code == 200, response.text
    response = await api.delete(f"/categories/{category}")
    assert response.status_code == 200, response.text
    token = response.json()["undo_token"]
    changed = await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "USD"})
    assert changed.status_code == 200, changed.text
    undo = await api.post("/categories/undo-delete", json={"undo_token": token})
    assert undo.status_code == 200, undo.text
    restored = (await api.get("/budgets")).json()["items"]
    assert len(restored) == 1 and restored[0]["comparison_amount_base"] == 100


@pytest.mark.asyncio
async def test_sentry_tool_handler_chain_matches_api_money(api):
    from vestry.application.services.vql import build_domain_engine

    ledger = await seed_api(api)
    async with db.session_scope() as session:
        owner = (await session.get(LedgerModel, UUID(ledger))).owner_user_id
    engine = build_domain_engine(api.market_provider)
    arguments = {"month": "2026-09", "as_of": "2026-09-15"}
    for currency, total, spent, remaining in [
        ("HKD", 100, 25, 75),
        ("GBP", 10, 2.5, 7.5),
    ]:
        assert (
            await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": currency})
        ).status_code == 200
        with ledger_owner_scope(owner):
            result = await engine.execute(
                {
                    "queries": [
                        {
                            "name": "definition",
                            "domain": "budget",
                            "view": "definition",
                            "parameters": arguments,
                        },
                        {
                            "name": "execution",
                            "domain": "budget",
                            "parameters": arguments,
                        },
                    ]
                }
            )
            definition = next(
                item["data"]
                for item in result["sources"]
                if "spent" not in item["data"]
            )
            execution = next(
                item["data"] for item in result["sources"] if "spent" in item["data"]
            )
        response = await api.get(
            "/budgets/plan", params={"month": "2026-09", "as_of_date": "2026-09-15"}
        )
        assert response.status_code == 200, response.text
        assert (
            Decimal(str(definition["total_amount"]))
            == Decimal(str(execution["total_amount"]))
            == response.json()["total_amount"]
            == total
        )
        assert definition["currency"] == execution["currency"] == currency
        assert Decimal(str(execution["spent"])) == Decimal(str(spent)) and Decimal(
            str(execution["remaining"])
        ) == Decimal(str(remaining))
        assert (
            definition["source_revision"]
            == execution["source_revision"]
            == response.json()["source_revision"]
        )


@pytest.mark.asyncio
async def test_hkd_10000_to_gbp_projects_every_budget_money_field_and_roundtrips(api):
    """One source definition, all read surfaces; rate 0.1 is an explicit test quote."""
    from vestry.ledger.models import BudgetModel

    ledger = await seed_api(api, expense="2500", tags=["Fixed Expenses"])
    categories_response = await api.get("/categories")
    # Resolve the seeded category through the actual definition API.
    categories_data = categories_response.json()
    category_rows = (
        categories_data.get("items", categories_data)
        if isinstance(categories_data, dict)
        else categories_data
    )
    category = next(row["id"] for row in category_rows if row["name"] == "Food")
    saved = await api.put(
        "/budgets/plan",
        json={
            "scope": "this_month",
            "month": "2026-09",
            "total_amount": "10000",
            "currency": "HKD",
            "allocations": [{"category_id": category, "amount": "5000"}],
            "tag_allocations": [{"tag": "Fixed Expenses", "amount": "6000"}],
        },
    )
    assert saved.status_code == 200, saved.text
    query = {"month": "2026-09", "as_of_date": "2026-09-15"}
    original = (await api.get("/budgets/plan", params=query)).json()

    async def stored():
        async with db.session_scope() as session:
            rows = (
                await session.scalars(
                    select(BudgetModel)
                    .where(BudgetModel.ledger_id == UUID(ledger))
                    .order_by(BudgetModel.id)
                )
            ).all()
            return [
                {
                    column.name: getattr(row, column.name)
                    for column in BudgetModel.__table__.columns
                }
                for row in rows
            ]

    definitions = await stored()
    assert (
        await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "GBP"})
    ).status_code == 200
    response = await api.get("/budgets/plan", params=query)
    assert response.status_code == 200, response.text
    converted = response.json()
    assert converted["total_amount"] == 1000
    assert converted["allocated_amount"] == 500
    assert converted["tag_allocated_amount"] == 600
    assert converted["currency"] == "GBP"
    assert converted["spent"] == 250 and converted["remaining"] == 750
    assert converted["categories"][0]["spent"] == 250
    assert converted["tags"][0]["spent"] == 250
    checked = []

    def compare(before, after, path="plan"):
        if isinstance(before, dict):
            for key, value in before.items():
                location = f"{path}.{key}"
                if isinstance(value, (int, float)) and (
                    key.endswith("_amount")
                    or key
                    in {"amount", "spent", "remaining", "projected_remaining_spend"}
                ):
                    assert abs(
                        Decimal(str(after[key])) - Decimal(str(value)) / 10
                    ) <= Decimal("0.01"), location
                    checked.append(location)
                elif key.endswith(("_pct", "_day_count")):
                    assert after[key] == value, location
                elif isinstance(value, (dict, list)):
                    compare(value, after[key], location)
        elif isinstance(before, list):
            assert len(before) == len(after)
            for index, (left, right) in enumerate(zip(before, after, strict=True)):
                compare(left, right, f"{path}[{index}]")

    compare(original, converted)
    assert len(checked) >= 20
    history = await api.get(
        "/budgets/plan/history",
        params={
            "start_month": "2026-08-01",
            "end_month": "2026-09-01",
            "as_of_date": "2026-09-15",
            "assume_total": "999",
        },
    )
    assert history.status_code == 200, history.text
    assert [point["total_amount"] for point in history.json()["points"]] == [10, 1000]
    assert history.json()["points"][1]["spent"] == converted["spent"]
    for family in ("all", "category", "tag"):
        comparison = await api.get(
            "/budgets/comparison",
            params={
                "period_type": "month",
                "period_value": "2026-09",
                "scope_family": family,
            },
        )
        assert comparison.status_code == 200, comparison.text
        assert all(item["currency"] == "GBP" for item in comparison.json()["items"])
        expected_total = {"all": 1000, "category": 500, "tag": 600}[family]
        assert comparison.json()["total_budget"] == expected_total
    assert await stored() == definitions
    assert (
        await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "HKD"})
    ).status_code == 200
    assert (await api.get("/budgets/plan", params=query)).json() == original
    assert await stored() == definitions
    print(
        "BUDGET_DISPLAY_E2E",
        {
            "HKD": original["total_amount"],
            "GBP": converted["total_amount"],
            "money_fields_checked": len(checked),
            "source_rows_unchanged": True,
        },
    )


@pytest.mark.asyncio
async def test_missing_fx_does_not_block_switch_or_relabel_budget(api, monkeypatch):
    from unittest.mock import AsyncMock

    ledger = await seed_api(api)
    before = (await api.get("/budgets")).json()
    monkeypatch.setattr(
        api.market_provider, "get_historical_fx_pair_rates", AsyncMock(return_value={})
    )
    assert (
        await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "GBP"})
    ).status_code == 200
    response = await api.get(
        "/budgets/plan", params={"month": "2026-09", "as_of_date": "2026-09-15"}
    )
    assert response.status_code == 400, response.text
    assert "Missing FX" in response.text
    assert (await api.get("/budgets")).json() == before
    assert db._engine.pool.checkedout() == 0
    assert (
        await api.patch(f"/ledgers/{ledger}", json={"reporting_currency": "HKD"})
    ).status_code == 200
    assert (
        await api.get(
            "/budgets/plan", params={"month": "2026-09", "as_of_date": "2026-09-15"}
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_budget_history_batches_plan_selection_sql(api):
    import json
    import time

    from sqlalchemy import event

    await seed_api(api)
    statements = []
    bound = []

    def observe(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)
            bound.append((statement, _parameters))

    event.listen(db._engine.sync_engine, "before_cursor_execute", observe)
    started = time.perf_counter()
    try:
        response = await api.get(
            "/budgets/plan/history",
            params={
                "start_month": "2025-10-01",
                "end_month": "2026-09-01",
                "as_of_date": "2026-09-15",
                "assume_total": "999",
            },
        )
    finally:
        event.remove(db._engine.sync_engine, "before_cursor_execute", observe)
    assert response.status_code == 200, response.text
    budget_queries = [sql for sql in statements if "FROM budgets" in sql]
    result = {
        "budget_selects": len(budget_queries),
        "total_selects": len(statements),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
    }
    print("BUDGET_HISTORY_SQL", result)
    if path := os.environ.get("BUDGET_SQL_RESULT"):
        Path(path).write_text(json.dumps(result, indent=2))
    assert [point["total_amount"] for point in response.json()["points"]] == [
        999
    ] * 10 + [100, 100]
    assert len(budget_queries) == 1

    if plan_path := os.environ.get("SQL_PLAN_RESULT"):
        selected = next(
            (sql, parameters) for sql, parameters in bound if "FROM budgets" in sql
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
