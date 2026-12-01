from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tests.support.vql_database import relational_session
from vestry.agents.quant.balance_evidence import extract_balance_evidence
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.agents.quant.models import BurnRate, QuantMetrics, QuantReport
from vestry.application.services.financial_analysis import health
from vestry.application.services.ledger_evidence import extract_budget_history_evidence
from vestry.attribution.source_locator import resolve_source_locator_context
from vestry.domain.financial_metrics import RunwayMetric, RunwayState
from vestry.ledger.cashflow_windows import CashFlowWindow, CashFlowWindowMode
from vestry.runtime.contracts import ToolResultEvent


@pytest.mark.parametrize("kind", ["income", "expense"])
def test_requested_daily_series_keeps_every_returned_period(kind):
    list_key = "sources" if kind == "income" else "categories"
    payload = {
        f"{kind}_breakdown": {
            "currency": "HKD",
            "period": "2026-07-01_to_2026-07-31",
            "start_date": "2026-07-01",
            "end_date": "2026-07-31",
            f"total_{kind}": "31",
            "filters": {"group_by": "day"},
            list_key: [],
            "trend": [
                {"period": f"2026-07-{day:02}", "amount": "1"} for day in range(1, 32)
            ],
        }
    }
    observations = extract_quant_evidence(payload)
    by_locator = {item.locator: item for item in observations}
    for index in range(31):
        item = by_locator[f"{kind}_breakdown.trend.{index}.amount"]
        assert item.numeric_value == Decimal("1")
        assert item.temporal_scope == f"2026-07-{index + 1:02}"


@pytest.mark.parametrize("view", ["cashflow", "deep_scan"])
def test_requested_cashflow_window_keeps_its_oldest_month(view):
    series = [
        {
            "period": f"{2026 - index // 12}-{12 - index % 12:02}",
            "income": "2",
            "expense": "1",
            "net": "1",
            "transaction_count": 3,
        }
        for index in range(36)
    ]
    payload = {
        "reporting_currency": "HKD",
        **(
            {"report": {"metrics": {"cash_flow": series}, "meta": {"query_type": view}}}
            if view == "deep_scan"
            else {"cash_flow": series}
        ),
    }
    path = "report.metrics.cash_flow" if view == "deep_scan" else "cash_flow"
    by_locator = {item.locator: item for item in extract_quant_evidence(payload)}
    for index in range(36):
        assert by_locator[f"{path}.{index}.income"].numeric_value == Decimal("2")
        assert by_locator[f"{path}.{index}.expense"].numeric_value == Decimal("1")
        assert by_locator[f"{path}.{index}.net"].numeric_value == Decimal("1")
        assert by_locator[f"{path}.{index}.transaction_count"].numeric_value == 3
        assert {
            i.locator for i in by_locator[f"{path}.{index}.net"].derivation.inputs
        } == {f"{path}.{index}.income", f"{path}.{index}.expense"}


class _StubAgent:
    def __init__(self) -> None:
        self.arguments: dict | None = None

    async def perform_health(self, **arguments):
        self.arguments = arguments
        return QuantReport(
            metrics=QuantMetrics(
                burn_rate=BurnRate(
                    mean=12_000.0,
                    median=11_800.0,
                    std=500.0,
                    mad=0.0,
                ),
                survival_runway=RunwayMetric(
                    months=6.7,
                    state=RunwayState.FINITE,
                    monthly_net_burn=3_000.0,
                ),
                cash_flow=[],
                top_expenses=[
                    {
                        "category_id": "expense-food",
                        "root_category_id": "expense-food",
                        "name": "餐饮",
                        "path": "餐饮",
                        "amount": 8_500.0,
                        "currency": "HKD",
                        "category_view": "root",
                    }
                ],
                income_summary=[
                    {
                        "category_id": "income-salary",
                        "root_category_id": "income-salary",
                        "name": "工资",
                        "path": "工资",
                        "amount": 27_800.0,
                        "currency": "HKD",
                        "category_view": "root",
                    }
                ],
            ),
            meta={"transactions_analyzed": 12},
        )


