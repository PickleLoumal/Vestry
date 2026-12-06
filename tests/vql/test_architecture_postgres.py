"""Real PostgreSQL regressions for exact values, shared reads and snapshot ownership."""

import asyncio
import os
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import Column, Integer, MetaData, Numeric, Table, event, select

from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import engine as synthetic_engine
from vestry.application.services.ledger_commands.context import command_request_scope
from vestry.application.services.vql import build_domain_engine
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.query_session import QuerySession, query_session_scope
from vestry.vql.catalog import Catalog

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_native_account_read_preserves_database_money(card_case):
    expected = Decimal("1234567890123456.12")
    provider = card_case["transactions"]._market_data_provider
    writer = build_command_executor(provider)
    result = await writer.execute(
        {
            "commands": [
                {
                    "domain": "account",
                    "action": "insert",
                    "parameters": {
                        "rows": [
                            {
                                "name": "Architecture decimal probe",
                                "currency_code": "HKD",
                                "opening_balance": str(expected),
                            }
                        ]
                    },
                }
            ]
        }
    )
    row = result["sources"][0]["data"]["accounts"][0]
    account_id = row["id"]
    read = await build_domain_engine(provider).execute(
        {"queries": [{"name": "accounts", "domain": "account"}]}
    )
    observed = next(
        r for r in read["sources"][0]["data"]["accounts"] if r["id"] == account_id
    )["current_balance"]
    print(
        {
            "input": str(expected),
            "write_receipt_balance": row["current_balance"],
            "query_balance": observed,
            "difference": expected - Decimal(str(observed)),
            "query_type": type(observed).__name__,
        }
    )
    assert Decimal(str(observed)) == expected


async def test_subscription_command_uses_set_io(card_case):
    provider = card_case["transactions"]._market_data_provider
    writer = build_command_executor(provider)
    db = await initialize_ledger_engine()
    observations = []
    for count in (1, 8):
        statements = []

        def observe(
            _conn,
            _cursor,
            statement,
            _parameters,
            _context,
            _executemany,
            statements=statements,
        ):
            statements.append(statement.split()[0].upper())

        event.listen(db.sync_engine, "before_cursor_execute", observe)
        try:
            with command_request_scope(
                session_id="architecture-observation", actor=card_case["owner"]
            ):
                bundle = await writer.execute(
                    {
                        "commands": [
                            {
                                "domain": "subscription",
                                "action": "change",
                                "parameters": {
                                    "as_of": TODAY.isoformat(),
                                    "changes": [
                                        {
                                            "action": "create",
                                            "name": f"Review generic plan {count}-{i}",
                                            "amount": "10.25",
                                            "currency": "HKD",
                                            "account_id": card_case["cash"],
                                            "category_id": None,
                                            "tags": [],
                                            "auto_post": False,
                                            "schedule": {
                                                "frequency": "monthly",
                                                "subscription_date": TODAY.isoformat(),
                                                "timezone": "Asia/Hong_Kong",
                                            },
                                        }
                                        for i in range(count)
                                    ],
                                },
                            }
                        ]
                    }
                )
                assert bundle["committed"]
        finally:
            event.remove(db.sync_engine, "before_cursor_execute", observe)
        observations.append({"rows": count, "sql": dict(Counter(statements))})
    print({"subscription_write_sql": observations})
    assert observations[1]["sql"]["SELECT"] <= observations[0]["sql"]["SELECT"] + 2
    assert observations[1]["sql"]["INSERT"] <= observations[0]["sql"]["INSERT"] + 2


