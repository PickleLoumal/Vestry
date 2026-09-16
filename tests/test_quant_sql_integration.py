import asyncio
from datetime import date
from unittest.mock import ANY, AsyncMock

import pytest

from vestry.agents.quant.agent import QuantAgent
from vestry.domain.health import DataHealthStatus
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.ledger.repositories.fx import MissingFxRatesError


@pytest.fixture
def mock_sql_repo():
    repo = AsyncMock()
    # Setup default returns
    repo.get_reporting_currency.return_value = "HKD"
    repo.get_net_worth.return_value = {
        "total_assets": 1000000.0,
        "total_liabilities": 0.0,
        "net_worth": 1000000.0,
        "assets_breakdown": [],
        "reporting_currency": "HKD",
        "financial_structure": {
            "operational_net_worth": 1000000,
            "liquid_assets": 1000000,
            "liquidity_coverage": {
                "state": "available",
                "months": 50,
                "liquid_assets": 1000000,
                "average_monthly_expense": 20000,
                "reason": None,
            },
            "debt_quality_score": 100,
            "mortgage_debt": 0,
            "other_debt": 0,
            "diagnosis_tags": [],
        },
    }
    repo.get_monthly_cashflow.return_value = [
        {"period": "2024-01", "income": 50000.0, "expense": 20000.0, "net": 30000.0}
    ]
    repo.get_category_breakdown.return_value = []
    empty_exp_1m = {
        "days": [],
        "daily_average_expense": 0.0,
        "current_window_total_expense": 0.0,
        "prior_window_total_expense": 0.0,
    }
    empty_inc_1m = {
        "days": [],
        "daily_average_income": 0.0,
        "current_window_total_income": 0.0,
        "prior_window_total_income": 0.0,
    }
    repo.get_expense_daily_windows_1m.return_value = empty_exp_1m
    repo.get_expense_mtd_vs_prior_mtd.return_value = {
        "current_mtd_expense": 0.0,
        "prior_mtd_expense": 0.0,
    }
    repo.get_income_daily_windows_1m.return_value = empty_inc_1m
    repo.get_income_mtd_vs_prior_mtd.return_value = {
        "current_mtd_income": 0.0,
        "prior_mtd_income": 0.0,
    }
    repo.get_resilience_floor_inputs.return_value = {}
    repo.get_transaction_duplicate_candidates.return_value = {
        "transactions": [],
        "scan": {"transactions_scanned": 0, "truncated": False},
    }
    repo._owner_user_id = None
    return repo