@pytest.mark.asyncio
async def test_health_emits_one_canonical_report_and_scope() -> None:
    agent = _StubAgent()
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.COMPLETE_MONTHS,
        months=6,
        as_of=date(2026, 7, 31),
    )
    result = await health(agent=agent, window=window)
    assert agent.arguments == {"window": window}
    assert result["report"]["meta"]["query_type"] == "deep_scan"
    assert result["report"]["meta"]["cash_flow_months"] == 6
    runway = result["report"]["metrics"]["survival_runway"]
    assert runway["months"] == 6.7
    assert runway["state"] == "finite"
    assert runway["monthly_net_burn"] == "3000.0"
    assert "metric_summary" not in result


@pytest.mark.asyncio
async def test_health_returns_json_safe_tool_event_payload() -> None:
    result = await health(
        agent=_StubAgent(),
        window=CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=3,
            as_of=date(2026, 7, 31),
        ),
    )

    event = ToolResultEvent(
        run_id="run_quant_json",
        sequence=1,
        call_id="call_quant_json",
        tool_name="quant_deep_scan",
        status="success",
        outcome={
            "kind": "succeeded",
            "execution_state": "completed",
            "side_effect_state": "none",
            "response_action": "continue",
        },
        output=result,
    )

    assert event.model_dump(mode="json")["output"] == result


@pytest.mark.asyncio
async def test_quant_deep_scan_marks_missing_floor_inputs_partial() -> None:
    class _PartialAgent(_StubAgent):
        async def perform_health(self, **arguments):
            report = await super().perform_health(**arguments)
            report.meta["source_issues"] = ["resilience_floor_inputs"]
            return report

    result = await health(
        agent=_PartialAgent(),
        window=CashFlowWindow.resolve(
            mode=CashFlowWindowMode.COMPLETE_MONTHS,
            months=3,
            as_of=date(2026, 7, 31),
        ),
    )

    assert result["health"]["status"] == "partial"
    assert result["health"]["failed_sources"] == ["resilience_floor_inputs"]
    assert result["health"]["missing_data_types"] == ["resilience_floor"]


def test_budget_history_preserves_each_native_month_amount_and_posting_count():
    result = {
        "query_scope": {
            "ledger_id": "ledger",
            "start_date": "2026-05-01",
            "end_date": "2026-07-31",
            "reporting_currency": "HKD",
        },
        "items": [
            {
                "category_key": "expense-food",
                "category_id": "expense-food",
                "category": "餐饮",
                "month": month,
                "amount": Decimal(amount),
                "currency": "HKD",
                "source_posting_count": count,
            }
            for month, amount, count in (
                ("2026-05", "100.01", 2),
                ("2026-06", "0.00", 0),
                ("2026-07", "125.75", 1),
            )
        ],
    }
    observations = extract_budget_history_evidence(result)
    assert [item.locator for item in observations] == [
        f"items.{i}.{field}"
        for i in range(3)
        for field in ("amount", "source_posting_count")
    ]
    assert [item.numeric_value for item in observations] == [
        Decimal("100.01"),
        2,
        0,
        0,
        Decimal("125.75"),
        1,
    ]


def test_deep_scan_preserves_balance_fields_at_their_actual_snapshot_locators():
    position = {
        "net_worth": "170.22",
        "total_assets": "200.22",
        "total_liabilities": "30.00",
        "reporting_currency": "HKD",
        "financial_structure": {
            "liquid_assets": "115.10",
            "mortgage_debt": "0.00",
            "other_debt": None,
            "installment_commitments": "21.00",
        },
    }
    payload = {
        "report": {
            "metrics": {"net_worth": position},
            "meta": {"query_type": "deep_scan"},
        },
        "query_scope": {"as_of": "2026-09-28", "reporting_currency": "HKD"},
        "health": {"status": "healthy"},
    }
    scan = {e.label: e for e in extract_quant_evidence(payload) if e.group == "balance"}
    direct = {
        e.label: e
        for e in extract_balance_evidence(
            {
                "balance": position,
                "query_scope": payload["query_scope"],
            }
        )
    }
    assert (
        set(scan)
        == set(direct)
        == {
            "Net Worth",
            "Total Assets",
            "Total Liabilities",
            "Liquid Assets",
            "Mortgage Debt",
            "Outstanding installments (all due dates)",
        }
    )
    for label, observation in scan.items():
        assert observation.numeric_value == direct[label].numeric_value
        assert observation.temporal_scope == "2026-09-28"
        assert observation.currency == "HKD"
        assert observation.locator.startswith("report.metrics.net_worth.")
        actual = resolve_source_locator_context(payload, observation.locator).value
        assert Decimal(str(actual)) == observation.numeric_value
    assert scan["Mortgage Debt"].numeric_value == 0
    payload["report"]["meta"]["query_type"] = "cashflow"
    assert not any(e.group == "balance" for e in extract_quant_evidence(payload))
    payload["report"]["meta"]["query_type"] = "deep_scan"
    payload["health"]["status"] = "unavailable"
    assert extract_quant_evidence(payload) == []


