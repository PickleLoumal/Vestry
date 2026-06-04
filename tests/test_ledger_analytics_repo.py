"""
Tests for LedgerAnalyticsRepository (PostgreSQL ledger).

Replaces test_firefly_sql_repo.py after Firefly/MariaDB removal.
"""

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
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
    assert result["categories"] == [
        {"name": "社交", "amount": 350.0, "percentage": 100.0}
    ]
    assert result["filters"]["category_match"] == "root"


@pytest.mark.asyncio
async def test_flow_rows_can_exclude_budget_and_ei_flagged_rows(monkeypatch):
    repo = LedgerAnalyticsRepository()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class _DummySession:
        def __init__(self):
            self._results = iter(
                [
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

    class _DummySession:
        def __init__(self):
            self._results = iter(
                [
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
