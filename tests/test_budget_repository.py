from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.budget_plan import (
    AssumedBudgetPlanDefinitionError,
    BudgetPlanService,
    budget_plan_definition_from_read,
)
from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.models import BudgetModel, CategoryModel, LedgerModel
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.presentation.routers.budgets import (
    budget_comparison,
    get_budget_history,
    get_budget_plan,
    upsert_budget,
)
from vestry.presentation.schemas.budgets import BudgetPlanResponse, BudgetUpsertRequest


@pytest.fixture(autouse=True)
def empty_commitment_inventory(monkeypatch):
    # These repository fixtures model budgets/flows, with no recurring objects.
    # The real obligation reader is covered in test_budget_commitments.py.
    from vestry.ledger.budget_commitments import BudgetCommitments

    monkeypatch.setattr(
        LedgerBudgetRepository,
        "_category_commitments",
        AsyncMock(return_value=BudgetCommitments()),
    )


def test_period_bounds_quarter_normalizes_case() -> None:
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    start, end = repo._period_bounds(period_type="quarter", period_value="2026-Q1")
    assert start == date(2026, 1, 1)
    assert end == date(2026, 3, 31)
    start4, end4 = repo._period_bounds(period_type="quarter", period_value="2026-q4")
    assert start4 == date(2026, 10, 1)
    assert end4 == date(2026, 12, 31)


def test_budget_period_pacing_reallocates_underspend_to_remaining_days() -> None:
    pacing = LedgerBudgetRepository._budget_period_pacing(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        total_amount=Decimal("3000"),
        remaining=Decimal("2900"),
        currency="HKD",
        as_of=date(2026, 1, 2),
    )

    assert pacing["period_day_count"] == 10
    assert pacing["elapsed_day_count"] == 1
    assert pacing["remaining_day_count"] == 9
    assert pacing["period_daily_budget_amount"] == 300.0
    assert pacing["daily_budget_amount"] == 322.22


def test_budget_amount_pacing_uses_canonical_currency_rounding() -> None:
    pacing = LedgerBudgetRepository._budget_amount_pacing(
        total_amount=Decimal("1000"),
        remaining=Decimal("-999.97"),
        currency="HKD",
        period_day_count=10,
        remaining_day_count=2,
    )

    assert pacing["daily_budget_amount"] == -499.99


def test_budget_amount_pacing_uses_four_decimal_currency_quantum() -> None:
    pacing = LedgerBudgetRepository._budget_amount_pacing(
        total_amount=Decimal("1.23456"),
        remaining=Decimal("1.23456"),
        currency="CLF",
        period_day_count=2,
        remaining_day_count=2,
    )

    assert pacing["period_daily_budget_amount"] == 0.6173
    assert pacing["daily_budget_amount"] == 0.6173


def test_budget_plan_response_exposes_dynamic_daily_pacing_fields() -> None:
    query_scope = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "month": "2026-01",
        "as_of": "2026-01-02",
        "timezone": "Asia/Hong_Kong",
        "reporting_currency": "HKD",
        "category_grain": "root_expense",
        "respect_budget_exclusion": True,
    }
    response = BudgetPlanResponse.model_validate(
        {
            "availability": "available",
            "unavailable_reason": None,
            "issues": [],
            "query_scope": query_scope,
            "scope_fingerprint": scope_fingerprint(query_scope),
            "source_revision": "revision-test",
            "ledger_id": "ledger-test",
            "timezone": "Asia/Hong_Kong",
            "month": "2026-01",
            "source_type": "override",
            "effective_month": "2026-01",
            "total_amount": 3000.0,
            "currency": "HKD",
            "allocated_amount": 3000.0,
            "tag_allocated_amount": 0.0,
            "unallocated_amount": 0.0,
            "spent": 100.0,
            "remaining": 2900.0,
            "utilization_pct": 3.33,
            "period_start": "2026-01-01",
            "period_end": "2026-01-10",
            "as_of_date": "2026-01-02",
            "period_day_count": 10,
            "elapsed_day_count": 1,
            "remaining_day_count": 9,
            "period_daily_budget_amount": 300.0,
            "daily_budget_amount": 322.22,
            "pace": {
                "status": "reserve",
                "expected_amount": 300.0,
                "expected_pct": 10.0,
                "actual_pct": 3.33,
                "delta_pct": -6.67,
                "reserve_amount": 200.0,
                "deficit_amount": 0.0,
                "expected_basis": "planned",
                "historical_blend_weight": 0.0,
                "projected_month_end_amount": 300.0,
                "projected_remaining_spend": 200.0,
                "headroom_ratio": 14.5,
                "eta_date": None,
                "eta_status": "lasts_until_month_end",
                "eta_basis": "current_rate",
                "projection_method": "current_rate",
                "historical_risk_pct": None,
                "historical_risk_band": None,
                "historical_sample_count": 0,
                "historical_expected_sample_count": 0,
                "historical_expected_required_sample_count": 3,
                "historical_required_sample_count": 5,
                "historical_effective_sample_count": 0.0,
                "historical_window_months": 6,
                "historical_projected_p25_amount": None,
                "historical_projected_p50_amount": None,
                "historical_projected_p75_amount": None,
                "historical_eta_date": None,
                "historical_unavailable_reason": "insufficient_history",
            },
            "categories": [
                {
                    "category_id": "cat-food",
                    "category_name": "Food",
                    "allocated_amount": 3000.0,
                    "spent": 100.0,
                    "remaining": 2900.0,
                    "utilization_pct": 3.33,
                    "overspend_amount": 0.0,
                    "overspend_pct": 0.0,
                    "allocation_pct": 100.0,
                    "period_daily_budget_amount": 300.0,
                    "daily_budget_amount": 322.22,
                }
            ],
            "tags": [],
        }
    )

    assert response.remaining_day_count == 9
    assert response.daily_budget_amount == 322.22
    assert response.pace.status == "reserve"
    assert response.pace.historical_unavailable_reason == "insufficient_history"
    assert response.categories[0].daily_budget_amount == 322.22


@pytest.mark.asyncio
async def test_unavailable_budget_plan_contains_no_financial_zero_facts() -> None:
    class _NoQuerySession:
        async def execute(self, _statement):
            raise AssertionError(
                "unavailable plan must not query spending or categories"
            )

    payload = await LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._build_plan_payload(
        session=_NoQuerySession(),
        ledger_id="ledger-test",
        month="2026-07",
        currency="HKD",
        root_categories=[],
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        as_of_date=date(2026, 7, 22),
    )

    assert payload["availability"] == "unavailable"
    assert payload["unavailable_reason"] == "no_effective_plan"
    assert payload["query_scope"]["as_of"] == "2026-07-22"
    assert "assumed_total_amount" not in payload["query_scope"]
    assert "total_authority" not in payload["query_scope"]
    assert "total_amount" not in payload
    assert "spent" not in payload
    assert "pace" not in payload
    serialized_scope = BudgetPlanService.validate(payload).query_scope.model_dump(
        mode="json"
    )
    assert "assumed_total_amount" not in serialized_scope
    assert "total_authority" not in serialized_scope


