"""
Tests for LedgerAnalyticsRepository (PostgreSQL ledger).

Replaces test_firefly_sql_repo.py after Firefly/MariaDB removal.
"""

from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, patch
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.cashflow_windows import PeriodComparisonWindow, resolve_period_bounds
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.services.posted_flow import posted_flow_type


def test_repo_interface():
    """Verify LedgerAnalyticsRepository has expected methods."""
    repo = LedgerAnalyticsRepository(
        ledger_id=None, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    assert hasattr(repo, "get_net_worth")
    assert hasattr(repo, "get_monthly_cashflow")
    assert hasattr(repo, "get_category_breakdown")
    assert hasattr(repo, "connect")
    assert hasattr(repo, "close")


@pytest.mark.parametrize(
    ("entry_kind", "posting_role", "amount_signed", "expected"),
    [
        ("transfer", "source", Decimal("-100"), None),
        ("transfer", "destination", Decimal("100"), None),
        ("fx_exchange", "source", Decimal("-100"), None),
        ("fx_exchange", "destination", Decimal("780"), None),
        ("transfer", "transfer_fee", Decimal("-3"), "expense"),
        ("fx_exchange", "transfer_fee", Decimal("-3"), "expense"),
        ("fx_exchange", "transfer_fee", Decimal("3"), None),
    ],
)
@pytest.mark.asyncio
async def test_posted_flow_classifier_counts_only_transfer_fee_as_transfer_expense(
    entry_kind: str,
    posting_role: str,
    amount_signed: Decimal,
    expected: str | None,
) -> None:
    from sqlalchemy import literal, select

    from tests.support.vql_database import relational_session

    async with relational_session() as session:
        result = await session.scalar(
            select(
                posted_flow_type(
                    literal(entry_kind), literal(posting_role), literal(amount_signed)
                )
            )
        )
    assert result == expected


@pytest.mark.asyncio
async def test_net_worth_includes_only_active_goal_funding_system_accounts(
    monkeypatch,
) -> None:
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    statements: list[str] = []

    class _Scalars:
        @staticmethod
        def all():
            return []

    class _Result:
        @staticmethod
        def scalars():
            return _Scalars()

        @staticmethod
        def all():
            return []

    class _Session:
        async def execute(self, statement):
            statements.append(str(statement))
            return _Result()

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope",
        _session_scope,
    )
    monkeypatch.setattr(
        repo,
        "_analytics_ledger_id",
        AsyncMock(return_value=uuid4()),
    )
    monkeypatch.setattr(
        repo,
        "_reporting_currency",
        AsyncMock(return_value="HKD"),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.compute_account_balances",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.load_active_installment_exposures",
        AsyncMock(return_value=[]),
    )

    result = await repo.get_net_worth()

    assert result["net_worth"] is None
    assert result["coverage"]["availability"] == "unavailable"
    assert len(statements) == 2
    sql = statements[0]
    assert "accounts.is_system IS false" in sql
    assert "accounts.system_purpose =" in sql
    assert "goal_funding_bindings.active_binding IS true" in sql


def test_resolve_last_complete_months_excludes_current_month() -> None:
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    start, end, label = resolve_period_bounds(
        period="last_3_complete_months",
        start_date=None,
        end_date=None,
    )

    assert label == "last_3_complete_months"
    assert start is not None
    assert end is not None
    assert start.day == 1
    assert end < repo._start_of_month(repo._today())
    assert end.day >= 28


def test_all_time_preserves_observation_cutoff_instead_of_reading_future_posts():
    assert resolve_period_bounds(
        period="all_time",
        start_date=None,
        end_date=None,
        as_of=date(2026, 7, 30),
    ) == (None, date(2026, 7, 30), "all_time")


@pytest.mark.parametrize(
    ("period", "expected_start", "expected_end"),
    [
        ("last_6_months", date(2026, 2, 1), date(2026, 7, 30)),
        ("last_12_months", date(2025, 8, 1), date(2026, 7, 30)),
    ],
)
def test_resolve_parameterized_trailing_months_with_canonical_window(
    monkeypatch,
    period: str,
    expected_start: date,
    expected_end: date,
) -> None:
    monkeypatch.setattr(
        "vestry.ledger.cashflow_windows.ledger_business_date", lambda: date(2026, 7, 30)
    )

    start, end, label = resolve_period_bounds(
        period=period,
        start_date=None,
        end_date=None,
    )

    assert (start, end, label) == (expected_start, expected_end, period)


