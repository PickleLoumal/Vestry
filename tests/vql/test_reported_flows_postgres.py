"""Native financial reductions over 2,003 source records in isolated PostgreSQL."""

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import (
    Date,
    Integer,
    Numeric,
    String,
    case,
    cast,
    column,
    func,
    literal,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB

from tests.support.vql_database import relational_session
from vestry.ledger.analysis_scope import CategoryView, FinancialAnalysisScope
from vestry.ledger.cashflow_windows import CashFlowWindow
from vestry.ledger.repositories import analytics


@pytest.fixture
async def source(monkeypatch):
    series = (
        func.generate_series(1, 2003)
        .table_valued(column("n", Integer))
        .render_derived()
    )
    n = series.c.n
    fixed = (n == 2) | ((n >= 4) & (n <= 1003))

    def snapshot(identifier, root, name):
        return literal(
            {
                "id": identifier,
                "root_id": root,
                "root_name": root,
                "name": name,
                "path": root + " / " + name,
            },
            JSONB,
        )

    statement = select(
        cast(n, String).label("transaction_id"),
        cast(n, String).label("journal_entry_id"),
        literal(date(2026, 9, 2), Date).label("occurred_at"),
        literal("Recorded entry").label("description"),
        literal("category").label("category_id"),
        case(
            (n == 1, snapshot("salary", "Income", "Salary")),
            (fixed, snapshot("one", "Housing", "Historical Food")),
            else_=snapshot("two", "Food", "Historical Food"),
        ).label("category_snapshot"),
        case((n == 1, "income"), else_="expense").label("flow_type"),
        case(
            (n == 1, Decimal(100)),
            (n == 2, Decimal(-20)),
            (n == 3, Decimal(-30)),
            else_=Decimal("-1.005"),
        )
        .cast(Numeric)
        .label("amount_signed"),
        case((n < 4, "HKD"), else_="CNY").label("currency"),
        case(
            (n == 1, literal([], JSONB)),
            (fixed, literal(["Fixed Expenses"], JSONB)),
            else_=literal(["Daily Expenses"], JSONB),
        ).label("tags"),
        literal(False).label("exclude_from_budget"),
        literal(False).label("exclude_from_ei"),
    ).select_from(series)
    async with relational_session() as session:

        @asynccontextmanager
        async def scope():
            yield session

        monkeypatch.setattr(analytics, "session_scope", scope)

        def posted(**parameters):
            rows = statement.subquery()
            predicates = []
            for name, operation in (("start_date", "__ge__"), ("end_date", "__le__")):
                if parameters.get(name) is not None:
                    predicates.append(
                        getattr(rows.c.occurred_at, operation)(parameters[name])
                    )
            if parameters.get("flow_type"):
                predicates.append(rows.c.flow_type == parameters["flow_type"])
            return select(rows).where(*predicates)

        monkeypatch.setattr(analytics, "posted_flow_relation", posted)
        repo = analytics.LedgerAnalyticsRepository(market_data_provider=None)
        ledger = uuid4()
        monkeypatch.setattr(
            repo, "_analytics_ledger_id", AsyncMock(return_value=ledger)
        )
        monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
        monkeypatch.setattr(repo, "_today", lambda: date(2026, 10, 17))
        quotes = AsyncMock(
            return_value={
                ("CNY", "HKD", date(2026, 9, 2)): Decimal("1.25"),
            }
        )
        monkeypatch.setattr(repo._fx_service, "ensure_historical_rates", quotes)
        monkeypatch.setattr(
            repo, "_convert_to_base", AsyncMock(side_effect=AssertionError("row FX"))
        )
        yield repo, ledger, session, quotes


@pytest.mark.asyncio
async def test_posted_reporting_rows_keep_history_and_round_per_transaction(source):
    repo, ledger, session, quotes = source
    rows = await repo.load_posted_flow_rows(
        session=session, ledger_id=ledger, base_currency="HKD"
    )
    assert len(rows) == 2003
    by_id = {row["id"]: row for row in rows}
    assert by_id["4"]["category"] == "Housing / Historical Food"
    assert by_id["1004"]["category"] == "Food / Historical Food"
    assert by_id["4"]["category_id"] == "one"
    assert by_id["1004"]["category_id"] == "two"
    assert all(by_id[str(i)]["amount_base"] == Decimal("1.26") for i in range(4, 2004))
    quotes.assert_awaited_once()
    assert quotes.await_args.args[0] == (("CNY", "HKD", date(2026, 9, 2)),)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tag,expense,income",
    [(None, 2570, 100), ("Daily Expenses", 1290, 0), ("__untagged__", 0, 100)],
)
@pytest.mark.parametrize("category_view", list(CategoryView))
async def test_cashflow_and_category_aggregates_do_not_expand_source_rows(
    source, monkeypatch, tag, expense, income, category_view
):
    repo, ledger, _session, quotes = source
    monkeypatch.setattr(
        repo,
        "load_posted_flow_rows",
        AsyncMock(side_effect=AssertionError("full row expansion")),
    )
    window = CashFlowWindow.resolve(
        months=3, mode="complete_months", as_of=date(2026, 10, 17)
    )
    scope = FinancialAnalysisScope.create(
        ledger_id=str(ledger),
        window=window,
        reporting_currency="HKD",
        category_view=category_view,
    )
    primary, expenses, incomes, fixed, daily = await repo.get_cashflow_breakdowns(
        scope=scope, tag=tag
    )
    assert sum(row["expense"] for row in primary) == expense
    assert sum(row["income"] for row in primary) == income
    assert sum(row["amount"] for row in expenses) == expense
    assert sum(row["amount"] for row in incomes) == income
    assert sum(row["expense"] for row in fixed) == 1280
    assert sum(row["expense"] for row in daily) == 1290
    assert primary[1]["transaction_count"] == 0
    assert isinstance(primary[1]["income"], Decimal)
    quotes.assert_awaited_once()
    if tag is None:
        assert primary[0]["transaction_count"] == 2003
        assert len(expenses) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("group_by", ["category", "day", "week", "month"])