@pytest.mark.asyncio
async def test_assume_total_backfills_budget_and_returns_real_spending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    category_id = uuid4()

    class _Category:
        def __init__(self, category_id: str, name: str) -> None:
            self.id = category_id
            self.name = name
            self.parent_id = None
            self.type = "expense"
            self.is_budgetable = True

    class _Session:
        async def execute(self, _statement):
            class _Result:
                def scalars(self):
                    return self

                def all(self):
                    return [_Category(category_id, "Food")]

            return _Result()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    async def _pace_history(**_kwargs):
        return []

    monkeypatch.setattr(
        repo,
        "_plan_expense_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "amount_base": Decimal("3500"),
                    "category_id": str(category_id),
                    "root_category_id": str(category_id),
                    "tags": [],
                }
            ]
        ),
    )
    monkeypatch.setattr(repo, "_budget_pace_history", _pace_history)
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )

    payload = await repo._build_plan_payload(
        session=_Session(),
        ledger_id="ledger-test",
        month="2026-05",
        currency="HKD",
        root_categories=[_Category(category_id, "Food")],
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        as_of_date=date(2026, 5, 31),
        assume_total=Decimal("20000"),
    )

    assert payload["availability"] == "available"
    assert payload["source_type"] == "assumed"
    assert payload["total_amount"] == 20_000
    assert payload["spent"] == 3500
    assert payload["utilization_pct"] == 17.5
    assert payload["categories"][0]["category_name"] == "Food"
    assert payload["categories"][0]["spent"] == 3500
    assert payload["categories"][0]["allocated_amount"] == 0
    assert payload["query_scope"]["assumed_total_amount"] == "20000"
    assert payload["query_scope"]["total_authority"] == "caller_assumption"
    assert payload["scope_fingerprint"] == scope_fingerprint(payload["query_scope"])
    assert payload["source_revision"].startswith("assumed:")

    other_payload = await repo._build_plan_payload(
        session=_Session(),
        ledger_id="ledger-test",
        month="2026-05",
        currency="HKD",
        root_categories=[_Category(category_id, "Food")],
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        as_of_date=date(2026, 5, 31),
        assume_total=Decimal("20000.001"),
    )
    assert other_payload["scope_fingerprint"] != payload["scope_fingerprint"]
    assert other_payload["source_revision"] != payload["source_revision"]

    validated = BudgetPlanService.validate(payload)
    with pytest.raises(AssumedBudgetPlanDefinitionError, match="execution-only"):
        budget_plan_definition_from_read(validated)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "assume_total",
    [Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("Infinity")],
)
async def test_budget_plan_service_rejects_non_positive_or_non_finite_assumption(
    assume_total: Decimal,
) -> None:
    repo = SimpleNamespace(get_plan=AsyncMock())

    with pytest.raises(ValueError, match="finite and positive"):
        await BudgetPlanService(repo).get_plan(
            month="2026-05",
            as_of_date=date(2026, 5, 31),
            assume_total=assume_total,
        )

    repo.get_plan.assert_not_awaited()


@pytest.mark.asyncio
async def test_budget_history_reads_lightweight_points_in_one_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger_id = uuid4()
    january_total = BudgetModel(
        id=uuid4(),
        ledger_id=ledger_id,
        period_type="month",
        period_value="2026-01",
        scope_type="total",
        amount=Decimal("1000"),
        currency="HKD",
        budget_amount_original=Decimal("1000"),
        budget_currency_original="HKD",
        comparison_amount_base=Decimal("1000"),
        comparison_currency="HKD",
        comparison_policy="fixed_at_create",
        created_at=datetime.now(UTC),
    )

    class _HistorySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id,
                    name="Primary",
                    reporting_currency="HKD",
                )
            return None

    session_count = 0

    @asynccontextmanager
    async def _fake_session_scope():
        nonlocal session_count
        session_count += 1
        yield _HistorySession()

    async def _resolve_rows(*, months, **_kwargs):
        return {
            month: ([january_total], "override", month)
            if month == "2026-01"
            else ([], "empty", None)
            for month in months
        }

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_resolve_plan_rows_for_months", _resolve_rows)
    monkeypatch.setattr(
        repo,
        "_build_plan_payload",
        AsyncMock(side_effect=AssertionError("history must not build full plans")),
    )
    monkeypatch.setattr(
        repo,
        "_budget_pace_history",
        AsyncMock(side_effect=AssertionError("history must not build pace history")),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "transaction_date": date(2026, 1, 10),
                    "amount_base": Decimal("400"),
                },
                {
                    "transaction_date": date(2026, 2, 10),
                    "amount_base": Decimal("500"),
                },
            ]
        ),
    )

    result = await BudgetPlanService(repo).get_history(
        start_month=date(2026, 1, 1),
        end_month=date(2026, 2, 1),
        as_of_date=date(2026, 2, 15),
        assume_total=Decimal("2000"),
    )

    assert session_count == 1
    assert result.query_scope.fallback_total_amount == "2000"
    assert result.scope_fingerprint == scope_fingerprint(
        result.query_scope.model_dump(mode="json")
    )
    assert [point.month for point in result.points] == ["2026-01", "2026-02"]
    assert result.points[0].source_type == "override"
    assert result.points[0].period_state == "complete"
    assert result.points[0].utilization_pct == 40
    assert result.points[1].source_type == "assumed"
    assert result.points[1].period_state == "current"
    assert result.points[1].utilization_pct == 25


def test_budget_history_rejects_unaligned_or_oversized_ranges() -> None:
    with pytest.raises(ValueError, match="month-aligned"):
        LedgerBudgetRepository._validate_history_range(
            start_month=date(2026, 1, 2),
            end_month=date(2026, 2, 1),
            as_of_date=date(2026, 2, 15),
        )

    with pytest.raises(ValueError, match="cannot exceed 120 months"):
        LedgerBudgetRepository._validate_history_range(
            start_month=date(2016, 1, 1),
            end_month=date(2026, 1, 1),
            as_of_date=date(2026, 1, 31),
        )


@pytest.mark.asyncio
async def test_save_plan_rejects_zero_before_opening_a_database_session() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        await LedgerBudgetRepository(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        ).save_plan(
            scope="this_month",
            month="2026-04",
            total_amount=Decimal("0"),
            currency="HKD",
        )


