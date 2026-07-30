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

from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository


def test_repo_interface():
    """Verify LedgerAnalyticsRepository has expected methods."""
    repo = LedgerAnalyticsRepository(ledger_id=None)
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
def test_journal_flow_type_counts_only_transfer_fee_as_transfer_expense(
    entry_kind: str,
    posting_role: str,
    amount_signed: Decimal,
    expected: str | None,
) -> None:
    repo = LedgerAnalyticsRepository()

    assert (
        repo._journal_flow_type(
            entry_kind=entry_kind,
            posting_role=posting_role,
            amount_signed=amount_signed,
        )
        == expected
    )


@pytest.mark.asyncio
async def test_net_worth_includes_only_active_goal_savings_system_accounts(
    monkeypatch,
) -> None:
    repo = LedgerAnalyticsRepository()
    statements: list[str] = []

    class _Scalars:
        @staticmethod
        def all():
            return []

    class _Result:
        @staticmethod
        def scalars():
            return _Scalars()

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

    assert result["net_worth"] == 0
    assert len(statements) == 1
    sql = statements[0]
    assert "accounts.is_system IS false" in sql
    assert "accounts.system_purpose =" in sql
    assert "goal_savings_profiles.active_binding IS true" in sql


def test_resolve_last_complete_months_excludes_current_month() -> None:
    repo = LedgerAnalyticsRepository()

    start, end, label = repo._resolve_period_bounds(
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
    repo = LedgerAnalyticsRepository()
    monkeypatch.setattr(repo, "_today", lambda: date(2026, 7, 30))

    start, end, label = repo._resolve_period_bounds(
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
    repo = LedgerAnalyticsRepository()

    with pytest.raises(ValueError, match="Unsupported period token"):
        repo._resolve_period_bounds(
            period=period,
            start_date=None,
            end_date=None,
        )


@pytest.mark.asyncio
async def test_flow_comparison_returns_exact_current_and_previous_bounds(
    monkeypatch,
) -> None:
    repo = LedgerAnalyticsRepository()

    @asynccontextmanager
    async def _session_scope():
        yield SimpleNamespace()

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
        repo,
        "_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "amount_base": 26051.704,
                    "category": "Salary",
                    "category_name": "Salary",
                    "category_path": "Salary",
                    "category_id": None,
                    "root_category_id": None,
                    "root_category_name": "Salary",
                    "transaction_date": date(2026, 6, 30),
                }
            ]
        ),
    )
    monkeypatch.setattr(repo, "_sum_by_range", AsyncMock(return_value=42279.269))

    result = await repo.get_income_by_period(
        start_date="2026-05-01",
        end_date="2026-07-29",
        compare_to="prev_period",
    )

    assert result["comparison"] == {
        "compare_to": "prev_period",
        "current_start_date": "2026-05-01",
        "current_end_date": "2026-07-29",
        "previous_start_date": "2026-01-31",
        "previous_end_date": "2026-04-30",
        "prev_total": 42279.27,
        "change_pct": -38.38,
        "change_amount": -16227.57,
    }
    assert result["total_income"] == 26051.7


@pytest.mark.asyncio
async def test_income_by_period_preserves_flow_query_context(monkeypatch) -> None:
    repo = LedgerAnalyticsRepository()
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
    repo = LedgerAnalyticsRepository()
    ledger_id = uuid4()
    projection_date = date.today() + timedelta(days=day_offset)
    repo._fx_service.get_rate = AsyncMock(return_value=Decimal("7.8"))

    class _Session:
        async def scalar(self, _statement):
            return "HKD"

    converted = await repo.convert_projection_amounts_to_base(
        [(Decimal("10"), "USD", projection_date)],
        session=_Session(),
        ledger_id=ledger_id,
    )

    assert converted == [Decimal("78.0")]
    repo._fx_service.get_rate.assert_awaited_once_with(
        "USD",
        "HKD",
        as_of=None if day_offset > 0 else projection_date,
        session=ANY,
        ledger_id=ledger_id,
    )