@pytest.mark.parametrize(
    "period",
    ["last_many_months", "last_0_months", "last_x_complete_months", "quarter"],
)
def test_resolve_period_rejects_tokens_outside_declared_grammar(
    period: str,
) -> None:
    with pytest.raises(ValueError, match="Unsupported period token"):
        resolve_period_bounds(
            period=period,
            start_date=None,
            end_date=None,
        )


@pytest.mark.parametrize(
    ("start_bound", "end_bound"),
    [
        (date(2026, 7, 1), None),
        (None, date(2026, 7, 31)),
    ],
)
def test_comparison_bounds_reject_incomplete_current_range(
    start_bound: date | None,
    end_bound: date | None,
) -> None:
    with pytest.raises(
        ValueError,
        match="start_date and end_date are both required",
    ):
        PeriodComparisonWindow.resolve(
            compare_to="prev_period",
            current_start_date=start_bound,
            current_end_date=end_bound,
        )


@pytest.mark.asyncio
async def test_income_by_period_preserves_flow_query_context(monkeypatch) -> None:
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    expected = {
        "period": "2026-04-01_to_2026-06-30",
        "start_date": "2026-04-01",
        "end_date": "2026-06-30",
        "total_income": 30_000.0,
        "sources": [{"name": "Salary", "amount": 30_000.0}],
        "currency": "HKD",
        "filters": {"group_by": "category"},
        "comparison": {"prev_total": 28_000.0},
        "transactions": [
            {
                "date": "2026-06-23",
                "description": "Salary",
                "category": "Salary",
                "amount": 15_000.0,
                "currency": "HKD",
            }
        ],
    }
    flow_query = AsyncMock(return_value=expected)
    monkeypatch.setattr(repo, "_get_flow_by_period", flow_query)

    result = await repo.get_income_by_period(
        start_date="2026-04-01",
        end_date="2026-06-30",
        compare_to="prior_period",
        include_transactions=True,
    )

    assert result == expected


@pytest.mark.parametrize("day_offset", [-14, 0, 14])
@pytest.mark.asyncio
async def test_projection_fx_rate_date_policy(day_offset: int) -> None:
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    ledger_id = uuid4()
    projection_date = date.today() + timedelta(days=day_offset)
    repo._fx_service.get_rate = AsyncMock(return_value=Decimal("7.8"))
    repo._fx_service.ensure_historical_rates = AsyncMock(
        return_value={("USD", "HKD", projection_date): Decimal("7.8")}
    )

    class _Session:
        async def scalar(self, _statement):
            return "HKD"

    converted = await repo.convert_projection_amounts_to_base(
        [(Decimal("10"), "USD", projection_date)],
        session=_Session(),
        ledger_id=ledger_id,
    )

    assert converted == [Decimal("78.0")]
    if day_offset > 0:
        repo._fx_service.get_rate.assert_awaited_once_with(
            "USD",
            "HKD",
            as_of=None,
            session=ANY,
            ledger_id=ledger_id,
        )
        repo._fx_service.ensure_historical_rates.assert_not_awaited()
    else:
        repo._fx_service.ensure_historical_rates.assert_awaited_once_with(
            (("USD", "HKD", projection_date),),
            session=ANY,
            ledger_id=ledger_id,
            known_at=None,
        )
        repo._fx_service.get_rate.assert_not_awaited()


@pytest.mark.asyncio
async def test_projection_money_is_rounded_before_aggregation():
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    day = date(2026, 9, 20)
    rate = Decimal("1.169204600000")
    repo._fx_service.ensure_historical_rates = AsyncMock(
        return_value={("CNY", "HKD", day): rate}
    )
    source = [(Decimal(v), "CNY", day) for v in ("20.78", "19.41", "68", "19.72")]
    values = await repo.convert_projection_amounts_to_base(
        source, session=object(), ledger_id=uuid4(), reporting_currency="HKD"
    )
    assert values == [
        Decimal("24.30"),
        Decimal("22.69"),
        Decimal("79.51"),
        Decimal("23.06"),
    ]
    assert sum(values) == Decimal("149.56")
    assert all(v.as_tuple().exponent == -2 for v in values)