def test_budget_plan_pace_reports_reserve_deficit_and_on_pace() -> None:
    reserve = LedgerBudgetRepository._budget_plan_pace(
        month="2026-01",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        period_day_count=10,
        elapsed_day_count=5,
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("300"),
    )
    assert reserve["status"] == "reserve"
    assert reserve["expected_pct"] == 50.0
    assert reserve["actual_pct"] == 30.0
    assert reserve["delta_pct"] == -20.0
    assert reserve["reserve_amount"] == 200.0
    assert reserve["deficit_amount"] == 0.0

    deficit = LedgerBudgetRepository._budget_plan_pace(
        month="2026-01",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        period_day_count=10,
        elapsed_day_count=5,
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("700"),
    )
    assert deficit["status"] == "deficit"
    assert deficit["reserve_amount"] == 0.0
    assert deficit["deficit_amount"] == 200.0

    on_pace = LedgerBudgetRepository._budget_plan_pace(
        month="2026-01",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 10),
        as_of_date=date(2026, 1, 6),
        period_day_count=10,
        elapsed_day_count=5,
        currency="HKD",
        total_amount=Decimal("1000"),
        spent=Decimal("515"),
    )
    assert on_pace["status"] == "on_pace"
    assert on_pace["delta_pct"] == 1.5


def test_budget_plan_pace_front_loads_fixed_allocation() -> None:
    pace = LedgerBudgetRepository._budget_plan_pace(
        month="2026-06",
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        as_of_date=date(2026, 6, 2),
        period_day_count=30,
        elapsed_day_count=1,
        currency="HKD",
        total_amount=Decimal("16500"),
        spent=Decimal("2929.20"),
        fixed_pace_amount=Decimal("6320"),
        fixed_spend_amount=Decimal("2929.20"),
    )

    assert pace["status"] == "reserve"
    assert pace["expected_pct"] == 40.36
    assert pace["actual_pct"] == 17.75
    assert pace["reserve_amount"] == 3730.13
    assert pace["eta_date"] is None
    assert pace["eta_status"] == "lasts_until_month_end"
    assert pace["projected_month_end_amount"] == 6320.0


def test_budget_plan_pace_eta_does_not_repeat_front_loaded_fixed_allowance() -> None:
    pace = LedgerBudgetRepository._budget_plan_pace(
        month="2026-06",
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        as_of_date=date(2026, 6, 2),
        period_day_count=30,
        elapsed_day_count=1,
        currency="HKD",
        total_amount=Decimal("16500"),
        spent=Decimal("8757.03"),
        fixed_pace_amount=Decimal("6320"),
        fixed_spend_amount=Decimal("7809.40"),
    )

    assert pace["status"] == "deficit"
    assert pace["expected_pct"] == 49.09
    assert pace["actual_pct"] == 53.07
    assert pace["delta_pct"] == 3.99
    assert pace["deficit_amount"] == 657.94
    assert pace["eta_date"] == "2026-06-19"
    assert pace["eta_status"] == "runs_out_before_month_end"


def test_budget_plan_pace_handles_eta_and_zero_budget() -> None:
    day_zero = LedgerBudgetRepository._budget_plan_pace(
        month="2026-01",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        as_of_date=date(2026, 1, 1),
        period_day_count=31,
        elapsed_day_count=0,
        currency="HKD",
        total_amount=Decimal("3100"),
        spent=Decimal("250"),
    )
    assert day_zero["eta_date"] is None
    assert day_zero["eta_status"] == "available_after_first_elapsed_day"

    runs_out = LedgerBudgetRepository._budget_plan_pace(
        month="2026-01",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        as_of_date=date(2026, 1, 11),
        period_day_count=31,
        elapsed_day_count=10,
        currency="HKD",
        total_amount=Decimal("3100"),
        spent=Decimal("2000"),
    )
    assert runs_out["eta_date"] == "2026-01-18"
    assert runs_out["eta_status"] == "runs_out_before_month_end"

    zero_budget = LedgerBudgetRepository._budget_plan_pace(
        month="2026-01",
        period_start=date(2026, 1, 1),
        period_end=date(2026, 1, 31),
        as_of_date=date(2026, 1, 11),
        period_day_count=31,
        elapsed_day_count=10,
        currency="HKD",
        total_amount=Decimal("0"),
        spent=Decimal("200"),
    )
    assert zero_budget["status"] == "no_budget"
    assert zero_budget["eta_status"] == "no_budget"


@pytest.mark.asyncio
async def test_budget_pace_history_builds_daily_fixed_and_variable_series(
    monkeypatch,
) -> None:
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "transaction_date": date(2025, 11, 4),
                "amount_base": 100.0,
                "tags": ["Fixed Expenses"],
            },
            {
                "transaction_date": date(2025, 12, 8),
                "amount_base": 150.0,
                "tags": ["Daily Expenses"],
            },
        ]
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        flow_rows_mock,
    )

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    history = await repo._budget_pace_history(
        session=object(),
        ledger_id=uuid4(),
        base_currency="HKD",
        month="2026-01",
        as_of_date=date(2026, 1, 11),
    )

    assert len(history) == 2
    assert history[0].month_start == date(2025, 11, 1)
    assert history[0].daily_fixed_spend[3] == Decimal("100")
    assert history[0].daily_variable_spend[3] == Decimal("0")
    assert history[1].daily_variable_spend[7] == Decimal("150")
    call_kwargs = flow_rows_mock.await_args.kwargs
    assert call_kwargs["start_bound"] == date(2025, 7, 1)
    assert call_kwargs["end_bound"] == date(2025, 12, 31)
    assert call_kwargs["tx_type"] == "expense"
    assert call_kwargs["respect_budget_exclusion"] is True


@pytest.mark.asyncio
async def test_plan_spending_caps_current_month_at_as_of_date(
    monkeypatch,
) -> None:
    flow_rows_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        flow_rows_mock,
    )

    session = AsyncMock()
    session.get.return_value = SimpleNamespace(reporting_currency="HKD")
    session.execute.return_value = SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: [])
    )
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(repo, "_budget_pace_history", AsyncMock(return_value=[]))
    await repo._build_plan_payload(
        session=session,
        ledger_id=uuid4(),
        month="2026-01",
        currency="HKD",
        root_categories=[],
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        assume_total=Decimal("100"),
        as_of_date=date(2026, 1, 11),
    )

    assert flow_rows_mock.await_args_list[0].kwargs["start_bound"] == date(2026, 1, 1)
    assert flow_rows_mock.await_args_list[0].kwargs["end_bound"] == date(2026, 1, 11)


class _DummySession:
    def __init__(self, ledger: LedgerModel) -> None:
        self.ledger = ledger

    async def get(self, model, _key, **_kwargs):
        if model is LedgerModel:
            return self.ledger
        return None