async def test_period_reduces_in_postgres_and_keeps_all_requested_details(
    source, monkeypatch, group_by
):
    repo, _ledger, _session, _quotes = source
    monkeypatch.setattr(
        repo,
        "load_posted_flow_rows",
        AsyncMock(side_effect=AssertionError("full row expansion")),
    )
    result = await repo.get_expenses_by_period(
        start_date="2026-09-01",
        end_date="2026-09-30",
        group_by=group_by,
        include_transactions=True,
        top_n=1,
        compare_to="prev_period",
    )
    assert result["total_expense"] == Decimal(2570)
    assert result["source_transaction_count"] == 2002
    assert result["matched_transaction_count"] == 2002
    assert len(result["transactions"]) == 2002
    assert sum(row["amount"] for row in result["transactions"]) == Decimal(2570)
    assert result["comparison"]["prev_total"] == Decimal(0)
    assert result["comparison"]["change_pct"] is None
    assert result["comparison"]["percentage_unavailable_reason"] == "zero_baseline"
    if group_by == "category":
        assert len(result["categories"]) == 1
        assert result["categories"][0]["amount"] == Decimal(1290)
        assert result["categories"][0]["transaction_count"] == 1001
        assert (
            result["categories"][0]["percentage"] == Decimal(1290) / Decimal(2570) * 100
        )
    else:
        assert result["trend"][0]["amount"] == Decimal(2570)
        assert (
            result["trend"][0]["period"]
            == {"day": "2026-09-02", "week": "2026-W36", "month": "2026-09"}[group_by]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind,categories,total,source_count,matched_count",
    [
        ("expense", None, "2570", 2002, 2002),
        ("expense", ["Housing"], "1280", 2002, 1001),
        ("income", None, "100", 1, 1),
        ("income", ["absent"], "0", 1, 0),
    ],
)
async def test_total_only_flow_omits_unrequested_group_and_detail_queries(
    source, monkeypatch, kind, categories, total, source_count, matched_count
):
    from unittest.mock import Mock

    from vestry.ledger.services import reported_flow
    from vestry.postgres_relations import PostgresRelations

    repo, _ledger, _session, _quotes = source
    grouping = Mock(side_effect=AssertionError("unrequested grouping"))
    monkeypatch.setattr(reported_flow, "period_breakdown_relation", grouping)
    executed = []
    execute = PostgresRelations.execute_results

    async def capture(self, session, expressions, **kwargs):
        executed.append(set(expressions))
        return await execute(self, session, expressions, **kwargs)

    monkeypatch.setattr(PostgresRelations, "execute_results", capture)
    read = (
        repo.get_expenses_by_period if kind == "expense" else repo.get_income_by_period
    )
    result = await read(
        start_date="2026-09-01",
        end_date="2026-09-30",
        categories=categories,
        category_match="root",
        group_by=None,
    )
    assert result[f"total_{kind}"] == Decimal(total)
    assert result["source_transaction_count"] == source_count
    assert result["matched_transaction_count"] == matched_count
    assert result["currency"] == "HKD"
    assert executed == [{"source", "matched"}]
    grouping.assert_not_called()