@pytest.mark.asyncio
async def test_connect_initializes_engine():
    """Test connect() calls initialize_ledger_engine."""
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    with patch(
        "vestry.ledger.repositories.analytics.initialize_ledger_engine",
        new_callable=AsyncMock,
    ) as mock_init:
        await repo.connect()
        mock_init.assert_awaited_once()


@pytest.mark.asyncio
async def test_daily_flows_share_read_and_preserve_kwd_reporting_quantum(monkeypatch):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    anchor = date(2026, 2, 1)
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "type": "expense",
                "transaction_date": anchor,
                "amount_base": Decimal("1.2345"),
                "category_path": "Food",
                "category_id": "food",
                "category_icon_key": None,
            },
            {
                "type": "expense",
                "transaction_date": date(2026, 1, 1),
                "amount_base": Decimal("0.1115"),
                "category_path": "Food",
                "category_id": "food",
                "category_icon_key": None,
            },
            {
                "type": "income",
                "transaction_date": anchor,
                "amount_base": Decimal("6.7895"),
                "category_path": "Food",
                "category_id": "food",
            },
        ]
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield object()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="KWD"))
    monkeypatch.setattr(repo, "load_posted_flow_rows", flow_rows_mock)

    windows = await repo.get_daily_flow_windows(
        "personal",
        anchor_date=anchor,
        range_start=anchor,
    )

    flow_rows_mock.assert_awaited_once_with(
        session=None,
        ledger_id="ledger-1",
        base_currency="KWD",
        start_bound=date(2026, 1, 1),
        end_bound=anchor,
        respect_ei_exclusion=True,
        tag="personal",
    )
    income = windows["income"]
    assert income["days"][0]["by_category"][0]["amount"] == 6.790
    assert income["current_window_total_income"] == 6.790
    assert income["days"][0]["prior_by_category"] == []
    assert income["prior_window_total_income"] == 0
    result = windows["expense"]
    assert result["days"] == [
        {
            "date": "2026-02-01",
            "expense": 1.235,
            "prior_period_expense": 0.112,
            "by_category": [
                {
                    "category_path": "Food",
                    "amount": 1.235,
                    "category_id": "food",
                    "icon_key": None,
                }
            ],
            "prior_by_category": [
                {
                    "category_path": "Food",
                    "amount": 0.112,
                    "category_id": "food",
                    "icon_key": None,
                }
            ],
        }
    ]
    assert result["daily_average_expense"] == 1.235
    assert result["current_window_total_expense"] == 1.235
    assert result["prior_window_total_expense"] == 0.112
    assert isinstance(result["current_window_total_expense"], float)


@pytest.mark.asyncio
@pytest.mark.parametrize("account_id", [None, "account-filter"])
async def test_transaction_summary_uses_reporting_currency_and_posted_flows(
    monkeypatch,
    account_id,
):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "id": "income-1",
                "type": "income",
                "amount_base": 120.0,
                "transaction_date": date(2026, 2, 1),
                "category": "Salary",
                "description": "Salary",
            },
            {
                "id": "expense-1",
                "type": "expense",
                "amount_base": 45.5,
                "transaction_date": date(2026, 2, 3),
                "category": "Travel",
                "description": "Hotel",
            },
        ]
    )

    class _DummySession:
        async def scalar(self, _stmt):
            return 3

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="USD"))
    monkeypatch.setattr(repo, "load_posted_flow_rows", flow_rows_mock)

    summary = await repo.get_transaction_summary(account_id=account_id)

    assert summary["income"] == 120.0
    assert summary["expense"] == 45.5
    assert summary["balance"] == 74.5
    assert summary["entries"] == 2
    assert summary["currency"] == "USD"
    assert summary["flow_buckets"] == [
        {
            "period": date(2026, 2, 1),
            "income": 120.0,
            "expense": 0.0,
            "entries": 1,
        },
        {
            "period": date(2026, 2, 2),
            "income": 0.0,
            "expense": 0.0,
            "entries": 0,
        },
        {
            "period": date(2026, 2, 3),
            "income": 0.0,
            "expense": 45.5,
            "entries": 1,
        },
    ]
    assert flow_rows_mock.await_args.kwargs["respect_ei_exclusion"] is True
    assert flow_rows_mock.await_args.kwargs["account_id"] == account_id