@pytest.mark.asyncio
async def test_budget_upsert_rejects_non_reporting_comparison_currency(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    session = _DummySession(
        LedgerModel(
            id=ledger_id,
            name="Primary",
            reporting_currency="USD",
        )
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(
        ValueError, match="comparison_currency must equal the ledger reporting currency"
    ):
        await repo.upsert(
            period_type="month",
            period_value="2026-03",
            amount=Decimal("100"),
            currency="JPY",
            comparison_currency="HKD",
        )


@pytest.mark.asyncio
async def test_budget_upsert_rejects_non_month_period_type(monkeypatch) -> None:
    ledger_id = uuid4()
    session = _DummySession(
        LedgerModel(
            id=ledger_id,
            name="Primary",
            reporting_currency="HKD",
        )
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match="month is the only writable period"):
        await repo.upsert(
            period_type="year",
            period_value="2026",
            amount=Decimal("100"),
            currency="HKD",
        )


@pytest.mark.asyncio
async def test_budget_upsert_rejects_invalid_month_value() -> None:
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    with pytest.raises(ValueError, match="month period_value"):
        await repo.upsert(
            period_type="month",
            period_value="2026-13",
            amount=Decimal("100"),
            currency="HKD",
        )


def test_budget_repository_does_not_classify_fixed_categories_by_name() -> None:
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    assert not hasattr(repo, "_fixed_category_suggestions")


@pytest.mark.asyncio
async def test_save_plan_from_month_removes_same_month_override_before_template_read(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    food_id = uuid4()
    food = CategoryModel(
        id=food_id,
        ledger_id=ledger_id,
        name="Food",
        type="expense",
        is_budgetable=True,
    )

    class _Session:
        def __init__(self) -> None:
            self.statements: list[Any] = []
            self.added: list[BudgetModel] = []

        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, stmt):
            self.statements.append(stmt)

        def add(self, row):
            self.added.append(row)

        async def flush(self):
            return None

    session = _Session()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_budgetable_root_categories",
        AsyncMock(return_value=[food]),
    )
    monkeypatch.setattr(
        repo,
        "_resolve_plan_rows",
        AsyncMock(return_value=([], "template", "2026-05")),
    )
    monkeypatch.setattr(
        repo,
        "_build_plan_payload",
        AsyncMock(return_value={"month": "2026-05"}),
    )

    await repo.save_plan(
        scope="from_month",
        month="2026-05",
        total_amount=Decimal("1000"),
        currency="HKD",
        allocations=[{"category_id": str(food_id), "amount": Decimal("400")}],
        tag_allocations=[],
    )

    delete_statements = [
        stmt for stmt in session.statements if str(stmt).startswith("DELETE FROM")
    ]
    deleted_period_types = sorted(
        str(stmt.compile().params["period_type_1"]) for stmt in delete_statements
    )
    assert deleted_period_types == ["month", "template"]


@pytest.mark.asyncio
async def test_budget_vs_spending_respects_budget_exclusion_flag(monkeypatch) -> None:
    ledger_id = uuid4()
    budget_id = uuid4()
    flow_rows_mock = AsyncMock(
        return_value=[
            {
                "category_id": None,
                "amount_base": 10.0,
                "description": "Visible",
                "type": "expense",
                "transaction_date": None,
                "category": "Uncategorized",
            }
        ]
    )

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=budget_id,
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                    )
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        flow_rows_mock,
    )

    result = await repo.get_budget_vs_spending(
        period_type="month", period_value="2026-03"
    )

    assert result["total_spent"] == 10.0
    assert flow_rows_mock.await_args.kwargs["respect_budget_exclusion"] is True


@pytest.mark.asyncio
async def test_budget_router_passes_scope_fields_to_repo() -> None:
    repo = SimpleNamespace(
        upsert=AsyncMock(
            return_value={
                "id": "budget-1",
                "period_type": "month",
                "period_value": "2026-03",
                "category_id": None,
                "scope_type": "tag",
                "scope_value": "固定",
                "scope_ref_id": None,
                "amount": 300.0,
                "currency": "HKD",
                "budget_amount_original": 300.0,
                "budget_currency_original": "HKD",
                "comparison_amount_base": 300.0,
                "comparison_currency": "HKD",
                "comparison_policy": "fixed_at_create",
            }
        )
    )
    response = await upsert_budget(
        BudgetUpsertRequest(
            period_type="month",
            period_value="2026-03",
            amount=300,
            currency="HKD",
            scope_type="tag",
            scope_value="固定",
        ),
        repo=repo,
    )

    assert response.scope_type == "tag"
    assert response.scope_value == "固定"
    assert repo.upsert.await_args.kwargs["scope_type"] == "tag"
    assert repo.upsert.await_args.kwargs["scope_value"] == "固定"
    assert repo.upsert.await_args.kwargs["scope_ref_id"] is None


@pytest.mark.asyncio
async def test_budget_plan_router_forwards_user_as_of_date() -> None:
    requested_date = date(2026, 7, 4)
    query_scope = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "month": "2026-07",
        "as_of": "2026-07-04",
        "timezone": "Asia/Hong_Kong",
        "reporting_currency": "HKD",
        "category_grain": "root_expense",
        "respect_budget_exclusion": True,
    }
    repo = SimpleNamespace(
        get_plan=AsyncMock(
            return_value={
                "availability": "unavailable",
                "unavailable_reason": "no_effective_plan",
                "issues": [],
                "query_scope": query_scope,
                "scope_fingerprint": scope_fingerprint(query_scope),
                "source_revision": None,
                "ledger_id": "ledger-test",
                "timezone": "Asia/Hong_Kong",
                "month": "2026-07",
                "source_type": "empty",
                "effective_month": None,
            }
        )
    )

    response = await get_budget_plan(
        repo=repo,
        month="2026-07",
        as_of_date=requested_date,
    )

    assert response.query_scope.as_of == "2026-07-04"
    assert response.availability == "unavailable"
    assert not hasattr(response, "total_amount")
    repo.get_plan.assert_awaited_once_with(
        month="2026-07",
        as_of_date=requested_date,
        assume_total=None,
    )


@pytest.mark.asyncio
async def test_budget_plan_router_forwards_decimal_assumption() -> None:
    requested_date = date(2026, 7, 4)
    query_scope = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "month": "2026-07",
        "as_of": "2026-07-04",
        "timezone": "Asia/Hong_Kong",
        "reporting_currency": "HKD",
        "category_grain": "root_expense",
        "respect_budget_exclusion": True,
    }
    repo = SimpleNamespace(
        get_plan=AsyncMock(
            return_value={
                "availability": "unavailable",
                "unavailable_reason": "no_effective_plan",
                "issues": [],
                "query_scope": query_scope,
                "scope_fingerprint": scope_fingerprint(query_scope),
                "source_revision": None,
                "ledger_id": "ledger-test",
                "timezone": "Asia/Hong_Kong",
                "month": "2026-07",
                "source_type": "empty",
                "effective_month": None,
            }
        )
    )

    await get_budget_plan(
        repo=repo,
        month="2026-07",
        as_of_date=requested_date,
        assume_total=Decimal("20000.25"),
    )

    repo.get_plan.assert_awaited_once_with(
        month="2026-07",
        as_of_date=requested_date,
        assume_total=Decimal("20000.25"),
    )


