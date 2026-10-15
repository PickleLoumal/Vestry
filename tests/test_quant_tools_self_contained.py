"""Unit tests for ledger-backed auto-resolution in quant tool impls."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest


def _materialize(tool_name: str, payload: dict) -> dict:
    from vestry.application.services.quant_tool_contract import (
        validate_quant_materialized_tool_result,
    )
    from vestry.orchestrator.tools.evidence import _attach_evidence

    return validate_quant_materialized_tool_result(
        tool_name,
        _attach_evidence(tool_name, payload),
    )


def test_quant_balance_contract_rejects_arbitrary_nested_payload() -> None:
    from pydantic import ValidationError

    from vestry.application.services.financial_tool_contract import (
        make_financial_query_scope,
    )
    from vestry.application.services.quant_tool_contract import (
        quant_tool_materialized_output_schema,
        quant_tool_output_schema,
        validate_quant_tool_result,
    )

    scope = make_financial_query_scope(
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
                "health": {
                    "status": "healthy",
                    "available_sources": ["ledger_sql"],
                },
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

    for tool_name in (
        "quant_deep_scan",
        "quant_get_balance",
        "quant_get_expenses",
        "quant_get_income",
        "quant_get_cashflow",
        "quant_account_snapshot",
    ):
        producer_schema = quant_tool_output_schema(tool_name)
        assert (
            not {"evidence", "summary", "tool_name"}
            & producer_schema["properties"].keys()
        )
        materialized_schema = quant_tool_materialized_output_schema(tool_name)
        assert {"evidence", "summary", "tool_name"} <= set(
            materialized_schema["required"]
        )
        assert materialized_schema["properties"]["tool_name"]["const"] == tool_name

    deep_scan_schema = quant_tool_output_schema("quant_deep_scan")
    assert "metric_summary" in deep_scan_schema["required"]
    assert "metric_summary" in deep_scan_schema["properties"]


def test_quant_balance_contract_accepts_installment_commitments() -> None:
    from pydantic import ValidationError

    from vestry.application.services.financial_tool_contract import (
        make_financial_query_scope,
    )
    from vestry.application.services.quant_tool_contract import (
        validate_quant_materialized_tool_result,
        validate_quant_tool_result,
    )
    from vestry.orchestrator.tools.evidence import _attach_evidence

    scope = make_financial_query_scope(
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
            "health": {
                "status": "healthy",
                "available_sources": ["ledger_sql"],
            },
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
        result["balance"]["financial_structure"]["installment_commitments"] == 8_000.0
    )
    attached = _attach_evidence("quant_get_balance", result)
    materialized = validate_quant_materialized_tool_result(
        "quant_get_balance",
        attached,
    )
    assert materialized["tool_name"] == "quant_get_balance"
    assert materialized["summary"] == "Checking balance"
    evidence = materialized["evidence"]
    commitment = next(
        item
        for item in evidence
        if item["label"] == "Outstanding installments (all due dates)"
    )
    assert commitment["locator"] == (
        "balance.financial_structure.installment_commitments"
    )

    with pytest.raises(ValidationError):
        validate_quant_tool_result("quant_get_balance", attached)

    with pytest.raises(ValidationError):
        validate_quant_materialized_tool_result(
            "quant_get_balance",
            {**attached, "summary": ""},
        )

    with pytest.raises(ValidationError):
        validate_quant_materialized_tool_result(
            "quant_get_balance",
            {**attached, "tool_name": "quant_get_income"},
        )


def test_quant_balance_contract_rejects_negative_installment_commitments() -> None:
    from pydantic import ValidationError

    from vestry.application.services.financial_tool_contract import (
        make_financial_query_scope,
    )
    from vestry.application.services.quant_tool_contract import (
        validate_quant_tool_result,
    )

    scope = make_financial_query_scope(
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
                "health": {
                    "status": "healthy",
                    "available_sources": ["ledger_sql"],
                },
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

    from vestry.application.services.financial_tool_contract import (
        make_financial_query_scope,
    )
    from vestry.application.services.quant_tool_contract import (
        validate_quant_tool_result,
    )

    scope = make_financial_query_scope(
        ledger_id="ledger-currency-mismatch",
        tool_name="quant_get_balance",
        as_of="2026-08-13",
        timezone="Asia/Hong_Kong",
        reporting_currency="USD",
        arguments={"as_of": "2026-08-13"},
    )

    with pytest.raises(ValidationError, match="currency mismatch"):
        validate_quant_tool_result(
            "quant_get_balance",
            {
                "availability": "available",
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "summary_text": "Balance retrieved.",
                "reporting_currency": "USD",
                "health": {
                    "status": "healthy",
                    "available_sources": ["ledger_sql"],
                },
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


class _StubSqlRepo:
    def __init__(self, ledger_id: str = "ledger-quant-test") -> None:
        self.cashflow_calls: list[int] = []
        self.ledger_id = ledger_id

    async def resolved_ledger_id(self) -> str:
        return self.ledger_id

    async def get_reporting_currency(self) -> str:
        return "USD"

    async def get_monthly_estimate(self, *, as_of: date):
        del as_of
        return None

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
                "is_partial": False,
                "transaction_count": 2,
            },
            {
                "period": "2026-02",
                "income": 10_000.0,
                "expense": 6_800.0,
                "net": 3_200.0,
                "is_partial": False,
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
                "liquidity_coverage": {
                    "state": "unavailable",
                    "months": None,
                    "liquid_assets": 40_000.0,
                    "average_monthly_expense": None,
                    "reason": "missing_expense_baseline",
                },
                "mortgage_debt": 0.0,
                "other_debt": 25_000.0,
                "installment_commitments": 8_000.0,
                "liquid_assets": 40_000.0,
            },
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("covered", [True, False])
async def test_balance_position_coverage_survives_handler_and_materialization(
    covered: bool,
) -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    coverage = {
        "availability": "available" if covered else "unavailable",
        "reason": None if covered else "installment_history_incomplete",
        "as_of": "2026-10-13",
        "covered_from": date(2026, 1, 1),
        "missing_account_ids": [],
        "missing_installment_ids": [] if covered else ["plan-with-missing-history"],
    }

    class Repo(_InstallmentBalanceRepo):
        async def get_net_worth(self, *args, **kwargs):
            result = await super().get_net_worth(*args, **kwargs)
            result["coverage"] = coverage
            if not covered:
                for field in ("total_assets", "total_liabilities", "net_worth"):
                    result[field] = None
            return result

    result = await build_quant_handlers(SimpleNamespace(sql_repo=Repo()))[
        "quant_get_balance"
    ]({"as_of": "2026-10-13"})
    materialized = _materialize("quant_get_balance", result)
    assert materialized["balance"]["coverage"] == {
        **coverage,
        "covered_from": "2026-01-01",
    }
    assert (materialized["balance"]["net_worth"] is not None) == covered


@pytest.mark.asyncio
async def test_balance_default_includes_aggregate_financial_structure() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    result = await build_quant_handlers(
        SimpleNamespace(sql_repo=_InstallmentBalanceRepo())
    )["quant_get_balance"]({})
    result = _materialize("quant_get_balance", result)

    assert (
        result["balance"]["financial_structure"]["installment_commitments"] == 8_000.0
    )
    commitment = next(
        item
        for item in result["evidence"]
        if item["label"] == "Outstanding installments (all due dates)"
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
                    "source_transaction_count": 2,
                    "matched_transaction_count": 2,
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
                "source_transaction_count": 2,
                "matched_transaction_count": 2,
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
        as_of="2026-04-30",
        period="last_2_complete_months",
        compare_to="prev_period",
        top_n=1,
    )

    assert len(repo.calls) == 2
    assert repo.calls[0]["as_of"] == date(2026, 4, 30)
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
async def test_expense_tool_compares_calendar_month_to_aligned_trailing_average() -> (
    None
):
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
                "period": "this_month" if window == (None, None) else "custom",
                "start_date": start,
                "end_date": end,
                "total_expense": total,
                "source_transaction_count": 2,
                "matched_transaction_count": 2,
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
        as_of="2026-09-10",
        period="this_month",
        compare_to="calendar_month",
        trailing_months=3,
        top_n=1,
    )

    assert [(call["start_date"], call["end_date"]) for call in repo.calls] == [
        (None, None),
        ("2026-08-01", "2026-08-10"),
        ("2026-07-01", "2026-07-10"),
        ("2026-06-01", "2026-06-10"),
    ]
    assert all(call["as_of"] == date(2026, 9, 10) for call in repo.calls)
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
    assert dining["change_from_trailing_average_pct"] == Decimal(170) / 130 * 100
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
            "health": {
                "status": "healthy",
                "available_sources": ["ledger_sql"],
            },
            "balance": {
                "currency": "USD",
                "net_worth": 500_000.0,
                "total_assets": 600_000.0,
                "total_liabilities": 100_000.0,
                "liquid_assets": 200_000.0,
            },
        },
        context=context,
    )

    assert out["claim_constraints"] == [
        "Balance fields are point-in-time observations.",
        (
            "Do not claim net-worth growth, decline, or income conversion into net "
            "worth unless another dated net-worth observation with the same scope "
            "is available."
        ),
        (
            "Installment commitments cover all outstanding installments, "
            "not amounts due in a particular payment window."
        ),
        (
            "Cash assets aggregate asset accounts classified as cash; "
            "this is not an inventory of physical notes and coins."
        ),
        (
            "Liquid assets is a ledger-classification total: cash, marketable and "
            "unclassified positive asset balances; restricted/illiquid assets and "
            "credit-card overpayment balances are excluded. Withdrawal access for "
            "unclassified balances is unknown. Coverage using this total is "
            "conditional, not proof "
            "that obligations can be paid. Account names do not establish access."
        ),
    ]


@pytest.mark.asyncio
async def test_cashflow_tool_publishes_monthly_and_window_net_evidence() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    out = await build_quant_handlers(SimpleNamespace(sql_repo=_StubSqlRepo()))[
        "quant_get_cashflow"
    ]({"months": 2})
    out = _materialize("quant_get_cashflow", out)

    assert out["cash_flow_summary"] == {
        "income_total": "20000.0",
        "expense_total": "12800.0",
        "net_total": "7200.0",
        "month_count": 2,
        "monthly_average": {"income": "10000.0", "expense": "6400.0", "net": "3600.0"},
    }
    evidence_by_label = {item["label"]: item for item in out["evidence"]}
    average = evidence_by_label["Average Monthly Expense"]
    assert average["quantity"]["per_unit"] == "month"
    assert average["quantity"]["decimal_value"] == "6400.0"
    assert average["derivation"]["expression"] == "x0 / x1"
    assert (
        evidence_by_label["Monthly Net Cash Flow: 2026-01"]["display_value"]
        == "4,000.00 USD"
    )
    assert evidence_by_label["Cash Flow Window Net"]["display_value"] == (
        "7,200.00 USD"
    )


@pytest.mark.asyncio
async def test_onboarding_estimates_are_citable_without_becoming_recorded_cashflow():
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class Repo(_StubSqlRepo):
        async def get_monthly_estimate(self, *, as_of: date):
            assert as_of == date(2026, 10, 4)
            return {
                "source": "user_estimate",
                "currency": "HKD",
                "confirmed_at": "2026-10-04T09:00:00+00:00",
                "income_stability": "somewhat_variable",
                "income": Decimal("42000.50"),
                "expense": Decimal("28000.25"),
                "net": Decimal("14000.25"),
            }

        async def get_monthly_cashflow(self, **kwargs):
            del kwargs
            return []

    output = await build_quant_handlers(SimpleNamespace(sql_repo=Repo()))[
        "quant_get_cashflow"
    ]({"as_of": "2026-10-04"})
    result = _materialize("quant_get_cashflow", output)
    assert Decimal(str(result["cash_flow_summary"]["income_total"])) == 0
    assert result["cash_flow_summary"]["monthly_average"] is None
    assert result["monthly_estimate"]["currency"] == "HKD"
    estimates = [item for item in result["evidence"] if "(onboarding)" in item["label"]]
    assert len(estimates) == 3
    assert [item["display_value"] for item in estimates] == [
        "42,000.50 HKD/month",
        "28,000.25 HKD/month",
        "14,000.25 HKD/month",
    ]
    assert all(item["metadata"]["basis"] == "user_estimate" for item in estimates)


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
async def test_cashflow_explicit_dates_preserve_clipped_months_and_source_scope() -> (
    None
):
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class Repo(_StubSqlRepo):
        async def get_monthly_cashflow(self, months=6, *, window=None):
            del months
            self.window = window
            return [
                {
                    "period": period,
                    "income": "100",
                    "expense": "40",
                    "net": "60",
                    "is_partial": window.is_partial(period),
                    "transaction_count": 2,
                }
                for period in window.periods
            ]

    repo = Repo()
    output = await build_quant_handlers(SimpleNamespace(sql_repo=repo))[
        "quant_get_cashflow"
    ]({"as_of": "2026-09-30", "start_date": "2026-07-15", "end_date": "2026-09-12"})
    output = _materialize("quant_get_cashflow", output)
    assert repo.window.start_date == date(2026, 7, 15)
    assert repo.window.end_date == date(2026, 9, 12)
    assert output["cash_flow_window"]["partial_periods"] == ["2026-09", "2026-07"]
    assert output["query_scope"]["start_date"] == "2026-07-15"
    assert output["query_scope"]["end_date"] == "2026-09-12"
    assert output["cash_flow_summary"]["net_total"] == "180"


@pytest.mark.parametrize(
    "start,end",
    [
        (None, date(2026, 9, 30)),
        (date(2026, 9, 1), None),
        (date(2026, 9, 30), date(2026, 9, 1)),
        (date(2026, 9, 1), date(2026, 10, 1)),
    ],
)
def test_cashflow_rejects_incomplete_or_out_of_cutoff_dates(start, end) -> None:
    from vestry.ledger.cashflow_windows import CashFlowWindow

    with pytest.raises(ValueError):
        CashFlowWindow.resolve(
            mode="trailing_months",
            months=3,
            as_of=date(2026, 9, 30),
            start_date=start,
            end_date=end,
        )


@pytest.mark.asyncio
async def test_empty_cashflow_emits_availability_without_zero_facts() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _EmptyRepo(_StubSqlRepo):
        async def get_monthly_cashflow(self, months: int = 6, *, window=None):
            del months, window
            return []

        async def get_reporting_currency(self) -> str:
            return "HKD"

    out = await build_quant_handlers(SimpleNamespace(sql_repo=_EmptyRepo()))[
        "quant_get_cashflow"
    ]({"months": 3})
    out = _materialize("quant_get_cashflow", out)

    assert out["health"]["status"] == "empty"
    assert out["availability"] == "empty"
    assert "query succeeded with no recorded activity" in out["summary_text"]
    assert [item["label"] for item in out["evidence"]] == ["Data availability"]
    assert out["evidence"][0]["display_value"] == "Empty"
    assert out["evidence"][0]["quantity"] is None


@pytest.mark.asyncio
async def test_missing_account_snapshot_returns_normalized_empty_envelope() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    out = await build_quant_handlers(SimpleNamespace(sql_repo=_StubSqlRepo()))[
        "quant_account_snapshot"
    ]({})
    out = _materialize("quant_account_snapshot", out)

    assert out["availability"] == "empty"
    assert out["health"]["status"] == "empty"
    assert out["health"]["user_action_required"] == "select_account"
    assert out["query_scope"]["tool_name"] == "quant_account_snapshot"
    assert out["account"] is None
    assert [item["label"] for item in out["evidence"]] == ["Data availability"]
    assert out["evidence"][0]["quantity"] is None


@pytest.mark.asyncio
async def test_zero_filled_cashflow_is_available_recorded_activity() -> None:
    from vestry.orchestrator.tools.handlers.quant import build_quant_handlers

    class _ZeroFilledRepo(_StubSqlRepo):
        async def get_monthly_cashflow(self, months: int = 6, *, window=None):
            del months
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

    result = await build_quant_handlers(SimpleNamespace(sql_repo=_ZeroFilledRepo()))[
        "quant_get_cashflow"
    ]({"months": 3})
    result = _materialize("quant_get_cashflow", result)

    assert result["availability"] == "available"
    assert result["health"]["status"] == "healthy"
    assert result["health"]["user_action_required"] is None
    quantities = [item for item in result["evidence"] if item["quantity"] is not None]
    amounts = [
        item for item in quantities if item["quantity"]["dimension"] == "currency"
    ]
    assert len(amounts) == 15  # Three months, window totals and monthly averages.
    assert all(Decimal(item["quantity"]["decimal_value"]) == 0 for item in amounts)
    months = next(
        item
        for item in quantities
        if item["locator"] == "cash_flow_summary.month_count"
    )
    assert months["quantity"]["decimal_value"] == "3"
    assert months["quantity"]["canonical_unit"] == "month"
    assert all("Runway" not in item["label"] for item in result["evidence"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "total_key", "list_key"),
    [
        ("quant_get_expenses", "total_expense", "categories"),
        ("quant_get_income", "total_income", "sources"),
    ],
)
async def test_empty_flow_breakdown_preserves_available_recorded_zero(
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
                    "respect_ei_exclusion": True,
                },
            }

        async def get_expenses_by_period(self, **_arguments):
            return self._result()

        async def get_income_by_period(self, **_arguments):
            return self._result()

    result = await build_quant_handlers(SimpleNamespace(sql_repo=_EmptyFlowRepo()))[
        tool_name
    ]({"as_of": "2026-07-31"})
    result = _materialize(tool_name, result)

    assert result["availability"] == "available"
    assert result["health"]["status"] == "healthy"
    assert result["health"]["user_action_required"] is None
    totals = [item for item in result["evidence"] if item["quantity"] is not None]
    assert len(totals) == 1
    breakdown = (
        "expense_breakdown" if tool_name == "quant_get_expenses" else "income_breakdown"
    )
    assert totals[0]["locator"] == f"{breakdown}.{total_key}"
    assert totals[0]["quantity"]["decimal_value"] == "0.0"
    assert totals[0]["display_value"] == "0.00 HKD"

    # An unavailable source must not turn a placeholder zero into evidence.
    from vestry.agents.quant.evidence import extract_quant_evidence

    unavailable = {**result, "health": {"status": "unavailable"}}
    assert extract_quant_evidence(unavailable) == []