def test_budget_category_diagnostic_marks_repeated_amount_as_fixed_candidate() -> None:
    repo = LedgerAnalyticsRepository()

    diagnostic = repo._budget_category_diagnostic_from_bucket(
        {
            "category": "Any category",
            "monthly_amounts": {
                "2026-02": 5200.0,
                "2026-03": 5200.0,
                "2026-04": 5200.0,
            },
        },
        ["2026-02", "2026-03", "2026-04"],
    )

    assert diagnostic["category_type"] == "fixed_candidate"
    assert diagnostic["classification_basis"] == "same_amount_each_complete_month"
    assert diagnostic["requires_user_confirmation"] is True
    assert diagnostic["standard_deviation"] == 0.0
    assert diagnostic["variance"] == 0.0
    assert diagnostic["p75"] == 5200.0
    assert diagnostic["p90"] == 5200.0
    assert diagnostic["p95"] == 5200.0
    assert diagnostic["reserve_hint"] == 0.0


def test_budget_category_diagnostic_does_not_infer_type_from_name() -> None:
    repo = LedgerAnalyticsRepository()

    diagnostic = repo._budget_category_diagnostic_from_bucket(
        {
            "category": "住房",
            "monthly_amounts": {
                "2026-02": 5000.0,
                "2026-03": 5200.0,
                "2026-04": 5400.0,
            },
        },
        ["2026-02", "2026-03", "2026-04"],
    )

    assert diagnostic["category_type"] == "variable_observed"
    assert diagnostic["classification_basis"] == "varies_across_complete_months"
    assert diagnostic["requires_user_confirmation"] is False
    assert diagnostic["p75"] == 5300.0
    assert diagnostic["p90"] == 5360.0
    assert diagnostic["p95"] == 5380.0
    assert diagnostic["reserve_hint"] == 60.0


@pytest.mark.asyncio
async def test_connect_initializes_engine():
    """Test connect() calls initialize_ledger_engine."""
    repo = LedgerAnalyticsRepository()
    with patch("vestry.ledger.repositories.analytics.initialize_ledger_engine", new_callable=AsyncMock) as mock_init:
        await repo.connect()
        mock_init.assert_awaited_once()


@pytest.mark.asyncio
async def test_transaction_summary_uses_reporting_currency_and_hybrid_flow_rows(monkeypatch):
    repo = LedgerAnalyticsRepository()
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "type": "income",
                "amount_base": 120.0,
                "transaction_date": None,
                "category": "Salary",
                "description": "Salary",
            },
            {
                "type": "expense",
                "amount_base": 45.5,
                "transaction_date": None,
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

    monkeypatch.setattr("vestry.ledger.repositories.analytics.session_scope", _fake_session_scope)
    monkeypatch.setattr(repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1"))
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="USD"))
    monkeypatch.setattr(repo, "_flow_rows", flow_rows_mock)

    summary = await repo.get_transaction_summary()

    assert summary["income"] == 120.0
    assert summary["expense"] == 45.5
    assert summary["balance"] == 74.5
    assert summary["entries"] == 3
    assert summary["currency"] == "USD"
    assert flow_rows_mock.await_args.kwargs["respect_ei_exclusion"] is True