@pytest.mark.asyncio
async def test_budget_history_router_forwards_typed_range_and_assumption() -> None:
    query_scope = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "start_month": "2026-01",
        "end_month": "2026-02",
        "as_of": "2026-02-15",
        "timezone": "Asia/Hong_Kong",
        "reporting_currency": "HKD",
        "category_grain": "all_expense",
        "respect_budget_exclusion": True,
        "fallback_total_amount": "20000",
        "fallback_total_authority": "caller_assumption",
        "range_semantics": "complete_months_and_current_mtd",
    }
    repo = SimpleNamespace(
        get_history=AsyncMock(
            return_value={
                "query_scope": query_scope,
                "scope_fingerprint": scope_fingerprint(query_scope),
                "ledger_id": "ledger-test",
                "timezone": "Asia/Hong_Kong",
                "start_month": "2026-01",
                "end_month": "2026-02",
                "as_of_date": "2026-02-15",
                "points": [],
            }
        )
    )

    response = await get_budget_history(
        repo=repo,
        start_month=date(2026, 1, 1),
        end_month=date(2026, 2, 1),
        as_of_date=date(2026, 2, 15),
        assume_total=Decimal("20000"),
    )

    assert response.points == []
    repo.get_history.assert_awaited_once_with(
        start_month=date(2026, 1, 1),
        end_month=date(2026, 2, 1),
        as_of_date=date(2026, 2, 15),
        assume_total=Decimal("20000"),
    )


@pytest.mark.asyncio
async def test_budget_comparison_typed_response_preserves_scope_identity() -> None:
    repo = SimpleNamespace(
        get_budget_vs_spending=AsyncMock(
            return_value={
                "period_type": "month",
                "period_value": "2026-03",
                "items": [
                    {
                        "id": "budget-1",
                        "category_id": None,
                        "scope_type": "tag",
                        "scope_value": "固定",
                        "scope_ref_id": None,
                        "category_name": "固定",
                        "amount": 300.0,
                        "spent": 120.0,
                        "remaining": 180.0,
                        "utilization_pct": 40.0,
                        "currency": "HKD",
                    }
                ],
                "total_budget": 300.0,
                "total_spent": 120.0,
                "total_remaining": 180.0,
                "total_utilization_pct": 40.0,
            }
        )
    )
    response = await budget_comparison(
        repo=repo,
        period_type="month",
        period_value="2026-03",
    )

    assert response.items[0].scope_type == "tag"
    assert response.items[0].scope_value == "固定"
    assert response.items[0].scope_ref_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize("scope_type", ["tag", "category"])
async def test_budget_upsert_matches_and_persists_scope_identity(
    monkeypatch, scope_type: str
) -> None:
    ledger_id = uuid4()
    category_id = uuid4() if scope_type == "category" else None
    scope_value = "固定" if scope_type == "tag" else None
    added_rows: list[BudgetModel] = []
    captured_scalar_stmt: list[object] = []

    class _UpsertSession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            if model is CategoryModel:
                return CategoryModel(
                    id=category_id,
                    ledger_id=ledger_id,
                    name="Food",
                    type="expense",
                    is_budgetable=True,
                    parent_id=None,
                    archived_at=None,
                )
            return None

        async def scalar(self, stmt):
            captured_scalar_stmt.append(stmt)
            return None

        def add(self, row) -> None:
            added_rows.append(row)

        async def flush(self) -> None:
            return None

    @asynccontextmanager
    async def _fake_session_scope():
        yield _UpsertSession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    row = await repo.upsert(
        period_type="month",
        period_value="2026-03",
        amount=Decimal("300"),
        currency="HKD",
        scope_type=scope_type,
        scope_value=scope_value,
        scope_ref_id=str(category_id) if category_id else None,
    )

    assert len(added_rows) == 1
    assert added_rows[0].scope_type == scope_type
    assert added_rows[0].scope_value == scope_value
    assert added_rows[0].scope_ref_id == category_id
    assert added_rows[0].category_id == category_id
    assert row["scope_type"] == scope_type
    assert row["scope_value"] == scope_value
    assert row["scope_ref_id"] == (str(category_id) if category_id else None)
    stmt_sql = str(captured_scalar_stmt[0])
    assert "scope_type" in stmt_sql
    assert "scope_value" in stmt_sql
    assert "scope_ref_id" in stmt_sql


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("category_kwargs", "message"),
    [
        ({"ledger_id": uuid4()}, "Category not found in ledger"),
        (
            {"archived_at": datetime(2026, 10, 12, tzinfo=UTC)},
            "Category not found in ledger",
        ),
        ({"parent_id": uuid4()}, "root expense category"),
        ({"type": "income"}, "root expense category"),
        ({"is_budgetable": False}, "budgetable"),
    ],
)
async def test_budget_upsert_rejects_invalid_category_scope(
    monkeypatch, category_kwargs: dict[str, Any], message: str
) -> None:
    ledger_id = uuid4()
    category_id = uuid4()
    defaults: dict[str, Any] = {
        "id": category_id,
        "ledger_id": ledger_id,
        "name": "Food",
        "type": "expense",
        "is_budgetable": True,
        "parent_id": None,
    }
    defaults.update(category_kwargs)
    category = CategoryModel(**defaults)

    class _CategoryScopeSession:
        def __init__(self) -> None:
            self.scalar = AsyncMock(return_value=None)
            self.add = Mock()
            self.flush = AsyncMock()

        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            if model is CategoryModel:
                return category
            return None

    session = _CategoryScopeSession()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(ValueError, match=message):
        await repo.upsert(
            period_type="month",
            period_value="2026-03",
            amount=Decimal("300"),
            currency="HKD",
            scope_type="category",
            scope_ref_id=str(category_id),
        )
    session.scalar.assert_not_awaited()
    session.add.assert_not_called()
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_budget_plan_reports_saved_comparison_amount_in_reporting_currency(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    total_row = BudgetModel(
        id=uuid4(),
        ledger_id=ledger_id,
        period_type="month",
        period_value="2026-03",
        scope_type="total",
        amount=Decimal("100"),
        currency="USD",
        budget_amount_original=Decimal("100"),
        budget_currency_original="USD",
        comparison_amount_base=Decimal("780"),
        comparison_currency="HKD",
        comparison_policy="fixed_at_create",
        created_at=datetime.now(UTC),
    )

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return []

    class _PlanSession:
        async def execute(self, _stmt):
            return _Result()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        repo,
        "_plan_expense_flow_rows",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(repo, "_budget_pace_history", AsyncMock(return_value={}))

    payload = await repo._build_plan_payload(
        session=_PlanSession(),
        ledger_id=ledger_id,
        month="2026-03",
        currency="HKD",
        root_categories=[],
        plan_rows=[total_row],
        source_type="override",
        effective_month="2026-03",
    )

    assert payload["total_amount"] == 780.0
    assert payload["currency"] == "HKD"


@pytest.mark.asyncio
async def test_category_budget_totals_include_unbudgeted_spending() -> None:
    ledger_id = uuid4()
    category = CategoryModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="Food",
        type="expense",
        is_budgetable=True,
        parent_id=None,
    )

    class _Result:
        def scalars(self):
            return self

        def all(self):
            return [category]

    class _CategorySession:
        async def execute(self, _stmt):
            return _Result()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    payload = await repo._budget_vs_spending_category_family(
        session=_CategorySession(),
        ledger_id=ledger_id,
        period_type="month",
        period_value="2026-03",
        base_currency="HKD",
        budgets=[
            {
                "id": "budget-food",
                "category_id": str(category.id),
                "scope_type": "category",
                "scope_value": None,
                "scope_ref_id": str(category.id),
                "amount": 1000.0,
                "currency": "HKD",
            }
        ],
        flow_rows=[
            {
                "amount_base": 100.0,
                "category_id": str(category.id),
                "description": "Groceries",
            },
            {
                "amount_base": 50.0,
                "category_id": None,
                "description": "Unknown merchant",
            },
        ],
    )

    assert payload["total_spent"] == 150.0
    assert payload["total_remaining"] == 850.0
    assert payload["total_utilization_pct"] == 15.0