async def test_one_program_reads_one_database_snapshot(card_case):
    db = await initialize_ledger_engine()
    metadata = MetaData()
    table = Table(
        "vql_review_" + uuid4().hex,
        metadata,
        Column("id", Integer, primary_key=True),
        Column("amount", Numeric(24, 4)),
    )
    async with db.begin() as connection:
        await connection.run_sync(metadata.create_all)
        await connection.execute(table.insert().values(id=1, amount=10))
    ready = asyncio.Event()

    async def read_first(_args):
        async with session_scope() as session:
            amount = await session.scalar(select(table.c.amount))
        ready.set()
        return {
            "items": [
                {"transaction_id": "one", "amount": str(amount), "currency": "HKD"}
            ],
            "query_scope": {"ledger_id": str(card_case["ledger"])},
        }

    async def read_second(_args):
        await ready.wait()
        async with session_scope(independent=True) as session:
            await session.execute(table.update().values(amount=20))
        async with session_scope() as session:
            amount = await session.scalar(select(table.c.amount))
        return {
            "items": [
                {"transaction_id": "one", "amount": str(amount), "currency": "HKD"}
            ],
            "query_scope": {"ledger_id": str(card_case["ledger"])},
        }

    base, _ = synthetic_engine(n=1)
    relation = base.catalog.resolve("transaction")
    service = build_domain_engine(card_case["transactions"]._market_data_provider)
    service.catalog = Catalog(
        [
            replace(
                relation, view="first", producer="review.first", execute=read_first
            ),
            replace(
                relation, view="second", producer="review.second", execute=read_second
            ),
        ]
    )
    try:
        with query_session_scope(QuerySession(), ("review", str(card_case["ledger"]))):
            result = await service.execute(
                {
                    "queries": [
                        {"name": "first", "domain": "transaction", "view": "first"},
                        {"name": "second", "domain": "transaction", "view": "second"},
                    ]
                }
            )
        amounts = {
            name: result["sources"][i]["data"]["items"][0]["amount"]
            for i, name in enumerate(("first", "second"))
        }
        print(
            {
                "single_vql_program_values": amounts,
                "scope": (
                    "production engine and ledger_read_context, "
                    "synthetic relation handlers and isolated table"
                ),
                "external_write": "one deterministic concurrent update, from 10 to 20",
            }
        )
        assert Decimal(amounts["first"]) == 10 and Decimal(amounts["second"]) == 10
    finally:
        async with db.begin() as connection:
            await connection.run_sync(metadata.drop_all)


async def test_budget_definition_and_execution_share_domain_read(
    card_case, monkeypatch
):
    from vestry.application.services.budget_plan import BudgetPlanService

    calls = []
    original = BudgetPlanService.get_plan

    async def observed(self, *args, **kwargs):
        calls.append(kwargs)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(BudgetPlanService, "get_plan", observed)
    service = build_domain_engine(card_case["transactions"]._market_data_provider)
    with query_session_scope(QuerySession(), ("review", str(card_case["ledger"]))):
        await service.execute(
            {
                "queries": [
                    {
                        "name": "execution",
                        "domain": "budget",
                        "view": "default",
                        "parameters": {
                            "month": TODAY.strftime("%Y-%m"),
                            "as_of": TODAY.isoformat(),
                        },
                    },
                    {
                        "name": "definition",
                        "domain": "budget",
                        "view": "definition",
                        "parameters": {
                            "month": TODAY.strftime("%Y-%m"),
                            "as_of": TODAY.isoformat(),
                        },
                    },
                ]
            }
        )
    print({"get_plan_calls": len(calls), "arguments": calls})
    assert len(calls) == 1


async def test_stored_domain_aggregations_never_expand_assessments(
    card_case, monkeypatch
):
    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.goal_assessment import GoalAssessmentService
    from vestry.application.services.ledger_reads import LedgerReadService
    from vestry.postgres_relations import PostgresRelations

    async def expanded(*_args, **_kwargs):
        raise AssertionError(
            "Stored field operations must stay in the source SQL graph"
        )

    for method in ("accounts_summary", "subscriptions_summary", "installments_summary"):
        monkeypatch.setattr(LedgerReadService, method, expanded)
    monkeypatch.setattr(GoalAssessmentService, "portfolio", expanded)
    monkeypatch.setattr(
        PostgresRelations,
        "bind_values",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("No row array rebinding")
        ),
    )
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    result = await engine.execute(
        {
            "queries": [
                {
                    "name": domain,
                    "domain": domain,
                    "parameters": {"as_of": TODAY.isoformat()}
                    if domain == "subscription"
                    else {},
                }
                for domain in ("account", "subscription", "installment", "goal")
            ],
            "views": [
                {
                    "name": f"{domain}_count",
                    "source": domain,
                    "aggregates": [{"name": "count", "op": "count"}],
                }
                for domain in ("account", "subscription", "installment", "goal")
            ],
        }
    )
    rows = scalar_datasets(result)
    assert Decimal(rows["account_count"]["rows"][0]["count"]) >= 2
    for domain in ("subscription", "installment", "goal"):
        assert Decimal(rows[f"{domain}_count"]["rows"][0]["count"]) == 0