@pytest.fixture
async def period_source(monkeypatch):
    from sqlalchemy import Boolean, values

    async with relational_session() as session:

        @asynccontextmanager
        async def scope():
            yield session

        monkeypatch.setattr(analytics, "session_scope", scope)
        repo = analytics.LedgerAnalyticsRepository(market_data_provider=None)
        monkeypatch.setattr(
            repo, "_analytics_ledger_id", AsyncMock(return_value=uuid4())
        )
        monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
        monkeypatch.setattr(
            repo,
            "load_posted_flow_rows",
            AsyncMock(side_effect=AssertionError("row expansion")),
        )

        def install(records):
            table = values(
                column("id", String),
                column("transaction_date", Date),
                column("amount_base", Numeric),
                column("category_path", String),
                column("category_id", String),
                column("root_category_id", String),
                column("root_category_name", String),
                column("category_name", String),
                column("description", String),
                column("missing_category_history", Boolean),
                name="period_fixture",
            ).data(
                [
                    (
                        str(i),
                        day,
                        Decimal(amount),
                        path,
                        path,
                        path.split(" / ")[0],
                        path.split(" / ")[0],
                        path.split(" / ")[-1],
                        "Recorded entry",
                        False,
                    )
                    for i, (day, amount, path) in enumerate(records)
                ]
            )

            async def relation(**parameters):
                return select(table).where(
                    table.c.transaction_date >= parameters["start_bound"],
                    table.c.transaction_date <= parameters["end_bound"],
                )

            monkeypatch.setattr(repo, "reporting_flow_relation", relation)

        yield repo, install


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["income", "expenses"])
@pytest.mark.parametrize("group_by", ["category", "day"])
async def test_period_comparison_applies_identical_native_filters(
    period_source, flow, group_by
):
    repo, install = period_source
    install(
        [
            (date(2026, 8, 5), "250", "Included / Child"),
            (date(2026, 8, 6), "99.99", "Included / Child"),
            (date(2026, 8, 7), "5000.01", "Included / Child"),
            (date(2026, 8, 8), "300", "Included / Excluded"),
            (date(2026, 7, 1), "100", "Included / Child"),
            (date(2026, 7, 2), "5000", "Included / Child"),
            (date(2026, 7, 3), "99.99", "Included / Child"),
            (date(2026, 7, 4), "5000.01", "Included / Child"),
            (date(2026, 7, 5), "200", "Included / Excluded"),
            (date(2026, 7, 6), "400", "Other"),
        ]
    )
    read = getattr(repo, f"get_{flow}_by_period")
    filters = {
        "categories": ["included"],
        "exclude_categories": ["included / excluded"],
        "category_match": "root",
        "min_amount": 100,
        "max_amount": 5000,
        "group_by": group_by,
    }
    current = await read(
        start_date="2026-08-01",
        end_date="2026-08-31",
        compare_to="prev_period",
        **filters,
    )
    previous = await read(start_date="2026-07-01", end_date="2026-07-31", **filters)
    total = "total_income" if flow == "income" else "total_expense"
    assert current[total] == Decimal(250)
    assert previous[total] == Decimal(5100)
    assert current["comparison"]["prev_total"] == previous[total]
    assert current["comparison"]["change_amount"] == Decimal(-4850)
    assert current["comparison"]["change_pct"] == Decimal(-4850) / Decimal(5100) * 100
    assert current["matched_transaction_count"] == 1
    assert current["source_transaction_count"] == 4