@pytest.mark.asyncio
async def test_transaction_summary_filters_by_category_id(monkeypatch):
    repo = LedgerAnalyticsRepository()
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "type": "expense",
                "amount_base": 80.0,
                "category_id": "cat-a",
            },
            {
                "type": "expense",
                "amount_base": 20.0,
                "category_id": "cat-b",
            },
            {
                "type": "income",
                "amount_base": 50.0,
                "category_id": "cat-a",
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

    monkeypatch.setattr("vestry.ledger.repositories.analytics.session_scope", _fake_session_scope)
    monkeypatch.setattr(repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1"))
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "_flow_rows", flow_rows_mock)
    monkeypatch.setattr(
        repo,
        "_resolve_category_filter_ids",
        AsyncMock(return_value={"cat-a"}),
    )

    summary = await repo.get_transaction_summary(category_id="cat-a")

    assert summary["expense"] == 80.0
    assert summary["income"] == 50.0
    assert summary["balance"] == -30.0
    assert summary["entries"] == 2

    excluded = await repo.get_transaction_summary(
        category_id="cat-a", category_operator="not"
    )
    assert excluded["expense"] == 20.0
    assert excluded["income"] == 0.0
    assert excluded["balance"] == -20.0


@pytest.mark.asyncio
async def test_transaction_category_breakdown_uses_reporting_currency(monkeypatch):
    repo = LedgerAnalyticsRepository()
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

    monkeypatch.setattr("vestry.ledger.repositories.analytics.session_scope", _fake_session_scope)
    monkeypatch.setattr(repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1"))
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "_flow_rows", flow_rows_mock)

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
async def test_transaction_category_breakdown_keeps_same_leaf_name_in_separate_buckets(monkeypatch):
    repo = LedgerAnalyticsRepository()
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

    monkeypatch.setattr("vestry.ledger.repositories.analytics.session_scope", _fake_session_scope)
    monkeypatch.setattr(repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1"))
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "_flow_rows", flow_rows_mock)

    breakdown = await repo.get_transaction_category_breakdown()

    assert breakdown["total"] == 2
    assert breakdown["items"][0]["category_id"] == "body-service"
    assert breakdown["items"][0]["category_path"] == "身体 / 服务"
    assert breakdown["items"][1]["category_id"] == "home-service"
    assert breakdown["items"][1]["category_path"] == "家庭 / 服务"


@pytest.mark.asyncio
async def test_expenses_by_period_root_category_match_includes_descendants(
    monkeypatch,
):
    repo = LedgerAnalyticsRepository()
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "category_id": "social-root",
                "root_category_id": "social-root",
                "root_category_name": "社交",
                "type": "expense",
                "amount_base": 100.0,
                "transaction_date": repo._today(),
                "category": "社交",
                "category_name": "社交",
                "category_path": "社交",
                "description": "Dinner",
            },
            {
                "category_id": "social-leaf",
                "root_category_id": "social-root",
                "root_category_name": "社交",
                "type": "expense",
                "amount_base": 250.0,
                "transaction_date": repo._today(),
                "category": "社交 / 聚会",
                "category_name": "聚会",
                "category_path": "社交 / 聚会",
                "description": "Party",
            },
            {
                "category_id": "food-leaf",
                "root_category_id": "food-leaf",
                "root_category_name": "餐饮",
                "type": "expense",
                "amount_base": 80.0,
                "transaction_date": repo._today(),
                "category": "餐饮",
                "category_name": "餐饮",
                "category_path": "餐饮",
                "description": "Lunch",
            },
        ]
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield object()

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(
        repo,
        "_analytics_ledger_id",
        AsyncMock(return_value="ledger-1"),
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "_flow_rows", flow_rows_mock)

    result = await repo.get_expenses_by_period(
        period="this_month",
        categories=["社交"],
        category_match="root",
        group_by="category",
        top_n=0,
    )

    assert result["total_expense"] == 350.0
    assert result["start_date"] is not None
    assert result["end_date"] is not None
    assert result["categories"] == [
        {
            "category_id": "social-root",
            "root_category_id": "social-root",
            "name": "社交",
            "path": "社交",
            "currency": "HKD",
            "category_view": "root",
            "amount": 350.0,
            "percentage": 100.0,
        }
    ]
    assert result["filters"]["category_match"] == "root"
    assert result["filters"]["category_view"] == "root"