@pytest.mark.asyncio
async def test_transaction_summary_preserves_clf_reporting_quantum(monkeypatch):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "id": "income-1",
                "type": "income",
                "amount_base": Decimal("1.23445"),
                "transaction_date": date(2026, 2, 1),
            },
            {
                "id": "expense-1",
                "type": "expense",
                "amount_base": Decimal("0.10000"),
                "transaction_date": date(2026, 2, 1),
            },
        ]
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield object()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="CLF"))
    monkeypatch.setattr(repo, "load_posted_flow_rows", flow_rows_mock)

    summary = await repo.get_transaction_summary()

    assert summary["income"] == 1.2345
    assert summary["expense"] == 0.1
    assert summary["balance"] == 1.1345
    assert summary["flow_buckets"] == [
        {
            "period": date(2026, 2, 1),
            "income": 1.2345,
            "expense": 0.1,
            "entries": 2,
        }
    ]
    assert isinstance(summary["balance"], float)


@pytest.mark.asyncio
async def test_transaction_summary_filters_by_category_id(monkeypatch):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "id": "expense-a",
                "type": "expense",
                "amount_base": 80.0,
                "category_id": "00000000-0000-0000-0000-000000000001",
            },
            {
                "id": "expense-b",
                "type": "expense",
                "amount_base": 20.0,
                "category_id": "00000000-0000-0000-0000-000000000002",
            },
            {
                "id": "income-a",
                "type": "income",
                "amount_base": 50.0,
                "category_id": "00000000-0000-0000-0000-000000000001",
            },
        ]
    )

    class _DummySession:
        async def scalar(self, _stmt):
            return 2

        async def execute(self, _stmt):
            class _Result:
                def all(self):
                    return []

            return _Result()

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "load_posted_flow_rows", flow_rows_mock)

    summary = await repo.get_transaction_summary(
        category_id="00000000-0000-0000-0000-000000000001"
    )

    assert summary["expense"] == 80.0
    assert summary["income"] == 50.0
    assert summary["balance"] == -30.0
    assert summary["entries"] == 2

    excluded = await repo.get_transaction_summary(
        category_id="00000000-0000-0000-0000-000000000001", category_operator="not"
    )
    assert excluded["expense"] == 20.0
    assert excluded["income"] == 0.0
    assert excluded["balance"] == -20.0


@pytest.mark.asyncio
async def test_transaction_category_breakdown_uses_reporting_currency(monkeypatch):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "category_id": "travel-leaf",
                "type": "expense",
                "amount_base": 88.2,
                "transaction_date": None,
                "category": "Travel",
                "category_name": "Travel",
                "category_path": "Travel",
                "description": "Tokyo hotel",
            },
            {
                "category_id": "travel-leaf",
                "type": "expense",
                "amount_base": 12.8,
                "transaction_date": None,
                "category": "Travel",
                "category_name": "Travel",
                "category_path": "Travel",
                "description": "Airport train",
            },
            {
                "category_id": "food-leaf",
                "type": "expense",
                "amount_base": 25.0,
                "transaction_date": None,
                "category": "Food",
                "category_name": "Food",
                "category_path": "Food",
                "description": "Lunch",
            },
        ]
    )

    class _DummySession:
        async def scalar(self, _stmt):
            return 0

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "load_posted_flow_rows", flow_rows_mock)

    breakdown = await repo.get_transaction_category_breakdown()

    assert breakdown["currency"] == "HKD"
    assert breakdown["total"] == 2
    assert breakdown["items"][0] == {
        "category": "Travel",
        "category_id": "travel-leaf",
        "category_name": "Travel",
        "category_path": "Travel",
        "category_icon_key": None,
        "amount": 101.0,
        "entries": 2,
    }
    assert flow_rows_mock.await_args.kwargs["respect_ei_exclusion"] is True