@pytest.mark.asyncio
async def test_calendar_category_comparison_binds_each_window_once(
    period_source, monkeypatch
):
    from types import SimpleNamespace

    from vestry.application.services.financial_analysis import expenses

    repo, install = period_source
    install(
        [
            (date(2026, 9, 2), "10.05", "Current"),
            (date(2026, 7, 3), "3.99", "Older"),
            (date(2026, 7, 20), "30.00", "Outside"),
        ]
    )
    bind = AsyncMock(wraps=repo.reporting_flow_relation)
    monkeypatch.setattr(repo, "reporting_flow_relation", bind)

    answer = await expenses(
        repo,
        as_of=date(2026, 9, 10),
        period="this_month",
        compare_to="calendar_month",
        comparison_months=2,
        group_by="category",
    )
    comparison = answer["expense_breakdown"]["comparison"]
    assert [
        (call.kwargs["start_bound"], call.kwargs["end_bound"])
        for call in bind.await_args_list
    ] == [(date(2026, month, 1), date(2026, month, 10)) for month in (9, 8, 7)]
    assert comparison["prev_total"] == 0
    assert comparison["change_amount"] == Decimal("10.05")
    assert comparison["change_pct"] is None
    assert comparison["percentage_unavailable_reason"] == "zero_baseline"
    assert comparison["trailing_average"] == Decimal("1.995")
    older = next(row for row in comparison["categories"] if row["path"] == "Older")
    assert older["category_id"] == "Older"
    assert older["trailing_average"] == Decimal("1.995")


@pytest.mark.asyncio
async def test_period_comparison_preserves_exact_bounds_and_decimal_totals(
    period_source,
):
    repo, install = period_source
    install(
        [
            (date(2026, 6, 30), "26051.704", "Salary"),
            (date(2026, 4, 30), "42279.269", "Salary"),
        ]
    )
    result = await repo.get_income_by_period(
        start_date="2026-05-01", end_date="2026-07-29", compare_to="prev_period"
    )
    assert result["total_income"] == Decimal("26051.704")
    assert result["comparison"] == {
        "compare_to": "prev_period",
        "current_start_date": "2026-05-01",
        "current_end_date": "2026-07-29",
        "previous_start_date": "2026-01-31",
        "previous_end_date": "2026-04-30",
        "prev_total": Decimal("42279.269"),
        "change_pct": Decimal("-16227.565") / Decimal("42279.269") * 100,
        "percentage_state": "available",
        "percentage_unavailable_reason": None,
        "change_amount": Decimal("-16227.565"),
    }


@pytest.mark.asyncio
async def test_root_selection_and_week_year_boundaries_are_native(period_source):
    repo, install = period_source
    install(
        [
            (date(2026, 12, 31), "100", "社交"),
            (date(2027, 1, 1), "250", "社交 / 聚会"),
            (date(2027, 1, 1), "80", "餐饮"),
            (date(2027, 1, 4), "50", "社交 / 聚会"),
        ]
    )
    options = {
        "start_date": "2026-12-31",
        "end_date": "2027-01-04",
        "categories": ["社交"],
        "category_match": "root",
        "top_n": 0,
    }
    grouped = await repo.get_expenses_by_period(**options)
    assert grouped["total_expense"] == Decimal(400)
    assert len(grouped["categories"]) == 1
    assert grouped["categories"][0]["name"] == "社交"
    assert grouped["categories"][0]["percentage"] == Decimal(100)
    weeks = await repo.get_expenses_by_period(group_by="week", **options)
    assert [(row["period"], row["amount"]) for row in weeks["trend"]] == [
        ("2026-W53", Decimal(350)),
        ("2027-W01", Decimal(50)),
    ]