@pytest.mark.asyncio
async def test_flow_rows_can_exclude_budget_and_ei_flagged_rows(monkeypatch):
    repo = LedgerAnalyticsRepository()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

        def scalars(self):
            return self

    class _DummySession:
        def __init__(self):
            self._results = iter(
                [
                    _Result([]),
                    _Result(
                        [
                            SimpleNamespace(
                                id=uuid4(),
                                date=None,
                                description="Budget excluded",
                                amount=Decimal("35.5"),
                                currency="HKD",
                                type="expense",
                                tags=[],
                                category_id=None,
                                category_name="Food",
                                exclude_from_budget=True,
                                exclude_from_ei=False,
                            ),
                            SimpleNamespace(
                                id=uuid4(),
                                date=None,
                                description="EI excluded",
                                amount=Decimal("12.0"),
                                currency="HKD",
                                type="expense",
                                tags=[],
                                category_id=None,
                                category_name="Travel",
                                exclude_from_budget=False,
                                exclude_from_ei=True,
                            ),
                        ]
                    ),
                    _Result(
                        [
                            SimpleNamespace(
                                journal_id=uuid4(),
                                occurred_at=None,
                                description="Visible",
                                amount_signed=Decimal("-20.0"),
                                currency="HKD",
                                category_id=None,
                                primary_category_id=None,
                                posting_category_name=None,
                                primary_category_name="Travel",
                                projection_tags=[],
                                exclude_from_budget=False,
                                exclude_from_ei=False,
                                entry_kind="expense",
                                posting_role="settlement",
                            )
                        ]
                    ),
                ]
            )

        async def execute(self, _stmt):
            return next(self._results)

    monkeypatch.setattr(
        repo,
        "_convert_to_base",
        AsyncMock(side_effect=lambda **kwargs: Decimal(str(kwargs["amount"]))),
    )

    budget_rows = await repo._flow_rows(
        session=_DummySession(),
        ledger_id="ledger-1",
        base_currency="HKD",
        tx_type="expense",
        respect_budget_exclusion=True,
    )
    ei_rows = await repo._flow_rows(
        session=_DummySession(),
        ledger_id="ledger-1",
        base_currency="HKD",
        tx_type="expense",
        respect_ei_exclusion=True,
    )

    assert [row["description"] for row in budget_rows] == ["EI excluded", "Visible"]
    assert [row["description"] for row in ei_rows] == ["Budget excluded", "Visible"]


@pytest.mark.asyncio
async def test_flow_rows_merge_legacy_and_journal_rows_with_category_fallback(monkeypatch):
    repo = LedgerAnalyticsRepository()
    legacy_category_id = uuid4()
    journal_category_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

        def scalars(self):
            return self

    class _DummySession:
        def __init__(self):
            self._results = iter(
                [
                    _Result([]),
                    _Result(
                        [
                            SimpleNamespace(
                                id=uuid4(),
                                date=None,
                                description="Coffee",
                                amount=Decimal("35.5"),
                                currency="HKD",
                                type="expense",
                                tags=["legacy"],
                                category_id=legacy_category_id,
                                category_name="Food",
                            )
                        ]
                    ),
                    _Result(
                        [
                            SimpleNamespace(
                                journal_id=uuid4(),
                                occurred_at=None,
                                description="Tokyo hotel",
                                amount_signed=Decimal("-88.2"),
                                currency="HKD",
                                category_id=None,
                                primary_category_id=journal_category_id,
                                posting_category_name=None,
                                primary_category_name="Travel",
                                projection_tags=["travel"],
                                entry_kind="foreign_purchase",
                                posting_role="settlement",
                            )
                        ]
                    ),
                ]
            )

        async def execute(self, _stmt):
            return next(self._results)

    monkeypatch.setattr(
        repo,
        "_convert_to_base",
        AsyncMock(side_effect=lambda **kwargs: Decimal(str(kwargs["amount"]))),
    )

    rows = await repo._flow_rows(
        session=_DummySession(),
        ledger_id="ledger-1",
        base_currency="HKD",
        tx_type="expense",
    )

    assert len(rows) == 2
    assert rows[0]["category"] == "Food"
    assert rows[0]["category_id"] == str(legacy_category_id)
    assert rows[1]["category"] == "Travel"
    assert rows[1]["category_id"] == str(journal_category_id)