@pytest.mark.asyncio
async def test_transaction_category_breakdown_keeps_same_leaf_name_in_separate_buckets(
    monkeypatch,
):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "category_id": "body-service",
                "type": "expense",
                "amount_base": 88.2,
                "transaction_date": None,
                "category": "服务",
                "category_name": "服务",
                "category_path": "身体 / 服务",
                "description": "Massage",
            },
            {
                "category_id": "home-service",
                "type": "expense",
                "amount_base": 25.0,
                "transaction_date": None,
                "category": "服务",
                "category_name": "服务",
                "category_path": "家庭 / 服务",
                "description": "Cleaning",
            },
        ]
    )

    class _DummySession:
        async def scalar(self, _stmt):
            return 0

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "load_posted_flow_rows", flow_rows_mock)

    breakdown = await repo.get_transaction_category_breakdown()

    assert breakdown["total"] == 2
    assert breakdown["items"][0]["category_id"] == "body-service"
    assert breakdown["items"][0]["category_path"] == "身体 / 服务"
    assert breakdown["items"][1]["category_id"] == "home-service"
    assert breakdown["items"][1]["category_path"] == "家庭 / 服务"


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_cash", [False, True])
async def test_category_month_matrix_rollup_and_series(monkeypatch, missing_cash):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    income_parent = uuid4()
    income_child = uuid4()
    expense_parent = uuid4()
    expense_child = uuid4()

    categories = [
        SimpleNamespace(
            id=income_parent,
            name="Earnings",
            parent_id=None,
            type="income",
            icon_key=None,
            ledger_id="ledger-1",
        ),
        SimpleNamespace(
            id=income_child,
            name="Salary",
            parent_id=income_parent,
            type="income",
            icon_key="Wallet",
            ledger_id="ledger-1",
        ),
        SimpleNamespace(
            id=expense_parent,
            name="Food",
            parent_id=None,
            type="expense",
            icon_key=None,
            ledger_id="ledger-1",
        ),
        SimpleNamespace(
            id=expense_child,
            name="Groceries",
            parent_id=expense_parent,
            type="expense",
            icon_key="ShoppingCart",
            ledger_id="ledger-1",
        ),
    ]

    class _ScalarResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return _ScalarResult(self._rows)

    class _DummySession:
        async def execute(self, _stmt):
            return _Result(categories)

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    today = repo._today()
    this_key = f"{today.year}-{today.month:02d}"
    last = repo._shift_months(today, 1)
    last_key = f"{last.year}-{last.month:02d}"

    flow_rows = [
        {
            "transaction_date": today,
            "type": "income",
            "amount_base": 1000.0,
            "category_id": str(income_child),
        },
        {
            "transaction_date": last,
            "type": "income",
            "amount_base": 500.0,
            "category_id": str(income_child),
        },
        {
            "transaction_date": today,
            "type": "expense",
            "amount_base": 200.0,
            "category_id": str(expense_child),
        },
        {
            "transaction_date": today,
            "type": "expense",
            "amount_base": 50.0,
            "category_id": None,
        },
    ]

    category_map = {str(category.id): category for category in categories}
    for flow in flow_rows:
        category = category_map.get(flow["category_id"])
        if category is not None:
            root = category_map.get(str(category.parent_id), category)
            flow.update(
                root_category_id=str(root.id),
                root_category_name=root.name,
                category_name=category.name,
                category_path=(
                    f"{root.name} / {category.name}"
                    if root != category
                    else category.name
                ),
            )

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(
        repo,
        "load_posted_flow_rows",
        AsyncMock(return_value=flow_rows),
    )

    async def _position_series(*, position_dates, **_kwargs):
        return {
            as_of: {
                "financial_structure": {
                    "liquid_assets": (
                        None if missing_cash else 8000.0
                        if f"{as_of.year}-{as_of.month:02d}" == last_key
                        else Decimal("10000.41666")
                    )
                }
            }
            for as_of in position_dates
        }

    monkeypatch.setattr(
        repo,
        "_load_position_series",
        AsyncMock(side_effect=_position_series),
    )

    result = await repo.get_category_month_matrix(months=3)

    assert result["currency"] == "HKD"
    assert result["months"][-1] == this_key
    assert len(result["months"]) == 3

    rows_by_id = {row["category_id"]: row for row in result["rows"]}

    # Parent income row rolls up its child's monthly totals.
    parent_income = rows_by_id[str(income_parent)]
    cells = {cell["period"]: cell for cell in parent_income["monthly"]}
    assert cells[this_key]["income"] == 1000.0
    assert cells[last_key]["income"] == 500.0
    assert parent_income["type"] == "income"

    child_income = rows_by_id[str(income_child)]
    child_cells = {cell["period"]: cell for cell in child_income["monthly"]}
    assert child_cells[this_key]["income"] == 1000.0
    assert child_income["parent_id"] == str(income_parent)

    # Income/expense split into separate cell fields.
    parent_expense = rows_by_id[str(expense_parent)]
    exp_cells = {cell["period"]: cell for cell in parent_expense["monthly"]}
    assert exp_cells[this_key]["expense"] == 200.0
    assert exp_cells[this_key]["income"] == 0.0

    # Uncategorized expense gets its own row (no category id).
    uncat = [
        r for r in result["rows"] if r["category_id"] is None and r["type"] == "expense"
    ]
    assert len(uncat) == 1
    uncat_cells = {cell["period"]: cell for cell in uncat[0]["monthly"]}
    assert uncat_cells[this_key]["expense"] == 50.0

    # net_series = income - expense per month, aligned to months[].
    net_by_month = dict(zip(result["months"], result["net_series"], strict=True))
    assert net_by_month[this_key] == 750.0  # 1000 - (200 + 50)
    assert net_by_month[last_key] == 500.0

    # cash_series uses the actual position at each month endpoint.
    cash_by_month = dict(zip(result["months"], result["cash_series"], strict=True))
    assert cash_by_month[this_key] == (None if missing_cash else 10000.42)
    assert cash_by_month[last_key] == (None if missing_cash else 8000.0)

    # Trailing burn (window=3): every month is income-stable, so net burn is 0.
    assert result["burn_series"] == [0.0, 0.0, 0.0]

    # Zero-income coverage = cash / trailing avg expense. Only this month has spend
    # The exact position gives 120.00 months. Using the 10000.42 chart value
    # before division would incorrectly round coverage up to 120.01 months.
    gross_by_month = dict(
        zip(result["months"], result["zero_income_coverage_series"], strict=True)
    )
    assert gross_by_month[this_key] == (None if missing_cash else 120.0)
    assert gross_by_month[last_key] is None  # no spend in that window

    assert all(v is None for v in result["survival_runway_series"])