@pytest.mark.asyncio
async def test_goal_and_period_use_database_interval_aggregates(source, monkeypatch):
    repo, _ledger, _session, _quotes = source
    monkeypatch.setattr(
        repo,
        "load_posted_flow_rows",
        AsyncMock(side_effect=AssertionError("full row expansion")),
    )
    monkeypatch.setattr(repo, "_load_position_series", AsyncMock(return_value={}))
    start, end = date(2026, 9, 1), date(2026, 9, 3)
    buckets = tuple((date(2026, 9, day), date(2026, 9, day)) for day in (1, 2, 3))
    period = await repo.get_cashflow_period(
        start_date=start, end_date=end, buckets=buckets
    )
    assert period["income"] == Decimal(100)
    assert period["expense"] == Decimal(2570)
    assert [row["expense"] for row in period["buckets"]] == [
        Decimal(0),
        Decimal(2570),
        Decimal(0),
    ]
    goal = await repo.get_goal_assessment_basis(
        position_dates=(end,),
        flow_start_date=start,
        flow_end_date=end,
        flow_buckets=buckets,
    )
    assert goal["flow"]["buckets"] == period["buckets"]
    gap = await repo.get_cashflow_period(
        start_date=start, end_date=end, buckets=(buckets[0], buckets[2])
    )
    assert gap["expense"] == period["expense"]
    assert sum(row["expense"] for row in gap["buckets"]) == Decimal(0)


@pytest.mark.asyncio
async def test_domain_consumers_share_the_same_posted_reporting_basis(
    source, monkeypatch
):
    from vestry.query_session import (
        QuerySession,
        query_session_scope,
        read_version_scope,
    )

    repo, ledger, session, _ = source
    load = AsyncMock(wraps=repo.reporting_flow_relation)
    monkeypatch.setattr(repo, "reporting_flow_relation", load)
    arguments = {
        "session": session,
        "ledger_id": ledger,
        "base_currency": "HKD",
        "start_bound": date(2026, 9, 1),
        "end_bound": date(2026, 9, 30),
        "tx_type": "expense",
        "respect_ei_exclusion": True,
    }
    query_session = QuerySession()
    with query_session_scope(query_session, ("actor", str(ledger))):
        with read_version_scope(1):
            outputs = [await repo.load_posted_flow_rows(**arguments) for _ in range(3)]
            assert all(len(rows) == 2002 for rows in outputs)
            assert outputs[0] == outputs[1] == outputs[2]
            assert load.await_count == 1
        with read_version_scope(2):
            assert await repo.load_posted_flow_rows(**arguments) == outputs[0]
            assert load.await_count == 2
        with query_session.writing():
            assert await repo.load_posted_flow_rows(**arguments) == outputs[0]
            assert await repo.load_posted_flow_rows(**arguments) == outputs[0]
            assert load.await_count == 4
        with read_version_scope(2):
            assert await repo.load_posted_flow_rows(**arguments) == outputs[0]
            assert load.await_count == 5


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        {"start_bound": date(2026, 9, 3)},
        {"end_bound": date(2026, 9, 1)},
        {"tx_type": "income"},
        {"tag": "Daily Expenses"},
        {"tag_operator": "not"},
        {"respect_ei_exclusion": True},
        {"respect_budget_exclusion": True},
        {"account_id": "00000000-0000-0000-0000-000000000001"},
    ],
)
async def test_posted_reporting_reuse_keeps_financial_selection(
    source, monkeypatch, change
):
    from vestry.query_session import (
        QuerySession,
        query_session_scope,
        read_version_scope,
    )

    repo, ledger, session, _ = source
    load = AsyncMock(wraps=repo.reporting_flow_relation)
    monkeypatch.setattr(repo, "reporting_flow_relation", load)
    args = {"session": session, "ledger_id": ledger, "base_currency": "HKD"}
    with (
        query_session_scope(QuerySession(), ("actor", str(ledger))),
        read_version_scope(1),
    ):
        await repo.load_posted_flow_rows(**args)
        await repo.load_posted_flow_rows(**(args | change))
    assert load.await_count == 2


@pytest.mark.asyncio
async def test_posted_reporting_shared_flight_owns_one_session_query(
    source, monkeypatch
):
    import asyncio

    from vestry.query_session import (
        QuerySession,
        query_session_scope,
        read_version_scope,
    )

    repo, ledger, session, _ = source
    load = AsyncMock(wraps=repo.reporting_flow_relation)
    monkeypatch.setattr(repo, "reporting_flow_relation", load)
    with (
        query_session_scope(QuerySession(), ("actor", str(ledger))),
        read_version_scope(1),
    ):
        outputs = await asyncio.gather(
            *[
                repo.load_posted_flow_rows(
                    session=session, ledger_id=ledger, base_currency="HKD"
                )
                for _ in range(3)
            ]
        )
    assert all(len(rows) == 2003 for rows in outputs)
    assert load.await_count == 1