@pytest.mark.asyncio
async def test_combined_budget_view_attributes_leaf_spend_to_root_category() -> None:
    ledger_id = uuid4()
    root = CategoryModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="Food",
        type="expense",
        is_budgetable=True,
        parent_id=None,
    )
    leaf = CategoryModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="Groceries",
        type="expense",
        is_budgetable=True,
        parent_id=root.id,
    )

    class _CategoryRows:
        def all(self):
            return [
                (root.id, None, root.name),
                (leaf.id, root.id, leaf.name),
            ]

    class _CombinedSession:
        async def execute(self, _stmt):
            return _CategoryRows()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    payload = await repo._budget_vs_spending_all_family(
        session=_CombinedSession(),
        ledger_id=ledger_id,
        period_type="month",
        period_value="2026-03",
        base_currency="HKD",
        budgets=[
            {
                "id": "budget-food",
                "category_id": str(root.id),
                "scope_type": "category",
                "scope_value": None,
                "scope_ref_id": str(root.id),
                "amount": 500.0,
                "currency": "HKD",
            }
        ],
        flow_rows=[
            {
                "amount_base": 100.0,
                "category_id": str(leaf.id),
                "root_category_id": str(root.id),
                "tags": [],
            }
        ],
    )

    assert payload["items"][0]["spent"] == 100.0


@pytest.mark.asyncio
async def test_budget_vs_spending_allocates_multi_tag_transaction_once_by_priority(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    fixed_budget_id = uuid4()
    daily_budget_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=fixed_budget_id,
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                    BudgetModel(
                        id=daily_budget_id,
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        scope_type="tag",
                        scope_value="日常",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "id": str(uuid4()),
                    "amount_base": 60.0,
                    "category_id": None,
                    "tags": ["日常", "固定"],
                    "type": "expense",
                }
            ]
        ),
    )

    result = await repo.get_budget_vs_spending(
        period_type="month", period_value="2026-03"
    )
    items_by_scope = {item["scope_value"]: item for item in result["items"]}

    assert items_by_scope["固定"]["spent"] == 60.0
    assert items_by_scope["日常"]["spent"] == 0.0
    assert result["total_spent"] == 60.0


@pytest.mark.asyncio
async def test_budget_vs_spending_matches_exact_canonical_transaction_tags(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    fixed_budget_id = uuid4()
    daily_budget_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=fixed_budget_id,
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        scope_type="tag",
                        scope_value="Fixed Expenses",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                    BudgetModel(
                        id=daily_budget_id,
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        scope_type="tag",
                        scope_value="Daily Expenses",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "id": str(uuid4()),
                    "amount_base": 60.0,
                    "category_id": None,
                    "tags": ["Fixed Expenses"],
                    "type": "expense",
                }
            ]
        ),
    )

    result = await repo.get_budget_vs_spending(
        period_type="month", period_value="2026-03"
    )
    items_by_scope = {item["scope_value"]: item for item in result["items"]}

    assert items_by_scope["Fixed Expenses"]["spent"] == 60.0
    assert items_by_scope["Daily Expenses"]["spent"] == 0.0
    assert result["total_spent"] == 60.0


@pytest.mark.asyncio
async def test_budget_vs_spending_derives_week_budget_from_overlapping_months(
    monkeypatch,
) -> None:
    ledger_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-01",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("310"),
                        currency="HKD",
                        budget_amount_original=Decimal("310"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("310"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-02",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("560"),
                        currency="HKD",
                        budget_amount_original=Decimal("560"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("560"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )

    result = await repo.get_budget_vs_spending(
        period_type="week", period_value="2026-W05"
    )

    assert result["items"][0]["amount"] == 80.0
    assert result["total_budget"] == 80.0
    assert result["total_remaining"] == 80.0


@pytest.mark.asyncio
async def test_budget_vs_spending_surfaces_unmatched_tag_spend_as_unbudgeted(
    monkeypatch,
) -> None:
    ledger_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    )
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "id": str(uuid4()),
                    "amount_base": 42.0,
                    "category_id": None,
                    "tags": ["交通"],
                    "type": "expense",
                }
            ]
        ),
    )

    result = await repo.get_budget_vs_spending(
        period_type="month", period_value="2026-03"
    )
    items_by_name = {item["category_name"]: item for item in result["items"]}

    assert "Unbudgeted" in items_by_name
    assert items_by_name["Unbudgeted"]["amount"] == 0.0
    assert items_by_name["Unbudgeted"]["spent"] == 42.0
    assert items_by_name["Unbudgeted"]["remaining"] == -42.0
    assert result["total_budget"] == 100.0
    assert result["total_spent"] == 42.0


@pytest.mark.asyncio
async def test_tag_budget_comparison_totals_include_untagged_spend() -> None:
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    budget_id = str(uuid4())

    result = await repo._budget_vs_spending_tag_family(
        session=None,
        ledger_id=uuid4(),
        period_type="month",
        period_value="2026-05",
        base_currency="HKD",
        budgets=[
            {
                "id": budget_id,
                "category_id": None,
                "scope_type": "tag",
                "scope_value": "Fixed Expenses",
                "scope_ref_id": None,
                "amount": 100.0,
                "currency": "HKD",
            }
        ],
        flow_rows=[
            {
                "amount_base": 20.0,
                "tags": ["Fixed Expenses"],
            },
            {
                "amount_base": 30.0,
                "tags": [],
            },
        ],
    )

    items_by_name = {item["category_name"]: item for item in result["items"]}

    assert items_by_name["Fixed Expenses"]["spent"] == 20.0
    assert items_by_name["Unbudgeted"]["spent"] == 30.0
    assert result["total_budget"] == 100.0
    assert result["total_spent"] == 50.0
    assert result["total_remaining"] == 50.0
    assert result["total_utilization_pct"] == 50.0