@pytest.mark.asyncio
async def test_flow_rows_counts_cross_currency_transfer_fee_but_not_principal(
    monkeypatch,
) -> None:
    repo = LedgerAnalyticsRepository()
    fee_category_id = uuid4()
    journal_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

        def scalars(self):
            return self

    class _DummySession:
        def __init__(self):
            common = {
                "journal_id": journal_id,
                "occurred_at": None,
                "description": "USD to HKD",
                "entry_kind": "fx_exchange",
                "primary_category_id": None,
                "primary_category_name": None,
                "projection_tags": [],
                "exclude_from_budget": False,
                "exclude_from_ei": False,
            }
            self._results = iter(
                [
                    _Result(
                        [
                            SimpleNamespace(
                                id=fee_category_id,
                                name="fx_fee",
                                parent_id=None,
                                icon_key="Receipt",
                            )
                        ]
                    ),
                    _Result([]),
                    _Result(
                        [
                            SimpleNamespace(
                                **common,
                                amount_signed=Decimal("-100"),
                                currency="USD",
                                category_id=None,
                                posting_category_name=None,
                                posting_role="source",
                            ),
                            SimpleNamespace(
                                **common,
                                amount_signed=Decimal("780"),
                                currency="HKD",
                                category_id=None,
                                posting_category_name=None,
                                posting_role="destination",
                            ),
                            SimpleNamespace(
                                **common,
                                amount_signed=Decimal("-3"),
                                currency="USD",
                                category_id=fee_category_id,
                                posting_category_name="fx_fee",
                                posting_role="transfer_fee",
                            ),
                        ]
                    ),
                ]
            )

        async def execute(self, _stmt):
            return next(self._results)

    converter = AsyncMock(
        side_effect=lambda **kwargs: (
            Decimal(str(kwargs["amount"])) * Decimal("7.8")
            if kwargs["currency"] == "USD"
            else Decimal(str(kwargs["amount"]))
        )
    )
    monkeypatch.setattr(repo, "_convert_to_base", converter)

    rows = await repo._flow_rows(
        session=_DummySession(),
        ledger_id="ledger-1",
        base_currency="HKD",
        tx_type=None,
        respect_ei_exclusion=True,
    )
    budget_rows = await repo._flow_rows(
        session=_DummySession(),
        ledger_id="ledger-1",
        base_currency="HKD",
        tx_type="expense",
        respect_budget_exclusion=True,
    )

    assert rows == [
        {
            "id": str(journal_id),
            "transaction_date": None,
            "description": "USD to HKD",
            "category_id": str(fee_category_id),
            "root_category_id": str(fee_category_id),
            "root_category_name": "fx_fee",
            "category_name": "fx_fee",
            "category_path": "fx_fee",
            "category": "fx_fee",
            "category_icon_key": "Receipt",
            "type": "expense",
            "amount_base": Decimal("23.4"),
            "exclude_from_budget": False,
            "exclude_from_ei": False,
        }
    ]
    assert budget_rows == rows
    assert converter.await_count == 2
    assert converter.await_args.kwargs["amount"] == Decimal("3")
    assert converter.await_args.kwargs["currency"] == "USD"


@pytest.mark.asyncio
async def test_transfer_fee_respects_budget_exclusion_without_leaking_principal(
    monkeypatch,
) -> None:
    repo = LedgerAnalyticsRepository()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

        def scalars(self):
            return self

    class _DummySession:
        def __init__(self):
            common = {
                "journal_id": uuid4(),
                "occurred_at": None,
                "description": "Internal transfer",
                "entry_kind": "transfer",
                "currency": "HKD",
                "category_id": None,
                "primary_category_id": None,
                "posting_category_name": None,
                "primary_category_name": None,
                "projection_tags": [],
                "exclude_from_budget": True,
                "exclude_from_ei": False,
            }
            self._results = iter(
                [
                    _Result([]),
                    _Result([]),
                    _Result(
                        [
                            SimpleNamespace(
                                **common,
                                amount_signed=Decimal("-100"),
                                posting_role="source",
                            ),
                            SimpleNamespace(
                                **common,
                                amount_signed=Decimal("100"),
                                posting_role="destination",
                            ),
                            SimpleNamespace(
                                **common,
                                amount_signed=Decimal("-2"),
                                posting_role="transfer_fee",
                            ),
                        ]
                    ),
                ]
            )

        async def execute(self, _stmt):
            return next(self._results)

    converter = AsyncMock(return_value=Decimal("2"))
    monkeypatch.setattr(repo, "_convert_to_base", converter)

    rows = await repo._flow_rows(
        session=_DummySession(),
        ledger_id="ledger-1",
        base_currency="HKD",
        tx_type="expense",
        respect_budget_exclusion=True,
    )

    assert rows == []
    converter.assert_not_awaited()


