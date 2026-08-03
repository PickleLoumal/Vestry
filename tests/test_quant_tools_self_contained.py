"""Unit tests for ledger-backed auto-resolution in quant tool impls."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest


class _StubSqlRepo:
    def __init__(self, ledger_id: str = "ledger-quant-test") -> None:
        self.cashflow_calls: list[int] = []
        self.ledger_id = ledger_id

    async def resolved_ledger_id(self) -> str:
        return self.ledger_id

    async def get_reporting_currency(self) -> str:
        return "USD"

    async def get_monthly_cashflow(self, months: int = 6, *, window=None):
        if window is not None:
            months = window.months
        self.cashflow_calls.append(months)
        return [
            {
                "period": "2026-01",
                "income": 10_000.0,
                "expense": 6_000.0,
                "net": 4_000.0,
            },
            {
                "period": "2026-02",
                "income": 10_000.0,
                "expense": 6_800.0,
                "net": 3_200.0,
            },
        ]

    async def get_net_worth(self, avg_monthly_expense: float | None = None):
        coverage = (
            {
                "state": "available",
                "months": round(200_000.0 / avg_monthly_expense, 2),
            }
            if avg_monthly_expense is not None and avg_monthly_expense > 0
            else {"state": "unavailable", "months": None}
        )
        return {
            "net_worth": 500_000.0,
            "total_assets": 600_000.0,
            "total_liabilities": 100_000.0,
            "reporting_currency": "USD",
            "financial_structure": {
                "liquid_assets": 200_000.0,
                "liquidity_coverage": coverage,
            },
        }

    async def get_budget_category_diagnostics(self, months: int = 3, as_of=None):
        _ = months, as_of
        return {
            "period": "last_3_complete_months",
            "months": ["2026-02", "2026-03", "2026-04"],
            "currency": "HKD",
            "categories": [
                {
                    "category": "社交",
                    "category_type": "variable_observed",
                    "classification_basis": "varies_across_complete_months",
                    "requires_user_confirmation": False,
                    "monthly_amounts": {
                        "2026-02": 0.0,
                        "2026-03": 891.0,
                        "2026-04": 438.9,
                    },
                    "average": 443.3,
                    "median": 438.9,
                    "max": 891.0,
                    "standard_deviation": 363.75,
                    "variance": 132313.14,
                    "p75": 665.95,
                    "p90": 800.76,
                    "p95": 845.88,
                    "reserve_hint": 134.81,
                    "active_months": 2,
                    "zero_months": 1,
                    "coefficient_of_variation": 0.82,
                    "anomaly_months": [],
                    "sparse": False,
                },
                {
                    "category": "话费",
                    "category_type": "sparse_observed",
                    "classification_basis": "one_or_fewer_active_months",
                    "requires_user_confirmation": True,
                    "monthly_amounts": {
                        "2026-02": 0.0,
                        "2026-03": 0.0,
                        "2026-04": 0.0,
                    },
                    "average": 0.0,
                    "median": 0.0,
                    "max": 0.0,
                    "standard_deviation": 0.0,
                    "variance": 0.0,
                    "p75": 0.0,
                    "p90": 0.0,
                    "p95": 0.0,
                    "reserve_hint": 0.0,
                    "active_months": 0,
                    "zero_months": 3,
                    "coefficient_of_variation": 0.0,
                    "anomaly_months": [],
                    "sparse": True,
                },
            ],
        }


class _StubCashflowEngine:
    def __init__(self) -> None:
        self.last_kwargs: dict | None = None

    def project_runway(self, **kwargs):
        self.last_kwargs = kwargs
        from vestry.agents.quant.engines.models import RunwayProjection

        return RunwayProjection(
            base_scenario_months=12.0,
            bankruptcy_probability=0.01,
            status="SAFE",
        )

    def calculate_bankruptcy_probability(self, **kwargs):
        self.last_kwargs = kwargs
        return {
            "bankruptcy_probability": 0.01,
            "median_final_assets": 100.0,
            "num_simulations": kwargs["num_simulations"],
        }


class _StubMarketDataEngine:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def get_historical_returns(self, *, tickers: list[str], period: str):
        self.calls.append({"tickers": tickers, "period": period})
        return {"tickers": tickers, "period": period}


@pytest.mark.asyncio
async def test_cashflow_project_runway_impl_resolves_none_params_from_ledger() -> None:
    from vestry.agents.quant import tools as qt

    agent = SimpleNamespace(
        sql_repo=_StubSqlRepo(), cashflow_engine=_StubCashflowEngine()
    )

    out = await qt.cashflow_project_runway_impl(agent)
    assert agent.cashflow_engine.last_kwargs is not None
    kw = agent.cashflow_engine.last_kwargs
    assert kw["liquid_assets"] == 200_000.0
    assert kw["monthly_income"] == 10_000.0
    assert kw["monthly_expense"] == 6_400.0
    assert out["base_scenario_months"] == 12.0
    assert out["reporting_currency"] == "USD"


@pytest.mark.asyncio
async def test_market_historical_returns_rejects_unbounded_ticker_fanout() -> None:
    from vestry.agents.quant import tools as qt

    market_engine = _StubMarketDataEngine()
    agent = SimpleNamespace(market_data_engine=market_engine)

    with pytest.raises(ValueError, match="Too many tickers"):
        await qt.market_historical_returns_impl(
            agent,
            tickers=[f"T{i}" for i in range(11)],
            period="5y",
        )

    assert market_engine.calls == []


@pytest.mark.asyncio
async def test_cashflow_bankruptcy_rejects_excessive_simulation_controls() -> None:
    from vestry.agents.quant import tools as qt

    agent = SimpleNamespace(
        sql_repo=_StubSqlRepo(),
        cashflow_engine=_StubCashflowEngine(),
    )

    with pytest.raises(ValueError, match="num_simulations"):
        await qt.cashflow_bankruptcy_prob_impl(
            agent,
            liquid_assets=100_000.0,
            monthly_income=10_000.0,
            monthly_expense=8_000.0,
            num_simulations=50_001,
            months=120,
        )

    assert agent.cashflow_engine.last_kwargs is None


@pytest.mark.asyncio
async def test_scoring_burn_stats_impl_auto_series_from_ledger() -> None:
    from vestry.agents.quant import tools as qt

    class _SE:
        def calculate_burn_stats(self, series):
            self.series = series
            return {
                "mean": 1.0,
                "median": 1.0,
                "std": 0.0,
                "mad": 0.0,
                "volatility": "low",
            }

    se = _SE()
    agent = SimpleNamespace(sql_repo=_StubSqlRepo(), scoring_engine=se)

    out = await qt.scoring_burn_stats_impl(agent, burn_series=None, months=6)
    assert se.series == [0.0, 0.0]  # max(-net, 0) for net positive months
    assert out["mean"] == 1.0
    assert out["reporting_currency"] == "USD"


@pytest.mark.asyncio
async def test_quant_get_budget_diagnostics_impl_returns_fit_metrics(
    monkeypatch,
) -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _BudgetRepo(_StubSqlRepo):
        async def get_monthly_cashflow(self, months: int = 6, *, window=None):
            if window is not None:
                months = window.months
            self.cashflow_calls.append(months)
            return [
                {
                    "period": "2026-04",
                    "income": 10_000.0,
                    "expense": 6_400.0,
                    "net": 3_600.0,
                },
                {
                    "period": "2026-03",
                    "income": 0.0,
                    "expense": 0.0,
                    "net": 0.0,
                },
                {
                    "period": "2026-02",
                    "income": 10_000.0,
                    "expense": 6_400.0,
                    "net": 3_600.0,
                },
            ]

    repo = _BudgetRepo()
    agent = SimpleNamespace(sql_repo=repo)
    monkeypatch.setattr(
        "vestry.agents.quant.tools.ledger_business_date",
        lambda: date(2026, 5, 15),
    )
    handler = build_quant_handlers(agent)["quant_get_budget_diagnostics"]

    out = await handler({"months": 3, "as_of": "2026-05-15"})

    assert repo.cashflow_calls == [3]
    assert out["query_scope"]["ledger_id"] == "ledger-quant-test"
    assert out["query_scope"]["as_of"] == "2026-05-15"
    assert out["query_scope"]["arguments"]["detail"] == "summary"
    assert out["scope_fingerprint"] == out["query_scope"]["scope_fingerprint"]
    other_out = await build_quant_handlers(
        SimpleNamespace(sql_repo=_BudgetRepo("ledger-quant-other"))
    )["quant_get_budget_diagnostics"](
        {"months": 3, "as_of": "2026-05-15"}
    )
    assert other_out["scope_fingerprint"] != out["scope_fingerprint"]
    assert out["reporting_currency"] == "HKD"
    assert out["budget_diagnostics"]["period"] == "last_3_complete_months"
    assert [row["period"] for row in out["budget_diagnostics"]["cash_flow"]] == [
        "2026-04",
        "2026-03",
        "2026-02",
    ]
    assert out["budget_diagnostics"]["cash_flow"][1] == {
        "period": "2026-03",
        "income": 0.0,
        "expense": 0.0,
        "net": 0.0,
    }
    summary = out["budget_diagnostics"]["cash_flow_summary"]
    assert summary["average_income"] == 6666.67
    assert summary["average_expense"] == 4266.67
    assert summary["average_net"] == 2400.0
    assert summary["savings_rate_ratio"] == 0.36
    assert summary["savings_rate_percent"] == 36.0
    assert summary["liquidity_coverage"] == {
        "state": "available",
        "months": 46.88,
    }
    assert "fixed_candidate_share" in summary
    social = out["budget_diagnostics"]["categories"][0]
    assert social["category"] == "社交"
    assert social["monthly_amounts"]["2026-02"] == 0.0
    assert social["average"] == 443.3
    assert social["p75"] == 665.95
    assert social["p90"] == 800.76
    assert social["p95"] == 845.88
    assert social["reserve_hint"] == 134.81
    phone = out["budget_diagnostics"]["categories"][1]
    assert phone["category_type"] == "sparse_observed"
    assert phone["requires_user_confirmation"] is True
    assert phone["sparse"] is True


@pytest.mark.asyncio
async def test_expense_tool_compares_categories_across_equal_periods() -> None:
    from vestry.agents.quant.tools import quant_get_expenses_impl

    class _ExpenseRepo:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def get_expenses_by_period(self, **kwargs):
            self.calls.append(kwargs)
            if kwargs.get("start_date") == "2026-01-01":
                return {
                    "currency": "HKD",
                    "total_expense": 120.0,
                    "categories": [
                        {
                            "category_id": "dining",
                            "name": "餐饮",
                            "path": "餐饮",
                            "amount": 100.0,
                            "percentage": 83.33,
                        },
                        {
                            "category_id": "social",
                            "name": "社交",
                            "path": "社交",
                            "amount": 20.0,
                            "percentage": 16.67,
                        },
                    ],
                }
            return {
                "currency": "HKD",
                "period": "2026-03-01_to_2026-04-30",
                "start_date": "2026-03-01",
                "end_date": "2026-04-30",
                "total_expense": 230.0,
                "categories": [
                    {
                        "category_id": "dining",
                        "name": "餐饮",
                        "path": "餐饮",
                        "amount": 150.0,
                        "percentage": 65.22,
                    },
                    {
                        "category_id": "social",
                        "name": "社交",
                        "path": "社交",
                        "amount": 80.0,
                        "percentage": 34.78,
                    },
                ],
                "comparison": {
                    "compare_to": "prev_period",
                    "current_start_date": "2026-03-01",
                    "current_end_date": "2026-04-30",
                    "previous_start_date": "2026-01-01",
                    "previous_end_date": "2026-02-28",
                    "prev_total": 120.0,
                    "change_amount": 110.0,
                    "change_pct": 91.67,
                },
            }

    repo = _ExpenseRepo()
    out = await quant_get_expenses_impl(
        SimpleNamespace(sql_repo=repo),
        period="last_2_complete_months",
        compare_to="prev_period",
        top_n=1,
    )

    assert len(repo.calls) == 2
    assert repo.calls[0]["top_n"] == 0
    assert repo.calls[1]["top_n"] == 0
    assert [item["category_id"] for item in out["expense_breakdown"]["categories"]] == [
        "social"
    ]
    comparison = out["expense_breakdown"]["comparison"]["categories"]
    assert [item["category_id"] for item in comparison] == ["social"]
    assert comparison[0]["change_amount"] == 60.0
    assert comparison[0]["change_pct"] == 300.0


@pytest.mark.asyncio
async def test_balance_tool_marks_point_in_time_claim_limit() -> None:
    from vestry.orchestrator.tools.handlers.quant import _contractualize_quant_result

    out = await _contractualize_quant_result(
        tool_name="quant_get_balance",
        arguments={},
        result={
            "balance": {
                "currency": "USD",
                "net_worth": 500_000.0,
                "total_assets": 600_000.0,
                "total_liabilities": 100_000.0,
                "liquid_assets": 200_000.0,
            }
        },
        quant_agent=SimpleNamespace(sql_repo=_StubSqlRepo()),
    )

    assert out["claim_constraints"] == [
        "This result is one point-in-time balance observation.",
        (
            "Do not claim net-worth growth, decline, or income conversion into net "
            "worth unless another dated net-worth observation with the same scope "
            "is available."
        ),
    ]


@pytest.mark.asyncio
async def test_cashflow_tool_publishes_monthly_and_window_net_evidence() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    out = await build_quant_handlers(
        SimpleNamespace(sql_repo=_StubSqlRepo())
    )["quant_get_cashflow"]({"months": 2})

    assert out["cash_flow_summary"] == {
        "income_total": 20_000.0,
        "expense_total": 12_800.0,
        "net_total": 7_200.0,
        "month_count": 2,
    }
    evidence_by_label = {item["label"]: item for item in out["evidence"]}
    assert evidence_by_label["Monthly Net Cash Flow: 2026-01"][
        "display_value"
    ] == "4,000.00 USD"
    assert evidence_by_label["Cash Flow Window Net"]["display_value"] == (
        "7,200.00 USD"
    )
    assert out["claim_constraints"] == [
        (
            "Cash flow can establish income, expense, and net-saving changes; it "
            "cannot by itself establish a change in net worth."
        )
    ]


@pytest.mark.asyncio
async def test_spending_simulation_handler_publishes_currency_evidence() -> None:
    """The real nested simulation result must survive the Chat tool boundary."""
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _SimulationAgent:
        sql_repo = _StubSqlRepo()

        async def simulate_spending_plan(self, **_arguments):
            report = {
                "simulation": {
                    "expense_original": 1_000.0,
                    "expense_currency": "USD",
                    "reporting_currency": "USD",
                    "fx_rate_used": 1.0,
                    "expense_reporting_amount": 1_000.0,
                    "expense_buffered_reporting_amount": 1_050.0,
                    "safety_margin_pct": 0.05,
                    "liquid_assets_pre": 200_000.0,
                    "liquid_assets_post": 198_950.0,
                    "emergency_coverage_pre_months": 31.25,
                    "emergency_coverage_post_months": 31.09,
                    "emergency_coverage_pre_state": "available",
                    "emergency_coverage_post_state": "available",
                    "net_burn_runway_pre_months": None,
                    "net_burn_runway_post_months": None,
                    "net_burn_runway_pre_state": "not_depleting",
                    "net_burn_runway_post_state": "not_depleting",
                    "recovery_months_to_restore_spend": 0.28,
                    "status": "Warning",
                },
                "metrics": {
                    "avg_monthly_income": 10_000.0,
                    "avg_monthly_expense": 6_400.0,
                    "avg_monthly_net_flow": 3_600.0,
                },
                "risk_assessment": None,
            }
            return SimpleNamespace(
                model_dump=lambda **_kwargs: report,
            )

    out = await build_quant_handlers(_SimulationAgent())[
        "quant_simulate_spending"
    ]({"expense_amount": 1_000.0, "expense_currency": "USD"})

    assert out["reporting_currency"] == "USD"
    assert out["query_scope"]["reporting_currency"] == "USD"
    evidence_by_label = {item["label"]: item for item in out["evidence"]}
    assert evidence_by_label["Avg Monthly Income"]["quantity"]["currency"] == "USD"
    assert evidence_by_label["Proposed Spend (USD 1,000)"]["quantity"][
        "currency"
    ] == "USD"


@pytest.mark.asyncio
async def test_empty_cashflow_emits_availability_without_zero_facts() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _EmptyRepo(_StubSqlRepo):
        async def get_monthly_cashflow(self, months: int = 6, *, window=None):
            return []

        async def get_reporting_currency(self) -> str:
            return "HKD"

    out = await build_quant_handlers(
        SimpleNamespace(sql_repo=_EmptyRepo())
    )["quant_get_cashflow"]({"months": 3})

    assert out["health"]["status"] == "empty"
    assert out["availability"] == "empty"
    assert (
        out["summary_text"]
        == "No ledger records were available for this analysis."
    )
    assert [item["label"] for item in out["evidence"]] == ["Data availability"]
    assert out["evidence"][0]["display_value"] == "Empty"
    assert out["evidence"][0]["quantity"] is None


class _StubGoalRepo:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows
        self.list_calls: list[bool] = []

    async def list(self, *, active_only: bool = False) -> list[dict]:
        self.list_calls.append(active_only)
        return (
            self._rows
            if not active_only
            else [row for row in self._rows if row.get("status") == "active"]
        )


@pytest.mark.asyncio
async def test_quant_get_goals_impl_lists_active_goals(monkeypatch) -> None:
    from vestry.agents.quant import tools as qt

    repo = _StubGoalRepo(
        [
            {
                "id": "g-1",
                "title": "Emergency Fund",
                "status": "active",
                "priority": "critical",
                "scope_type": "ledger",
                "primary_metric": {
                    "metric_id": "liquid_assets",
                    "operator": "gte",
                    "target_value": 100000,
                    "unit": "HKD",
                },
                "target_date": "2026-12-31",
                "latest_snapshot": {"status": "on_track"},
            },
        ]
    )
    monkeypatch.setattr(qt, "LedgerGoalRepository", lambda *a, **k: repo)
    monkeypatch.setattr(qt, "get_runtime_user_id", lambda: "user-1")

    out = await qt.quant_get_goals_impl(
        agent=SimpleNamespace(sql_repo=_StubSqlRepo())
    )

    assert repo.list_calls == [True]
    assert out["count"] == 1
    goal = out["goals"][0]
    assert goal["title"] == "Emergency Fund"
    assert goal["primary_metric"] == "liquid_assets >= 100000 HKD"
    assert goal["current_status"] == "on_track"
    assert out["summary"] == "1 active goal: Emergency Fund"


@pytest.mark.asyncio
async def test_quant_get_goals_impl_preserves_savings_goal_account_progress(
    monkeypatch,
) -> None:
    from vestry.agents.quant import tools as qt

    repo = _StubGoalRepo(
        [
            {
                "id": "g-save-1",
                "title": "Japan trip",
                "kind": "savings",
                "status": "active",
                "priority": "standard",
                "scope_type": "account",
                "primary_metric": None,
                "target_date": None,
                "savings": {
                    "funding_mode": "virtual",
                    "funding_account": {
                        "id": "account-goal-jpy",
                        "name": "Japan trip savings",
                        "currency_code": "JPY",
                        "is_virtual": True,
                        "current_balance": 19000,
                    },
                    "target_amount": 500000,
                    "current_amount": 19000,
                    "percentage": 3.8,
                    "funded": False,
                    "source_breakdown": [
                        {
                            "source_id": "funding-source-1",
                            "account_id": "hsbc-hkd",
                            "account_name": "HSBC Savings",
                            "contributed_amount": 1000,
                            "outstanding_amount": 1000,
                        }
                    ],
                },
            },
        ]
    )
    monkeypatch.setattr(qt, "LedgerGoalRepository", lambda *a, **k: repo)
    monkeypatch.setattr(qt, "get_runtime_user_id", lambda: "user-1")

    out = await qt.quant_get_goals_impl(
        agent=SimpleNamespace(sql_repo=_StubSqlRepo())
    )

    goal = out["goals"][0]
    assert goal["kind"] == "savings"
    assert goal["current_status"] == "in_progress"
    assert goal["savings"] == {
        "funding_mode": "virtual",
        "funding_account": {
            "id": "account-goal-jpy",
            "name": "Japan trip savings",
            "currency_code": "JPY",
            "is_virtual": True,
            "current_balance": 19000,
        },
        "target_amount": 500000,
        "current_amount": 19000,
        "percentage": 3.8,
        "funded": False,
        "source_breakdown": [
            {
                "source_id": "funding-source-1",
                "account_id": "hsbc-hkd",
                "account_name": "HSBC Savings",
                "contributed_amount": 1000,
                "outstanding_amount": 1000,
            }
        ],
    }
    from vestry.orchestrator.tools.evidence import _attach_evidence

    evidence = _attach_evidence("quant_get_goals", out)["evidence"]
    assert {item["label"] for item in evidence} == {
        "Japan trip target",
        "Japan trip saved",
        "Japan trip funded",
    }
    assert all("goals.g-save-1.savings" in item["locator"] for item in evidence)


@pytest.mark.asyncio
async def test_quant_get_goals_impl_reports_no_active_goals(monkeypatch) -> None:
    from vestry.agents.quant import tools as qt

    repo = _StubGoalRepo([])
    monkeypatch.setattr(qt, "LedgerGoalRepository", lambda *a, **k: repo)
    monkeypatch.setattr(qt, "get_runtime_user_id", lambda: None)
    monkeypatch.setattr(qt, "get_ledger_owner_user_id", lambda: None)

    out = await qt.quant_get_goals_impl(
        agent=SimpleNamespace(sql_repo=_StubSqlRepo())
    )

    assert out["count"] == 0
    assert out["goals"] == []
    assert out["summary"] == "No active goals are recorded for this account."