@pytest.mark.asyncio
async def test_budget_vs_spending_derives_year_budget_from_monthly_budgets(
    monkeypatch,
) -> None:
    ledger_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-01",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-02",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("250"),
                        currency="HKD",
                        budget_amount_original=Decimal("250"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("250"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )

    result = await repo.get_budget_vs_spending(period_type="year", period_value="2026")

    assert result["items"][0]["amount"] == 350.0
    assert result["total_budget"] == 350.0
    assert result["total_remaining"] == 350.0


@pytest.mark.asyncio
async def test_budget_vs_spending_derives_quarter_from_template_month(
    monkeypatch,
) -> None:
    """Quarter tab repeats one template month across the 3 months in that quarter."""
    ledger_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-04",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("1500"),
                        currency="HKD",
                        budget_amount_original=Decimal("1500"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("1500"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )

    result = await repo.get_budget_vs_spending(
        period_type="quarter",
        period_value="2026-Q2",
        template_period_value="2026-04",
    )

    assert result["items"][0]["amount"] == 4500.0
    assert result["total_budget"] == 4500.0


@pytest.mark.asyncio
async def test_budget_vs_spending_derives_year_from_template_month(
    monkeypatch,
) -> None:
    """Year tab repeats one template month across the full calendar year."""
    ledger_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-04",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("1500"),
                        currency="HKD",
                        budget_amount_original=Decimal("1500"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("1500"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )

    result = await repo.get_budget_vs_spending(
        period_type="year",
        period_value="2026",
        template_period_value="2026-04",
    )

    assert result["items"][0]["amount"] == 18000.0
    assert result["total_budget"] == 18000.0


@pytest.mark.asyncio
async def test_budget_vs_spending_derives_day_budget_from_month_budget(
    monkeypatch,
) -> None:
    ledger_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, _stmt):
            return _Result(
                [
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-02",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("280"),
                        currency="HKD",
                        budget_amount_original=Decimal("280"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("280"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    )
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )

    result = await repo.get_budget_vs_spending(
        period_type="day",
        period_value="2026-02-14",
    )

    assert result["items"][0]["amount"] == 10.0
    assert result["total_budget"] == 10.0
    assert result["total_remaining"] == 10.0


@pytest.mark.asyncio
async def test_budget_vs_spending_summary_totals_do_not_double_count_mixed_scopes(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    category_id = uuid4()

    class _Result:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class _DummySession:
        async def get(self, model, _key, **_kwargs):
            if model is LedgerModel:
                return LedgerModel(
                    id=ledger_id, name="Primary", reporting_currency="HKD"
                )
            return None

        async def execute(self, stmt):
            stmt_sql = str(stmt)
            if "FROM categories" in stmt_sql:
                return _Result([(category_id, None, "Category")])
            return _Result(
                [
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        scope_type="category",
                        scope_ref_id=category_id,
                        category_id=category_id,
                        amount=Decimal("100"),
                        currency="HKD",
                        budget_amount_original=Decimal("100"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("100"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                    BudgetModel(
                        id=uuid4(),
                        ledger_id=ledger_id,
                        period_type="month",
                        period_value="2026-03",
                        scope_type="tag",
                        scope_value="固定",
                        amount=Decimal("200"),
                        currency="HKD",
                        budget_amount_original=Decimal("200"),
                        budget_currency_original="HKD",
                        comparison_amount_base=Decimal("200"),
                        comparison_currency="HKD",
                        comparison_policy="fixed_at_create",
                        created_at=datetime.now(UTC),
                    ),
                ]
            )

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "id": str(uuid4()),
                    "amount_base": 50.0,
                    "category_id": str(category_id),
                    "tags": ["固定"],
                    "type": "expense",
                }
            ]
        ),
    )

    result = await repo.get_budget_vs_spending(
        period_type="month", period_value="2026-03"
    )

    # Category and tag scopes are parallel views of the same money. The summary
    # uses the primary category envelope instead of adding overlapping scopes.
    assert result["total_budget"] == 100.0
    assert result["total_spent"] == 50.0
    assert result["total_remaining"] == 50.0
    assert result["total_utilization_pct"] == 50.0


@pytest.mark.asyncio
@pytest.mark.parametrize("month", ["2026-07", "2026-09"])
async def test_saved_plan_full_allocation_statistics_share_complete_month_history(
    monkeypatch,
    month,
) -> None:
    """Distributions share one read and exclude unfinished months."""
    category_id = uuid4()
    empty_category_id = uuid4()
    roots = [
        SimpleNamespace(id=category_id, name="Food"),
        SimpleNamespace(id=empty_category_id, name="Gifts"),
    ]
    flows = [
        {
            "transaction_date": date(2026, index, 10),
            "amount_base": Decimal(index * 100),
            "root_category_id": str(category_id),
            "tags": ["Daily Expenses"],
        }
        for index in range(1, 8)
    ]
    read_flows = AsyncMock(return_value=flows)
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        read_flows,
    )
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: roots)
            )
        )
    )
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(repo, "_plan_expense_flow_rows", AsyncMock(return_value=[]))
    monkeypatch.setattr(repo, "_budget_pace_history", AsyncMock(return_value=[]))
    payload = await repo._build_plan_payload(
        session=session,
        ledger_id="ledger-test",
        month=month,
        currency="HKD",
        root_categories=roots,
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        as_of_date=date(2026, 7, 16),
        assume_total=Decimal("2000"),
    )
    result = BudgetPlanService.validate(payload)
    stats = result.categories[0].allocation_stats
    assert stats is not None
    assert stats.months == [f"2026-{index:02d}" for index in range(1, 7)]
    assert stats.mean_amount == 350
    assert stats.p50_amount == 350
    assert stats.three_month_average_amount == 500
    assert stats.standard_deviation_amount == 170.78
    assert stats.coefficient_of_variation == 0.488
    assert (stats.p75_amount, stats.p90_amount, stats.p95_amount) == (475, 550, 575)
    assert (stats.active_months, stats.zero_months) == (6, 0)
    tag = next(row for row in result.tags if row.tag == "Daily Expenses")
    assert tag.allocation_stats == stats
    empty = result.categories[1].allocation_stats
    assert empty is not None
    assert (
        empty.mean_amount
        == empty.p50_amount
        == empty.p95_amount
        == empty.three_month_average_amount
        == 0
    )
    assert empty.coefficient_of_variation is None
    assert (empty.active_months, empty.zero_months) == (0, 6)
    assert (
        next(row for row in result.tags if row.tag == "Fixed Expenses").allocation_stats
        == empty
    )
    read_flows.assert_awaited_once()
    scope = read_flows.await_args.kwargs
    assert scope["start_bound"] == date(2026, 1, 1)
    assert scope["end_bound"] == date(2026, 6, 30)
    assert scope["base_currency"] == "HKD"
    assert scope["respect_budget_exclusion"] is True