def test_card_overpayment_remains_in_balance_and_deep_scan_evidence():
    """Positive card positions are real assets and must remain explainable."""
    from copy import deepcopy

    balance = {
        "net_worth": "5300",
        "total_assets": "5300",
        "total_liabilities": "0",
        "currency": "CNY",
        "assets_breakdown": [
            {
                "name": "Pluse",
                "account_type": "credit_card",
                "is_liquid": False,
                "value": "300",
            },
            {
                "name": "Cash",
                "account_type": "asset",
                "is_liquid": True,
                "value": "5000",
            },
        ],
    }
    original = deepcopy(balance)
    direct = extract_balance_evidence({"balance": balance})
    scan = extract_quant_evidence(
        {
            "report": {
                "metrics": {"net_worth": balance},
                "meta": {"query_type": "deep_scan"},
            }
        }
    )
    for observations in (direct, scan):
        by_label = {item.label: item for item in observations}
        assert by_label["Pluse asset position"].numeric_value == Decimal("300")
        assert by_label["Cash asset position"].numeric_value == Decimal("5000")
        assert (
            by_label["Pluse asset position"].metadata["included_in_liquid_assets"]
            is False
        )
        assert (
            by_label["Cash asset position"].metadata["included_in_liquid_assets"]
            is True
        )
        assert by_label["Total Liabilities"].numeric_value == Decimal("0")
        assert by_label["Net Worth"].numeric_value == Decimal("5300")
    assert balance == original


@pytest.mark.asyncio
@pytest.mark.parametrize("account_type", ["asset", "liability", "credit_card"])
async def test_account_inventory_preserves_typed_balance_evidence(account_type):
    from copy import deepcopy
    from dataclasses import replace

    from tests.vql.test_domain_protocol import materialize, restored_rows
    from vestry.application.services.vql import build_catalog
    from vestry.vql.catalog import Catalog
    from vestry.vql.engine import DomainQueryEngine

    account = {
        "id": "account-1",
        "name": "Pluse",
        "type": account_type,
        "currency_code": "CNY",
        "posted_balance": "-1681.30" if account_type == "credit_card" else "-1981.30",
        "current_balance": "-1981.30",
        "installment_outstanding_amount": 300
        if account_type == "credit_card"
        else None,
    }
    original = deepcopy(account)
    scope = {"ledger_id": "ledger-1", "as_of": "2026-10-14"}

    async def inventory(_):
        return {"accounts": [account], "query_scope": scope}

    native = build_catalog(None)
    engine = DomainQueryEngine(
        Catalog(
            [
                replace(native.resolve("account"), execute=inventory),
            ]
        ),
        session_scope=relational_session,
    )
    payload = await engine.execute(
        {
            "queries": [
                {"name": "inventory", "domain": "account"},
            ],
            "views": [
                {
                    "name": "balances",
                    "source": "inventory",
                    "columns": ["posted_balance", "current_balance"],
                }
            ],
            "outputs": ["balances"],
        }
    )
    frozen, model = materialize(payload)
    balances = [e for e in frozen.evidence if e.locator.endswith("current_balance")]
    assert len(balances) == 1
    assert balances[0].quantity.decimal_value == Decimal("-1981.30")
    (row,) = model["items"]["balances"]["rows"]
    assert Decimal(row["posted_balance"]) == Decimal(account["posted_balance"])
    assert Decimal(row["current_balance"]) == balances[0].quantity.decimal_value
    if account_type == "credit_card":
        cell = restored_rows(model, "balances")[0]["current_balance"]
        assert cell["definition"] == balances[0].metadata["calculation_method"]
        assert (
            "positive is overpayment, negative is accounting liability"
            in cell["definition"]
        )
    assert account == original