@pytest.mark.asyncio
async def test_category_month_matrix_rollup_and_series(monkeypatch):
    repo = LedgerAnalyticsRepository()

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

    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "_flow_rows", AsyncMock(return_value=flow_rows))
    monkeypatch.setattr(
        repo,
        "get_net_worth",
        AsyncMock(return_value={"financial_structure": {"liquid_assets": 10000.0}}),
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
        r
        for r in result["rows"]
        if r["category_id"] is None and r["type"] == "expense"
    ]
    assert len(uncat) == 1
    uncat_cells = {cell["period"]: cell for cell in uncat[0]["monthly"]}
    assert uncat_cells[this_key]["expense"] == 50.0

    # net_series = income - expense per month, aligned to months[].
    net_by_month = dict(zip(result["months"], result["net_series"], strict=True))
    assert net_by_month[this_key] == 750.0  # 1000 - (200 + 50)
    assert net_by_month[last_key] == 500.0

    # cash_series walks current liquid assets backward by net flow.
    cash_by_month = dict(zip(result["months"], result["cash_series"], strict=True))
    assert cash_by_month[this_key] == 10000.0
    assert cash_by_month[last_key] == 9250.0  # 10000 - 750

    # Trailing burn (window=3): every month is income-stable, so net burn is 0.
    assert result["burn_series"] == [0.0, 0.0, 0.0]

    # Gross runway = cash / trailing avg expense. Only this month has spend
    # (250 over a 3-month window => 83.33/mo): 10000 / 83.33 == 120.0 months.
    gross_by_month = dict(
        zip(result["months"], result["gross_runway_series"], strict=True)
    )
    assert gross_by_month[this_key] == 120.0
    assert gross_by_month[last_key] is None  # no spend in that window

    # Net runway is None everywhere: no month has positive net burn.
    assert all(v is None for v in result["net_runway_series"])


@pytest.mark.asyncio
async def test_category_month_matrix_expense_mom_uses_backend_lookback(monkeypatch):
    repo = LedgerAnalyticsRepository()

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

    flow_rows_mock = AsyncMock(return_value=flow_rows)
    monkeypatch.setattr(
        "vestry.ledger.repositories.analytics.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        repo, "_analytics_ledger_id", AsyncMock(return_value="ledger-1")
    )
    monkeypatch.setattr(repo, "_reporting_currency", AsyncMock(return_value="HKD"))
    monkeypatch.setattr(repo, "_flow_rows", flow_rows_mock)
    monkeypatch.setattr(
        repo,
        "get_net_worth",
        AsyncMock(return_value={"financial_structure": {"liquid_assets": 10000.0}}),
    )

    result = await repo.get_category_month_matrix(months=1)

    assert result["months"] == [current_key]
    assert flow_rows_mock.await_args.kwargs["start_bound"] == previous_month
    assert result["expense_mom_pct_series"] == [20.0]
    assert result["stable_runway_series"] == [83.33]

    rows_by_id = {row["category_id"]: row for row in result["rows"]}
    food_cell = rows_by_id[str(food_id)]["monthly"][0]
    assert food_cell["expense"] == 120.0
    assert food_cell["expense_mom_pct"] == 50.0

    assert str(stale_id) not in rows_by_id