async def test_subscription_amount_period_and_metric_share_native_sql(
    card_case, monkeypatch
):
    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.ledger_reads import LedgerReadService
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
    from vestry.postgres_relations import PostgresRelations

    repo = LedgerSubscriptionRepository(
        market_data_provider=card_case["transactions"]._market_data_provider
    )
    await repo.apply_changes(
        [
            {
                "action": "create",
                "name": cadence,
                "amount": amount,
                "currency": "HKD",
                "account_id": card_case["cash"],
                "schedule": {
                    "frequency": cadence,
                    "subscription_date": TODAY,
                    "timezone": "Asia/Hong_Kong",
                },
            }
            for cadence, amount in (("monthly", "10.25"), ("yearly", "120"))
        ],
        as_of=TODAY,
    )

    async def expanded(*_a, **_k):
        raise AssertionError(
            "No schedule/assessment expansion for contract column arithmetic"
        )

    monkeypatch.setattr(LedgerReadService, "subscriptions_summary", expanded)
    monkeypatch.setattr(
        PostgresRelations,
        "bind_values",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("No array rebinding")),
    )
    result = await build_domain_engine(
        card_case["transactions"]._market_data_provider
    ).execute(
        {
            "queries": [
                {
                    "name": "subscriptions",
                    "domain": "subscription",
                    "parameters": {"as_of": TODAY.isoformat()},
                }
            ],
            "views": [
                {
                    "name": "monthly",
                    "source": "subscriptions",
                    "derive": [
                        {
                            "name": "monthly_amount",
                            "op": "expression",
                            "expression": "period_equivalent(amount, 'month')",
                        }
                    ],
                }
            ],
            "metrics": [
                {"name": "total", "expression": "sum(monthly.monthly_amount) * 2"}
            ],
            "outputs": ["total"],
        }
    )
    assert Decimal(scalar_datasets(result)["total"]["rows"][0]["value"]) == Decimal(
        "40.50"
    )
    from tests.vql.test_native_sources_postgres import replay

    replay(result)


async def test_budget_domain_contract_keeps_exact_stored_amounts(card_case):
    from vestry.application.services.budget_plan import BudgetPlanService
    from vestry.ledger.repositories.budget import LedgerBudgetRepository
    from vestry.ledger.repositories.category import LedgerCategoryRepository

    provider = card_case["transactions"]._market_data_provider
    root = await LedgerCategoryRepository().create(name="Exact budget category")
    amount = Decimal("1234567890123456.12")
    repo = LedgerBudgetRepository(market_data_provider=provider)
    await repo.save_plan(
        scope="this_month",
        month="2026-10",
        total_amount=amount,
        currency="HKD",
        allocations=[{"category_id": root["id"], "amount": Decimal("1000.01")}],
    )
    result = await BudgetPlanService(repo).get_plan(month="2026-10", as_of_date=TODAY)
    assert result.total_amount == amount
    (allocated,) = (
        item for item in result.categories if item.category_id == root["id"]
    )
    assert allocated.allocated_amount == Decimal("1000.01")
    assert isinstance(result.forecast.expected_amount, Decimal)
    assert result.model_dump(mode="json")["total_amount"] == str(amount)


async def test_join_preserves_currency_and_cadence_coordinates(card_case, monkeypatch):
    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.ledger_reads import LedgerReadService
    from vestry.ledger.repositories.category import LedgerCategoryRepository
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

    provider = card_case["transactions"]._market_data_provider
    category = await LedgerCategoryRepository().create(name="Annual plans")
    await LedgerSubscriptionRepository(market_data_provider=provider).create(
        name="Coordinate regression",
        amount=Decimal(120),
        currency="HKD",
        account_id=card_case["cash"],
        category_id=category["id"],
        schedule={
            "frequency": "yearly",
            "subscription_date": TODAY,
            "timezone": "Asia/Hong_Kong",
        },
        as_of=TODAY,
    )

    async def no_expansion(*_args, **_kwargs):
        raise AssertionError("Stored-field query expanded a complete domain read")

    monkeypatch.setattr(LedgerReadService, "subscriptions_summary", no_expansion)
    bundle = await build_domain_engine(provider).execute(
        {
            "queries": [
                {
                    "name": "plans",
                    "domain": "subscription",
                    "parameters": {"as_of": TODAY.isoformat()},
                },
                {"name": "categories", "domain": "category"},
            ],
            "joins": [
                {
                    "name": "joined",
                    "left": "plans",
                    "right": "categories",
                    "on": {"category_id": "category_id"},
                    "cardinality": "many_to_one",
                }
            ],
            "views": [
                {
                    "name": "monthly",
                    "source": "joined",
                    "derive": [
                        {
                            "name": "equivalent",
                            "op": "expression",
                            "expression": "period_equivalent(left.amount, 'month')",
                        }
                    ],
                    "columns": ["equivalent"],
                }
            ],
            "outputs": ["monthly"],
        }
    )
    assert Decimal(scalar_datasets(bundle)["monthly"]["rows"][0]["equivalent"]) == 10
    column = bundle["items"]["monthly"]["columns"]["equivalent"]
    assert column["currency"] == "HKD" and column["per_unit"] == "month"