@pytest.mark.asyncio
async def test_category_month_matrix_expense_mom_uses_backend_lookback(monkeypatch):
    repo = LedgerAnalyticsRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    food_id = uuid4()
    stale_id = uuid4()

    categories = [
        SimpleNamespace(
            id=food_id,
            name="Food",
            parent_id=None,
            type="expense",
            icon_key=None,
            ledger_id="ledger-1",
        ),
        SimpleNamespace(
            id=stale_id,
            name="Old Spend",
            parent_id=None,
            type="expense",
            icon_key=None,
            ledger_id="ledger-1",
        ),
    ]

    class _ScalarResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return _ScalarResult(self._rows)

    class _DummySession:
        async def execute(self, _stmt):
            return _Result(categories)

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    today = repo._today()
    current_key = f"{today.year}-{today.month:02d}"
    previous_month = repo._shift_months(today, 1)

    flow_rows = [
        {
            "transaction_date": previous_month,
            "type": "expense",
            "amount_base": 80.0,
            "category_id": str(food_id),
        },
        {
            "transaction_date": today,
            "type": "expense",
            "amount_base": 120.0,
            "category_id": str(food_id),
        },
        {
            "transaction_date": previous_month,
            "type": "expense",
            "amount_base": 20.0,
            "category_id": str(stale_id),
        },
    ]

    category_map = {str(category.id): category for category in categories}
    for flow in flow_rows:
        category = category_map.get(flow["category_id"])
        if category is not None:
            root = category_map.get(str(category.parent_id), category)
            flow.update(
                root_category_id=str(root.id),
                root_category_name=root.name,
                category_name=category.name,
                category_path=(
                    f"{root.name} / {category.name}"
                    if root != category
                    else category.name
                ),
            )

    flow_rows_mock = AsyncMock(return_value=flow_rows)
    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "load_posted_flow_rows", flow_rows_mock)
    monkeypatch.setattr(
        repo,
        "_load_position_series",
        AsyncMock(
            side_effect=lambda *, position_dates, **_kwargs: {
                as_of: {"financial_structure": {"liquid_assets": 10000.0}}
                for as_of in position_dates
            }
        ),
    )

    result = await repo.get_category_month_matrix(months=1)

    assert result["months"] == [current_key]
    assert flow_rows_mock.await_args.kwargs["start_bound"] == previous_month
    assert result["expense_mom_pct_series"] == [20.0]
    assert result["survival_runway_series"] == [83.33]

    rows_by_id = {row["category_id"]: row for row in result["rows"]}
    food_cell = rows_by_id[str(food_id)]["monthly"][0]
    assert food_cell["expense"] == 120.0
    assert food_cell["expense_mom_pct"] == 50.0

    assert str(stale_id) not in rows_by_id
