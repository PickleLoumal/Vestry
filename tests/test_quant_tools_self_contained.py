"""Unit tests for ledger-backed auto-resolution in quant tool impls."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest


def _materialize(tool_name: str, payload: dict) -> dict:
    from vestry.orchestrator.tools.evidence import _attach_evidence

    return _attach_evidence(tool_name, payload)


def test_quant_balance_contract_rejects_arbitrary_nested_payload() -> None:
    from pydantic import ValidationError

    from vestry.application.services.quant_tool_contract import (
        make_quant_query_scope,
        quant_tool_output_schema,
        validate_quant_tool_result,
    )

    scope = make_quant_query_scope(
        ledger_id="ledger-quant-contract",
        tool_name="quant_get_balance",
        as_of="2026-08-08",
        timezone="Asia/Shanghai",
        reporting_currency="USD",
        arguments={},
    )
    with pytest.raises(ValidationError):
        validate_quant_tool_result(
            "quant_get_balance",
            {
                "availability": "available",
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "summary_text": "Balance retrieved.",
                "reporting_currency": "USD",
                "claim_constraints": [],
                "balance": {
                    "totally_wrong_nested_shape": {
                        "currency": "NOT_ISO",
                        "amount": "not-a-number",
                    }
                },
            },
        )

    schema = quant_tool_output_schema("quant_get_balance")
    assert schema["additionalProperties"] is False
    assert schema["properties"]["balance"]["$ref"].endswith("/QuantBalance")


def test_quant_balance_contract_accepts_installment_commitments() -> None:
    from vestry.application.services.quant_tool_contract import (
        make_quant_query_scope,
        validate_quant_tool_result,
    )
    from vestry.orchestrator.tools.evidence import _attach_evidence

    scope = make_quant_query_scope(
        ledger_id="ledger-quant-contract",
        tool_name="quant_get_balance",
        as_of="2026-08-13",
        timezone="Asia/Hong_Kong",
        reporting_currency="HKD",
        arguments={"include_breakdown": True},
    )
    result = validate_quant_tool_result(
        "quant_get_balance",
        {
            "availability": "available",
            "query_scope": scope,
            "scope_fingerprint": scope["scope_fingerprint"],
            "summary_text": "Balance retrieved.",
            "reporting_currency": "HKD",
            "claim_constraints": [],
            "balance": {
                "total_assets": 120_000.0,
                "total_liabilities": 25_000.0,
                "net_worth": 95_000.0,
                "liquid_assets": 40_000.0,
                "currency": "HKD",
                "financial_structure": {
                    "liquid_assets": 40_000.0,
                    "other_debt": 25_000.0,
                    "installment_commitments": 8_000.0,
                },
            },
        },
    )

    assert (
        result["balance"]["financial_structure"]["installment_commitments"]
        == 8_000.0
    )
    evidence = _attach_evidence("quant_get_balance", result)["evidence"]
    commitment = next(
        item for item in evidence if item["label"] == "Installment Commitments"
    )
    assert commitment["locator"] == (
        "balance.financial_structure.installment_commitments"
    )


def test_quant_balance_contract_rejects_negative_installment_commitments() -> None:
    from pydantic import ValidationError

    from vestry.application.services.quant_tool_contract import (
        make_quant_query_scope,
        validate_quant_tool_result,
    )

    scope = make_quant_query_scope(
        ledger_id="ledger-negative-installment",
        tool_name="quant_get_balance",
        as_of="2026-08-13",
        timezone="Asia/Hong_Kong",
        reporting_currency="HKD",
        arguments={},
    )

    with pytest.raises(ValidationError):
        validate_quant_tool_result(
            "quant_get_balance",
            {
                "availability": "available",
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "summary_text": "Balance retrieved.",
                "reporting_currency": "HKD",
                "claim_constraints": [],
                "balance": {
                    "total_assets": 10_000.0,
                    "total_liabilities": 1_000.0,
                    "net_worth": 9_000.0,
                    "liquid_assets": 5_000.0,
                    "currency": "HKD",
                    "financial_structure": {
                        "liquid_assets": 5_000.0,
                        "installment_commitments": -1.0,
                    },
                },
            },
        )


def test_quant_balance_contract_rejects_scope_currency_mismatch() -> None:
    from pydantic import ValidationError

    from vestry.application.services.quant_tool_contract import (
        make_quant_query_scope,
        validate_quant_tool_result,
    )

    scope = make_quant_query_scope(
        ledger_id="ledger-currency-mismatch",
        tool_name="quant_get_balance",
        as_of="2026-08-13",
        timezone="Asia/Hong_Kong",
        reporting_currency="USD",
        arguments={"as_of": "2026-08-13"},
    )

    with pytest.raises(ValidationError, match="reporting currency"):
        validate_quant_tool_result(
            "quant_get_balance",
            {
                "availability": "available",
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "summary_text": "Balance retrieved.",
                "reporting_currency": "USD",
                "claim_constraints": [],
                "balance": {
                    "total_assets": 10_000.0,
                    "total_liabilities": 1_000.0,
                    "net_worth": 9_000.0,
                    "liquid_assets": 5_000.0,
                    "currency": "EUR",
                },
            },
        )


def test_quant_expense_contract_accepts_native_calendar_comparison() -> None:
    from vestry.application.services.quant_tool_contract import (
        make_quant_query_scope,
        validate_quant_tool_result,
    )

    arguments = {
        "period": "this_month",
        "compare_to": "calendar_month",
        "trailing_months": 3,
    }
    scope = make_quant_query_scope(
        ledger_id="ledger-expense-comparison",
        tool_name="quant_get_expenses",
        as_of="2026-09-10",
        timezone="Asia/Hong_Kong",
        reporting_currency="HKD",
        arguments=arguments,
        start_date="2026-09-01",
        end_date="2026-09-10",
    )
    result = validate_quant_tool_result(
        "quant_get_expenses",
        {
            "availability": "available",
            "query_scope": scope,
            "scope_fingerprint": scope["scope_fingerprint"],
            "summary_text": "Expenses retrieved.",
            "reporting_currency": "HKD",
            "claim_constraints": [],
            "expense_breakdown": {
                "period": "this_month",
                "start_date": "2026-09-01",
                "end_date": "2026-09-10",
                "total_expense": 450,
                "categories": [],
                "currency": "HKD",
                "filters": {
                    "categories": None,
                    "exclude_categories": None,
                    "min_amount": None,
                    "max_amount": None,
                    "group_by": "category",
                    "sort_by": "amount",
                    "category_match": "exact",
                    "category_view": "full_path",
                    "exclude_from_ei": True,
                },
                "comparison": {
                    "compare_to": "calendar_month",
                    "current_start_date": "2026-09-01",
                    "current_end_date": "2026-09-10",
                    "previous_start_date": "2026-08-01",
                    "previous_end_date": "2026-08-10",
                    "prev_total": 300,
                    "change_pct": 50,
                    "percentage_state": "available",
                    "percentage_unavailable_reason": None,
                    "change_amount": 150,
                    "alignment": "calendar_month_to_date",
                    "trailing_months": 3,
                    "trailing_average": 240,
                    "change_from_trailing_average": 210,
                    "change_from_trailing_average_pct": 87.5,
                    "current_period_state": "partial",
                    "trailing_periods": [
                        {
                            "start_date": "2026-08-01",
                            "end_date": "2026-08-10",
                            "amount": 300,
                        },
                        {
                            "start_date": "2026-07-01",
                            "end_date": "2026-07-10",
                            "amount": 210,
                        },
                        {
                            "start_date": "2026-06-01",
                            "end_date": "2026-06-10",
                            "amount": 210,
                        },
                    ],
                },
            },
        },
    )

    assert result["expense_breakdown"]["comparison"]["trailing_average"] == 240


@pytest.mark.parametrize(
    "arguments",
    [
        {"expense_amount": 0.0},
        {"expense_amount": -1.0},
        {"expense_amount": 100.0, "fx_rate": 0.0},
        {"expense_amount": 100.0, "safety_margin_pct": -0.01},
        {"expense_amount": 100.0, "safety_margin_pct": 1.01},
        {"expense_amount": 100.0, "expense_currency": "usd"},
    ],
)
def test_spending_tool_schema_rejects_invalid_financial_inputs(
    arguments: dict[str, object],
) -> None:
    from vestry.orchestrator.tool_contract import ToolDef
    from vestry.orchestrator.tool_invocation import (
        ToolInvocationResolutionError,
        validate_tool_arguments,
    )
    from vestry.orchestrator.tools.spec import _QUANT_TOOLS

    schema = next(
        tool["parameters"]
        for tool in _QUANT_TOOLS
        if tool["name"] == "quant_simulate_spending"
    )
    tool_def = ToolDef(
        name="quant_simulate_spending",
        input_schema=schema,
        handler=None,
    )

    with pytest.raises(ToolInvocationResolutionError):
        validate_tool_arguments(tool_def, arguments)


def test_formula_schema_accepts_ref_only_inputs_and_requires_typed_constants() -> None:
    from vestry.orchestrator.tool_contract import ToolDef
    from vestry.orchestrator.tool_invocation import (
        ToolInvocationResolutionError,
        validate_tool_arguments,
    )
    from vestry.orchestrator.tools.spec import _QUANT_TOOLS

    schema = next(
        tool["parameters"]
        for tool in _QUANT_TOOLS
        if tool["name"] == "quant_eval_formula"
    )
    tool_def = ToolDef(
        name="quant_eval_formula",
        input_schema=schema,
        handler=None,
    )

    validated = validate_tool_arguments(
        tool_def,
        {
            "formulas": [{"formula": "housing - rent"}],
            "extra_context": {
                "housing": {"evidence_ref": "v1"},
                "rent": {"evidence_ref": "v2"},
            },
        },
    )
    assert validated["extra_context"] == {
        "housing": {"evidence_ref": "v1"},
        "rent": {"evidence_ref": "v2"},
    }

    with pytest.raises(ToolInvocationResolutionError):
        validate_tool_arguments(
            tool_def,
            {
                "formulas": [{"formula": "amount / divisor"}],
                "extra_context": {
                    "amount": {"evidence_ref": "v1"},
                    "divisor": {"value": 12},
                },
            },
        )


def test_runway_contract_exposes_only_supported_inputs() -> None:
    import inspect

    from vestry.agents.quant.engines.cashflow import CashFlowEngine
    from vestry.orchestrator.tools.spec import _CASHFLOW_TOOLS

    tool = next(
        item for item in _CASHFLOW_TOOLS if item["name"] == "cashflow_project_runway"
    )

    assert "scenarios" not in tool["parameters"]["properties"]
    assert "Cashflower" not in tool["description"]
    assert "scenarios" not in inspect.signature(CashFlowEngine.project_runway).parameters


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
                "transaction_count": 2,
            },
            {
                "period": "2026-02",
                "income": 10_000.0,
                "expense": 6_800.0,
                "net": 3_200.0,
                "transaction_count": 2,
            },
        ]

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: date | None = None,
    ):
        _ = as_of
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


class _InstallmentBalanceRepo(_StubSqlRepo):
    async def get_reporting_currency(self) -> str:
        return "HKD"

    async def get_net_worth(
        self,
        avg_monthly_expense: float | None = None,
        *,
        as_of: date | None = None,
    ):
        _ = (avg_monthly_expense, as_of)
        return {
            "net_worth": 95_000.0,
            "total_assets": 120_000.0,
            "total_liabilities": 25_000.0,
            "reporting_currency": "HKD",
            "assets_breakdown": [],
            "financial_structure": {
                "operational_net_worth": 103_000.0,
                "liquidity_coverage": {
                    "state": "unavailable",
                    "months": None,
                    "liquid_assets": 40_000.0,
                    "average_monthly_expense": None,
                    "reason": "missing_expense_baseline",
                },
                "debt_quality_score": 0.0,
                "mortgage_debt": 0.0,
                "other_debt": 25_000.0,
                "installment_commitments": 8_000.0,
                "liquid_assets": 40_000.0,
                "diagnosis_tags": [],
            },
        }


@pytest.mark.asyncio
async def test_balance_default_includes_aggregate_financial_structure() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    result = await build_quant_handlers(
        SimpleNamespace(sql_repo=_InstallmentBalanceRepo())
    )["quant_get_balance"]({})
    result = _materialize("quant_get_balance", result)

    assert result["balance"]["financial_structure"][
        "installment_commitments"
    ] == 8_000.0
    commitment = next(
        item for item in result["evidence"] if item["label"] == "Installment Commitments"
    )
    assert commitment["quantity"]["decimal_value"] == "8000.0"
    assert commitment["quantity"]["currency"] == "HKD"


@pytest.mark.asyncio
async def test_balance_as_of_is_executed_and_scoped_at_the_same_date() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _HistoricalBalanceRepo(_InstallmentBalanceRepo):
        received_as_of: date | None = None

        async def get_net_worth(
            self,
            avg_monthly_expense: float | None = None,
            *,
            as_of: date | None = None,
        ):
            self.received_as_of = as_of
            return await super().get_net_worth(
                avg_monthly_expense,
                as_of=as_of,
            )

    repo = _HistoricalBalanceRepo()
    result = await build_quant_handlers(SimpleNamespace(sql_repo=repo))[
        "quant_get_balance"
    ]({"as_of": "2026-07-31"})

    assert repo.received_as_of == date(2026, 7, 31)
    assert result["query_scope"]["as_of"] == "2026-07-31"
    assert result["query_scope"]["arguments"]["as_of"] == "2026-07-31"

    from vestry.orchestrator.tools.spec import _QUANT_TOOLS

    balance_schema = next(
        tool["parameters"]
        for tool in _QUANT_TOOLS
        if tool["name"] == "quant_get_balance"
    )
    assert "as_of" in balance_schema["required"]


@pytest.mark.asyncio
async def test_unknown_liquidity_keeps_balance_and_account_evidence_available():
    from vestry.orchestrator.tool_result_store import project_model_output
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class Repo(_InstallmentBalanceRepo):
        async def get_net_worth(self, **kwargs):
            value = await super().get_net_worth(**kwargs)
            value["financial_structure"]["liquid_assets"] = None
            value["financial_structure"]["liquidity_coverage"].update(
                liquid_assets=None, reason="unclassified_account_liquidity"
            )
            value["assets_breakdown"] = [
                {
                    "account_id": "cash-1",
                    "name": "Time deposit",
                    "value": 40000,
                    "allocation": 1 / 3,
                    "is_liquid": True,
                },
                {
                    "account_id": "cash-2",
                    "name": "Cash",
                    "value": 80000,
                    "allocation": 2 / 3,
                    "is_liquid": None,
                },
            ]
            return value

    result = await build_quant_handlers(SimpleNamespace(sql_repo=Repo()))[
        "quant_get_balance"
    ]({"as_of": "2026-09-14", "include_breakdown": True})
    assert result["availability"] == "partial"
    assert result["balance"]["net_worth"] == 95000
    assert result["balance"]["liquid_assets"] is None
    result = _materialize("quant_get_balance", result)
    projected = project_model_output(result, "evidence_only")
    evidence = projected["evidence"]
    assert not any(item["locator"] == "balance.liquid_assets" for item in evidence)
    rows = [
        item
        for item in evidence
        if item["locator"].startswith("balance.assets_breakdown.")
    ]
    assert [row["metadata"]["account_id"] for row in rows] == ["cash-1", "cash-2"]
    assert [row["metadata"]["is_liquid"] for row in rows] == [True, None]
    assert [row["quantity"]["entity_scope"] for row in rows] == [
        "account:cash-1",
        "account:cash-2",
    ]


@pytest.mark.asyncio
async def test_runway_tool_preserves_unknown_liquidity_and_partial_contract():
    from vestry.agents.quant import tools as qt
    from vestry.agents.quant.engines.cashflow import CashFlowEngine
    from vestry.orchestrator.tools.handlers.financial import (
        FinancialToolContext,
        contractualize_financial_tool_result,
    )

    class Repo(_StubSqlRepo):
        async def get_net_worth(self, **kwargs):
            value = await super().get_net_worth(**kwargs)
            value["financial_structure"]["liquid_assets"] = None
            return value

    agent = SimpleNamespace(sql_repo=Repo(), cashflow_engine=CashFlowEngine())
    result = await qt.cashflow_project_runway_impl(
        agent, as_of="2026-09-14", reporting_currency="USD"
    )
    contracted = contractualize_financial_tool_result(
        tool_name="cashflow_project_runway",
        arguments={"as_of": "2026-09-14", "reporting_currency": "USD"},
        result=result,
        context=FinancialToolContext(
            ledger_id="ledger-quant-test",
            as_of="2026-09-14",
            timezone="Asia/Hong_Kong",
            reporting_currency="USD",
        ),
    )
    assert contracted["availability"] == "partial"
    assert contracted["status"] == "UNAVAILABLE"
    assert contracted["base_scenario_state"] == "unavailable"
    assert contracted["input_snapshot"]["liquid_assets"]["value"] is None
    with pytest.raises(ValueError, match="Classify account liquidity"):
        await qt.cashflow_bankruptcy_prob_impl(agent)
    with pytest.raises(ValueError, match="Classify account liquidity"):
        await qt.risk_analyze_drawdown_impl(
            agent,
            as_of="2026-09-14",
            reporting_currency="USD",
            portfolio_holdings={"SPY": 1.0},
        )


class _StubCashflowEngine:
    def __init__(self) -> None:
        self.last_kwargs: dict | None = None

    def project_runway(self, **kwargs):
        self.last_kwargs = kwargs
        from vestry.agents.quant.engines.models import RunwayProjection

        return RunwayProjection(
            base_scenario_months=12.0,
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

    out = await qt.cashflow_project_runway_impl(
        agent,
        as_of="2026-08-14",
        reporting_currency="USD",
    )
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

    out = await qt.scoring_burn_stats_impl(
        agent,
        as_of="2026-08-14",
        reporting_currency="USD",
        months=6,
    )
    assert se.series == [0.0, 0.0]  # max(-net, 0) for net positive months
    assert out["mean"] == 1.0
    assert out["reporting_currency"] == "USD"


@pytest.mark.asyncio
async def test_quant_get_budget_diagnostics_impl_returns_fit_metrics(
    monkeypatch,
) -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _BudgetRepo(_StubSqlRepo):
        async def get_reporting_currency(self) -> str:
            return "HKD"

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
                    "percentage_state": "available",
                    "percentage_unavailable_reason": None,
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
async def test_expense_tool_compares_calendar_month_to_aligned_trailing_average(
) -> None:
    from vestry.agents.quant.tools import quant_get_expenses_impl

    class _ExpenseRepo:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def get_expenses_by_period(self, **kwargs):
            self.calls.append(kwargs)
            window = (kwargs.get("start_date"), kwargs.get("end_date"))
            rows_by_window = {
                (None, None): ("2026-09-01", "2026-09-10", 450, 300, 150),
                ("2026-08-01", "2026-08-10"): (
                    "2026-08-01",
                    "2026-08-10",
                    300,
                    200,
                    100,
                ),
                ("2026-07-01", "2026-07-10"): (
                    "2026-07-01",
                    "2026-07-10",
                    210,
                    100,
                    110,
                ),
                ("2026-06-01", "2026-06-10"): (
                    "2026-06-01",
                    "2026-06-10",
                    210,
                    90,
                    120,
                ),
            }
            start, end, total, dining, social = rows_by_window[window]
            return {
                "currency": "HKD",
                "period": kwargs.get("period", "custom"),
                "start_date": start,
                "end_date": end,
                "total_expense": total,
                "categories": [
                    {
                        "category_id": "dining",
                        "name": "Dining",
                        "path": "Dining",
                        "amount": dining,
                        "percentage": round(dining / total * 100, 2),
                    },
                    {
                        "category_id": "social",
                        "name": "Social",
                        "path": "Social",
                        "amount": social,
                        "percentage": round(social / total * 100, 2),
                    },
                ],
            }

    repo = _ExpenseRepo()
    out = await quant_get_expenses_impl(
        SimpleNamespace(sql_repo=repo),
        period="this_month",
        compare_to="calendar_month",
        trailing_months=3,
        top_n=1,
    )

    assert [
        (call["start_date"], call["end_date"]) for call in repo.calls
    ] == [
        (None, None),
        ("2026-08-01", "2026-08-10"),
        ("2026-07-01", "2026-07-10"),
        ("2026-06-01", "2026-06-10"),
    ]
    comparison = out["expense_breakdown"]["comparison"]
    assert comparison["alignment"] == "calendar_month_to_date"
    assert comparison["trailing_months"] == 3
    assert comparison["trailing_average"] == 240.0
    assert comparison["change_from_trailing_average"] == 210.0
    assert comparison["change_from_trailing_average_pct"] == 87.5
    assert comparison["current_period_state"] == "partial"
    assert [row["category_id"] for row in comparison["categories"]] == ["dining"]
    dining = comparison["categories"][0]
    assert dining["current_amount"] == 300.0
    assert dining["previous_amount"] == 200.0
    assert dining["change_amount"] == 100.0
    assert dining["change_pct"] == 50.0
    assert dining["trailing_average"] == 130.0
    assert dining["change_from_trailing_average"] == 170.0
    assert dining["change_from_trailing_average_pct"] == 130.77
    assert [row["amount"] for row in dining["trailing_periods"]] == [
        200.0,
        100.0,
        90.0,
    ]


@pytest.mark.asyncio
async def test_balance_tool_marks_point_in_time_claim_limit() -> None:
    from vestry.orchestrator.tools.handlers.financial import (
        contractualize_financial_tool_result,
        resolve_financial_tool_context,
    )

    agent = SimpleNamespace(sql_repo=_StubSqlRepo())
    context = await resolve_financial_tool_context(agent, as_of="2026-08-14")
    out = contractualize_financial_tool_result(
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
        context=context,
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
    out = _materialize("quant_get_cashflow", out)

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
async def test_cashflow_as_of_is_executed_and_scoped_at_the_same_date() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _HistoricalCashflowRepo(_StubSqlRepo):
        received_window = None

        async def get_monthly_cashflow(self, months: int = 6, *, window=None):
            self.received_window = window
            return await super().get_monthly_cashflow(months, window=window)

    repo = _HistoricalCashflowRepo()
    result = await build_quant_handlers(SimpleNamespace(sql_repo=repo))[
        "quant_get_cashflow"
    ]({"months": 2, "as_of": "2026-07-31"})

    assert repo.received_window.as_of == date(2026, 7, 31)
    assert result["cash_flow_window"]["as_of"] == "2026-07-31"
    assert result["query_scope"]["as_of"] == "2026-07-31"
    assert result["query_scope"]["arguments"]["as_of"] == "2026-07-31"

    from vestry.orchestrator.tools.spec import _QUANT_TOOLS

    cashflow_schema = next(
        tool["parameters"]
        for tool in _QUANT_TOOLS
        if tool["name"] == "quant_get_cashflow"
    )
    assert "as_of" in cashflow_schema["required"]


@pytest.mark.asyncio
async def test_spending_simulation_handler_publishes_currency_evidence() -> None:
    """The real nested simulation result must survive the Chat tool boundary."""
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _SimulationAgent:
        sql_repo = _StubSqlRepo()

        async def simulate_spending_plan(self, **_arguments):
            from vestry.agents.quant.engines.models import (
                RunwayState,
                SpendingRiskAssessment,
            )

            risk_assessment = SpendingRiskAssessment(
                expense_amount=1_050.0,
                expense_currency="USD",
                liquid_assets_pre=200_000.0,
                liquid_assets_post=198_950.0,
                emergency_coverage_pre_months=31.25,
                emergency_coverage_post_months=31.09,
                emergency_coverage_pre_state=RunwayState.FINITE,
                emergency_coverage_post_state=RunwayState.FINITE,
                net_burn_runway_pre_months=None,
                net_burn_runway_post_months=None,
                net_burn_runway_pre_state=RunwayState.NOT_DEPLETING,
                net_burn_runway_post_state=RunwayState.NOT_DEPLETING,
                recovery_months_to_restore_spend=0.28,
                status="Warning",
                concentration_ratio=0.005,
                concentration_risk_level="Low",
                opportunity_cost_10yr=2_064.0,
                opportunity_cost_ratio=1.97,
                liquidity_coverage_pre=31.25,
                liquidity_coverage_post=31.09,
                emergency_fund_status="Healthy",
                net_worth=200_000.0,
                recommendation="Caution",
            )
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
                    "emergency_coverage_pre_state": "finite",
                    "emergency_coverage_post_state": "finite",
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
                "risk_assessment": risk_assessment.model_dump(mode="json"),
            }
            return SimpleNamespace(
                model_dump=lambda **_kwargs: report,
            )

    out = await build_quant_handlers(_SimulationAgent())[
        "quant_simulate_spending"
    ]({"expense_amount": 1_000.0, "expense_currency": "USD"})
    out = _materialize("quant_simulate_spending", out)

    assert out["reporting_currency"] == "USD"
    assert out["query_scope"]["reporting_currency"] == "USD"
    assert out["report"]["risk_assessment"]["emergency_coverage_pre_state"] == "finite"
    assert out["report"]["risk_assessment"]["emergency_coverage_post_state"] == "finite"
    assert out["report"]["risk_assessment"]["net_burn_runway_pre_state"] == (
        "not_depleting"
    )
    assert out["report"]["risk_assessment"]["recommendation"] == "Caution"
    evidence_by_label = {item["label"]: item for item in out["evidence"]}
    assert evidence_by_label["Avg Monthly Income"]["quantity"]["currency"] == "USD"
    assert evidence_by_label["Proposed Spend (USD 1,000)"]["quantity"][
        "currency"
    ] == "USD"


@pytest.mark.asyncio
async def test_drawdown_impl_matches_quant_agent_use_sql_contract() -> None:
    import inspect

    from vestry.agents.quant.agent import QuantAgent
    from vestry.agents.quant.tools import quant_analyze_drawdown_impl

    assert "use_sql" in inspect.signature(
        QuantAgent.analyze_historical_drawdown
    ).parameters

    class _Agent:
        sql_repo = _StubSqlRepo()

        def __init__(self) -> None:
            self.call: dict[str, object] | None = None

        async def analyze_historical_drawdown(
            self,
            *,
            scenario: str,
            use_sql: bool,
        ) -> dict[str, object]:
            self.call = {"scenario": scenario, "use_sql": use_sql}
            return {"scenario_id": scenario}

    agent = _Agent()
    result = await quant_analyze_drawdown_impl(
        agent,
        scenario="2008_gfc",
        use_sql=True,
    )

    assert agent.call == {"scenario": "2008_gfc", "use_sql": True}
    assert result["scenario_id"] == "2008_gfc"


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
    out = _materialize("quant_get_cashflow", out)

    assert out["health"]["status"] == "empty"
    assert out["availability"] == "empty"
    assert (
        out["summary_text"]
        == "No ledger records were available for this analysis."
    )
    assert [item["label"] for item in out["evidence"]] == ["Data availability"]
    assert out["evidence"][0]["display_value"] == "Empty"
    assert out["evidence"][0]["quantity"] is None


@pytest.mark.asyncio
async def test_missing_account_snapshot_returns_normalized_empty_envelope() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    out = await build_quant_handlers(
        SimpleNamespace(sql_repo=_StubSqlRepo())
    )["quant_account_snapshot"]({})
    out = _materialize("quant_account_snapshot", out)

    assert out["availability"] == "empty"
    assert out["health"]["status"] == "empty"
    assert out["health"]["user_action_required"] == "select_account"
    assert out["query_scope"]["tool_name"] == "quant_account_snapshot"
    assert out["account"] is None
    assert [item["label"] for item in out["evidence"]] == ["Data availability"]
    assert out["evidence"][0]["quantity"] is None


@pytest.mark.asyncio
async def test_zero_filled_cashflow_without_transactions_is_empty() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _ZeroFilledRepo(_StubSqlRepo):
        async def get_monthly_cashflow(self, months: int = 6, *, window=None):
            periods = window.periods if window is not None else ("2026-05",)
            return [
                {
                    "period": period,
                    "income": 0.0,
                    "expense": 0.0,
                    "net": 0.0,
                    "is_partial": False,
                    "transaction_count": 0,
                }
                for period in periods
            ]

        async def get_reporting_currency(self) -> str:
            return "HKD"

    result = await build_quant_handlers(
        SimpleNamespace(sql_repo=_ZeroFilledRepo())
    )["quant_get_cashflow"]({"months": 3})
    result = _materialize("quant_get_cashflow", result)

    assert result["availability"] == "empty"
    assert result["health"]["status"] == "empty"
    assert [item["label"] for item in result["evidence"]] == ["Data availability"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "total_key", "list_key"),
    [
        ("quant_get_expenses", "total_expense", "categories"),
        ("quant_get_income", "total_income", "sources"),
    ],
)
async def test_empty_flow_breakdown_has_typed_empty_availability(
    tool_name: str,
    total_key: str,
    list_key: str,
) -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _EmptyFlowRepo(_StubSqlRepo):
        async def get_reporting_currency(self) -> str:
            return "HKD"

        @staticmethod
        def _result() -> dict[str, object]:
            return {
                "period": "2026-07-01 to 2026-07-31",
                "start_date": "2026-07-01",
                "end_date": "2026-07-31",
                total_key: 0.0,
                list_key: [],
                "currency": "HKD",
                "source_transaction_count": 0,
                "matched_transaction_count": 0,
                "filters": {
                    "categories": None,
                    "exclude_categories": None,
                    "min_amount": None,
                    "max_amount": None,
                    "group_by": "category",
                    "sort_by": "amount",
                    "category_match": "exact",
                    "category_view": "full_path",
                    "exclude_from_ei": True,
                },
            }

        async def get_expenses_by_period(self, **_arguments):
            return self._result()

        async def get_income_by_period(self, **_arguments):
            return self._result()

    result = await build_quant_handlers(
        SimpleNamespace(sql_repo=_EmptyFlowRepo())
    )[tool_name]({})
    result = _materialize(tool_name, result)

    assert result["availability"] == "empty"
    assert result["health"]["status"] == "empty"
    assert [item["label"] for item in result["evidence"]] == ["Data availability"]