@pytest.mark.asyncio
async def test_allocation_statistics_preserve_iso_precision_and_zero_months(
    monkeypatch,
) -> None:
    category_id = uuid4()
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(
            return_value=[
                {
                    "transaction_date": date(2026, 3, 10),
                    "amount_base": Decimal("1.005"),
                    "root_category_id": str(category_id),
                    "tags": ["Daily Expenses"],
                }
            ]
        ),
    )
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await repo._recent_allocation_stats(
        session=None,
        ledger_id="ledger-test",
        base_currency="KWD",
        root_categories=[SimpleNamespace(id=category_id)],
        month="2026-04",
        months=3,
    )
    stats = result["category_allocations"][0]
    assert stats["mean_amount"] == stats["three_month_average_amount"] == 0.335
    assert stats["p50_amount"] == 0
    assert stats["p95_amount"] == 0.905
    assert (stats["active_months"], stats["zero_months"]) == (1, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("zero_spend", [False, True])
async def test_subcategory_spending_preserves_booked_root_and_refunds(
    monkeypatch, zero_spend
):
    root_id, other_id, child_id, moved_id, empty_id = [uuid4() for _ in range(5)]
    roots = [
        SimpleNamespace(id=root_id, name="Food", type="expense", is_budgetable=True),
        SimpleNamespace(id=other_id, name="Travel", type="expense", is_budgetable=True),
    ]
    children = [
        SimpleNamespace(id=child_id, name="Meals", parent_id=root_id),
        SimpleNamespace(id=moved_id, name="Moved", parent_id=other_id),
        SimpleNamespace(id=empty_id, name="Unused", parent_id=root_id),
    ]
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [*roots, *children])
            )
        )
    )
    flows = [
        {
            "category_id": str(category_id),
            "root_category_id": str(root_id),
            "transaction_date": date(2026, 10, 2),
            "amount_base": Decimal(0 if zero_spend else amount),
        }
        for category_id, amount in [
            (root_id, 20),
            (child_id, 50),
            (child_id, -10),
            (moved_id, 60),
        ]
    ]
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(repo, "_plan_expense_flow_rows", AsyncMock(return_value=flows))
    monkeypatch.setattr(repo, "_budget_pace_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )
    payload = await repo._build_plan_payload(
        session=session,
        ledger_id="ledger-test",
        month="2026-10",
        currency="HKD",
        root_categories=roots,
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        as_of_date=date(2026, 10, 16),
        assume_total=Decimal("1000"),
    )
    result = BudgetPlanService.validate(payload)
    food, travel = result.categories
    by_id = {item.category_id: item for item in food.subcategories}
    assert food.spent == (0 if zero_spend else 120)
    assert by_id[str(child_id)].spent == (0 if zero_spend else 40)
    assert by_id[str(child_id)].share_pct == (None if zero_spend else 33.33)
    assert by_id[str(moved_id)].share_pct == (None if zero_spend else 50)
    assert by_id[str(empty_id)].spent == 0
    assert by_id[str(empty_id)].share_pct == (None if zero_spend else 0)
    assert travel.subcategories[0].category_id == str(moved_id)
    assert travel.subcategories[0].spent == 0
    assert travel.subcategories[0].share_pct is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "as_of,expected_days",
    [(date(2026, 10, 10), 10), (date(2026, 11, 1), 31), (date(2026, 9, 30), 0)],
)
async def test_category_daily_spend_uses_same_scoped_flows(
    monkeypatch, as_of, expected_days
):
    root_id, leaf_id = uuid4(), uuid4()
    root = SimpleNamespace(id=root_id, name="Food", type="expense", is_budgetable=True)
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [root])
            )
        )
    )
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    flows = (
        [
            {
                "transaction_date": date(2026, 10, 2),
                "amount_base": Decimal("25.50"),
                "category_id": str(leaf_id),
                "root_category_id": str(root_id),
            },
            {
                "transaction_date": "2026-10-02",
                "amount_base": Decimal("10.00"),
                "category_id": str(leaf_id),
                "root_category_id": str(root_id),
            },
            {
                "transaction_date": date(2026, 10, 3),
                "amount_base": Decimal("-5.00"),
                "category_id": str(leaf_id),
                "root_category_id": str(root_id),
            },
        ]
        if expected_days
        else []
    )
    flow_read = AsyncMock(return_value=flows)
    monkeypatch.setattr(repo, "_plan_expense_flow_rows", flow_read)
    monkeypatch.setattr(repo, "_budget_pace_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )
    payload = await repo._build_plan_payload(
        session=session,
        ledger_id="ledger-test",
        month="2026-10",
        currency="HKD",
        root_categories=[root],
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        as_of_date=as_of,
        assume_total=Decimal("310"),
    )
    result = BudgetPlanService.validate(payload)
    category = result.categories[0]
    assert len(category.forecast.daily_spend) == expected_days
    assert sum(category.forecast.daily_spend) == category.spent
    if expected_days:
        assert category.forecast.daily_spend[:4] == [0, 35.5, -5, 0]
    flow_read.assert_awaited_once()
    assert flow_read.call_args.kwargs["end_bound"] == min(as_of, date(2026, 10, 31))


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_date", [False, True])
async def test_total_progress_includes_uncategorized_fixed_and_refunds(
    monkeypatch, missing_date
):
    root_id = uuid4()
    root = SimpleNamespace(id=root_id, name="Food", type="expense", is_budgetable=True)
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [root])
            )
        )
    )
    flows = [
        {
            "transaction_date": date(2026, 10, 1),
            "amount_base": Decimal("50"),
            "category_id": str(root_id),
            "root_category_id": str(root_id),
        },
        {
            "transaction_date": None if missing_date else date(2026, 10, 2),
            "amount_base": Decimal("100"),
            "tags": ["Fixed Expenses"],
        },
        {"transaction_date": "2026-10-02", "amount_base": Decimal("-10")},
    ]
    repo = LedgerBudgetRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    flow_read = AsyncMock(return_value=flows)
    monkeypatch.setattr(repo, "_plan_expense_flow_rows", flow_read)
    monkeypatch.setattr(repo, "_budget_pace_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        "vestry.ledger.repositories.budget.LedgerAnalyticsRepository.load_posted_flow_rows",
        AsyncMock(return_value=[]),
    )
    payload = await repo._build_plan_payload(
        session=session,
        ledger_id="ledger-test",
        month="2026-10",
        currency="HKD",
        root_categories=[root],
        plan_rows=[],
        source_type="empty",
        effective_month=None,
        as_of_date=date(2026, 10, 16),
        assume_total=Decimal("1000"),
    )
    result = BudgetPlanService.validate(payload)
    assert result.spent == 140
    assert result.categories[0].spent == 50
    if missing_date:
        assert result.progress.daily_spend is None
        assert result.progress.cumulative_spend is None
        assert result.progress.projected_cumulative_spend == []
    else:
        assert result.progress.daily_spend[:3] == [50, 90, 0]
        assert result.progress.cumulative_spend[-1] == result.spent
        assert (
            result.progress.projected_cumulative_spend[-1]
            == result.pace.projected_month_end_amount
        )
    flow_read.assert_awaited_once()