async def test_http_keeps_numeric_budget_and_installment_views(card_case, monkeypatch):
    from uuid import UUID, uuid4

    import httpx
    from fastapi import FastAPI

    from vestry.ledger.repositories.budget import LedgerBudgetRepository
    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.presentation.dependencies.providers import get_market_data_engine
    from vestry.presentation.routers import budgets, installments

    provider = card_case["transactions"]._market_data_provider
    monkeypatch.setattr(installments, "get_market_data_engine", lambda: provider)
    app = FastAPI()
    app.include_router(budgets.router, prefix="/budgets")
    app.include_router(installments.router, prefix="/installments")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID(card_case["owner"]),
        username="http-boundary",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_market_data_engine] = lambda: provider
    await LedgerBudgetRepository(market_data_provider=provider).save_plan(
        scope="this_month",
        month="2026-10",
        total_amount=Decimal("1000.01"),
        currency="HKD",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/budgets/plan",
            params={"month": "2026-10", "as_of_date": TODAY.isoformat()},
        )
        assert response.status_code == 200, response.text
        assert response.json()["total_amount"] == 1000.01
        assert isinstance(response.json()["forecast"]["expected_amount"], (int, float))
        response = await client.post(
            "/installments",
            json={
                "name": "HTTP exact contract",
                "amount_basis": "principal_total",
                "amount": "100.03",
                "fee_basis": "none",
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 3,
                "start_date": TODAY.isoformat(),
                "account_id": card_case["card"],
                "idempotency_key": str(uuid4()),
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["amount"] == 100.03
        assert all(
            isinstance(row["total"], (int, float))
            for row in response.json()["schedule"]
        )
    bundle = await build_domain_engine(provider).execute(
        {"queries": [{"name": "contracts", "domain": "installment"}]}
    )
    assert bundle["sources"][0]["data"]["items"][0]["amount"] == "100.0300"


@pytest.mark.parametrize("path", ["/budgets/plan", "/budgets/forecast"])
async def test_budget_http_read_authenticates_before_opening_snapshot(
    card_case, monkeypatch, path
):
    import httpx
    from fastapi import FastAPI

    from vestry.application.services.account_lifecycle import AccountLifecycleMiddleware
    from vestry.application.services.profiles import ProfileService
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.presentation.dependencies import auth, get_market_data_engine
    from vestry.presentation.routers import budgets

    owner = card_case["owner"]
    provider = card_case["transactions"]._market_data_provider
    monkeypatch.setenv("VESTRY_SESSION_SECRET", "synthetic-budget-route-secret")
    monkeypatch.setattr(auth, "_supabase_auth_enabled", lambda: True)
    await ProfileService().get_or_create_from_supabase_claims(
        auth_user_id=owner, email=None
    )
    app = FastAPI()
    app.add_middleware(AccountLifecycleMiddleware)
    app.include_router(budgets.router, prefix="/budgets")
    app.dependency_overrides[get_market_data_engine] = lambda: provider
    params = {"as_of_date": TODAY.isoformat()}
    if path == "/budgets/plan":
        params["month"] = TODAY.strftime("%Y-%m")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # Each HTTP request starts without the owner scope used to seed the fixture.
        with ledger_owner_scope(None):
            client.cookies.set(
                auth.USER_SESSION_COOKIE_NAME,
                auth.issue_user_session_cookie(user_id=owner),
            )
            response = await client.get(path, params=params)
        assert response.status_code == 200, response.text
        assert response.json()["ledger_id"] == str(card_case["ledger"])
        if path == "/budgets/plan":
            assert response.json()["unavailable_reason"] == "no_effective_plan"
        client.cookies.clear()
        with ledger_owner_scope(None):
            anonymous = await client.get(path, params=params)
        assert anonymous.status_code == 401