@pytest.mark.asyncio
async def test_deep_scan_sql_mode(mock_sql_repo):
    """Test the happy path where SQL repo returns data successfully."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo

    report = await agent.perform_deep_scan(use_sql=True)

    # Verify SQL repo was called
    mock_sql_repo.get_net_worth.assert_called_once()
    primary_call = next(
        call
        for call in mock_sql_repo.get_monthly_cashflow.call_args_list
        if call.kwargs.get("tag") is None
    )
    assert primary_call.kwargs["window"].mode == "complete_months"
    assert primary_call.kwargs["window"].months == 3
    mock_sql_repo.get_category_breakdown.assert_any_call("Expense", scope=ANY, tag=None)
    mock_sql_repo.get_category_breakdown.assert_any_call("Revenue", scope=ANY, tag=None)

    # Verify report content from mocked data
    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.cash_flow[0].net == 30000.0


@pytest.mark.asyncio
async def test_deep_scan_unknown_liquidity_retains_net_worth_and_flows(mock_sql_repo):
    mock_sql_repo.get_net_worth.return_value["financial_structure"] = {
        "operational_net_worth": 1000000,
        "liquid_assets": None,
        "liquidity_coverage": {
            "state": "unavailable",
            "months": None,
            "liquid_assets": None,
            "average_monthly_expense": 20000,
            "reason": "missing_liquidity_data",
        },
        "debt_quality_score": 100,
        "mortgage_debt": 0,
        "other_debt": 0,
        "diagnosis_tags": [],
    }
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    report, health = await agent._deep_scan_with_health()
    assert report.metrics.net_worth.net_worth == 1000000
    assert report.metrics.cash_flow[0].income == 50000
    assert report.metrics.survival_runway.state.value == "unavailable"
    assert report.metrics.shock_case.recovery_months is None
    assert report.metrics.monte_carlo is None
    assert health.status == DataHealthStatus.PARTIAL
    assert "account_liquidity" in health.missing_data_types


@pytest.mark.asyncio
async def test_deep_scan_as_of_anchors_every_point_in_time_ledger_read(
    mock_sql_repo,
):
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    analysis_date = date(2026, 7, 31)

    report = await agent.perform_deep_scan(
        use_sql=True,
        as_of=analysis_date,
    )

    primary_call = next(
        call
        for call in mock_sql_repo.get_monthly_cashflow.call_args_list
        if call.kwargs.get("tag") is None
    )
    assert primary_call.kwargs["window"].as_of == analysis_date
    mock_sql_repo.get_net_worth.assert_called_once_with(
        avg_monthly_expense=20_000.0,
        as_of=analysis_date,
    )
    mock_sql_repo.get_expense_mtd_vs_prior_mtd.assert_called_once_with(
        None,
        as_of=analysis_date,
    )
    mock_sql_repo.get_income_mtd_vs_prior_mtd.assert_called_once_with(
        None,
        as_of=analysis_date,
    )
    mock_sql_repo.get_resilience_floor_inputs.assert_called_once_with(
        as_of=analysis_date,
        horizon_days=30,
    )
    assert report.meta["analysis_scope"]["window"]["as_of"] == "2026-07-31"


@pytest.mark.asyncio
async def test_dashboard_deep_scan_returns_before_background_drawdown(
    mock_sql_repo, monkeypatch
):
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    mock_sql_repo.get_net_worth.return_value["assets_breakdown"] = [
        {
            "name": "Brokerage (SPY)",
            "is_liquid": True,
            "value": 500000.0,
            "allocation": 0.5,
        }
    ]
    drawdown_started = asyncio.Event()

    async def hanging_drawdown(**_kwargs):
        drawdown_started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(
        "vestry.agents.quant.agent.HISTORICAL_DRAWDOWN_TIMEOUT_SECONDS", 0.01
    )
    agent.risk_model_engine.analyze_historical_drawdown = AsyncMock(
        side_effect=hanging_drawdown
    )

    report = await asyncio.wait_for(
        agent.perform_deep_scan(
            use_sql=True,
            background_historical_drawdown=True,
        ),
        timeout=0.5,
    )
    await asyncio.wait_for(drawdown_started.wait(), timeout=0.1)
    await asyncio.sleep(0.02)

    assert report.metrics.historical_drawdown is not None
    assert agent._historical_drawdown_tasks == {}


@pytest.mark.asyncio
async def test_deep_scan_sql_mode_reuses_shared_duplicate_detection(mock_sql_repo):
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    booked_on = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=3,
        as_of=ledger_business_date(),
    ).end_date
    mock_sql_repo.get_transaction_duplicate_candidates.return_value = {
        "transactions": [
            {
                "transaction_id": "tx-1",
                "account_id": "cash",
                "booked_on": booked_on,
                "amount": 36,
                "currency": "HKD",
                "description": "烘干衣服",
                "external_id": None,
                "fingerprint": None,
                "transaction_type": "expense",
            },
            {
                "transaction_id": "tx-2",
                "account_id": "cash",
                "booked_on": booked_on,
                "amount": 36,
                "currency": "HKD",
                "description": "烘干衣服",
                "external_id": None,
                "fingerprint": None,
                "transaction_type": "expense",
            },
        ],
        "scan": {"transactions_scanned": 2, "truncated": False},
    }

    report = await agent.perform_deep_scan(use_sql=True)

    duplicates = report.metrics.anomalies.duplicate_review_groups
    assert len(duplicates) == 1
    assert duplicates[0].member_transaction_ids == ["tx-1", "tx-2"]
    assert duplicates[0].strongest_match_kind == "exact_fingerprint"
    assert duplicates[0].confidence_tier == "high"
    assert report.meta["duplicate_scan"]["transactions_scanned"] == 2
    assert report.meta["duplicate_scan"]["high_confidence_group_count"] == 1


@pytest.mark.asyncio
async def test_deep_scan_sql_failure_raises(mock_sql_repo):
    """On SQL failure the agent returns an error report (no API fallback)."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo

    mock_sql_repo.get_monthly_cashflow.side_effect = Exception("DB Connection Refused")

    report = await agent.perform_deep_scan(use_sql=True)

    assert report.metrics.survival_runway.status == "error"
    assert "DB Connection Refused" in report.metrics.survival_runway.recommendation
    mock_sql_repo.get_monthly_cashflow.assert_called()


@pytest.mark.asyncio
async def test_deep_scan_health_preserves_sql_failure_as_unavailable(mock_sql_repo):
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    mock_sql_repo.get_monthly_cashflow.side_effect = RuntimeError(
        "DB Connection Refused"
    )

    report, health = await agent._deep_scan_with_health()

    assert health.status is DataHealthStatus.UNAVAILABLE
    assert health.failed_sources == ["ledger_sql"]
    assert health.user_action_required == "check_connection"
    assert health.error_details == {"error": "DB Connection Refused"}
    assert report.metrics.survival_runway.status == "error"
    assert report.meta["source_failure"] == {
        "source": "ledger_sql",
        "error": "DB Connection Refused",
    }


@pytest.mark.asyncio
async def test_deep_scan_keeps_core_metrics_when_resilience_floor_fx_is_missing(
    mock_sql_repo,
    monkeypatch,
):
    """An optional resilience-floor failure must not blank the Overview report."""
    agent = QuantAgent()
    agent.sql_repo = mock_sql_repo
    monkeypatch.setattr(
        "vestry.onboarding.baseline_resolver.FinancialBaselineResolver.resolve",
        AsyncMock(return_value=None),
    )
    mock_sql_repo.get_resilience_floor_inputs.side_effect = MissingFxRatesError(
        [{"from": "USD", "to": "HKD"}]
    )

    report = await agent.perform_deep_scan(use_sql=True)

    assert report.metrics.net_worth.net_worth == 1000000.0
    assert len(report.metrics.cash_flow) == 1
    assert report.metrics.resilience_floor is None
