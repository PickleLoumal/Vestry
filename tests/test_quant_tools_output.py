from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from vestry.agents.ledger.evidence import extract_budget_history_evidence
from vestry.agents.quant.balance_evidence import extract_balance_evidence
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.agents.quant.models import BurnRate, QuantMetrics, QuantReport
from vestry.agents.quant.tools import quant_deep_scan_impl
from vestry.application.services.budget_history import BudgetCategoryHistoryService
from vestry.attribution.source_locator import resolve_source_locator_context
from vestry.domain.financial_metrics import RunwayMetric, RunwayState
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


def test_requested_cashflow_window_keeps_its_oldest_month():
    payload = {
        "reporting_currency": "HKD",
        "cash_flow": [
            {
                "period": f"{2026 - index // 12}-{12 - index % 12:02}",
                "income": "2",
                "expense": "1",
                "net": "1",
            }
            for index in range(36)
        ],
    }
    by_locator = {item.locator: item for item in extract_quant_evidence(payload)}
    for index in range(36):
        assert by_locator[f"cash_flow.{index}.income"].numeric_value == Decimal("2")
        assert by_locator[f"cash_flow.{index}.expense"].numeric_value == Decimal("1")
        assert by_locator[f"cash_flow.{index}.net"].numeric_value == Decimal("1")


class _StubAgent:
    def __init__(self) -> None:
        self.arguments: dict | None = None

    async def perform_deep_scan(self, **arguments):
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
async def test_quant_deep_scan_impl_emits_canonical_metric_summary_and_scope() -> None:
    agent = _StubAgent()

    result = await quant_deep_scan_impl(
        agent=agent,
        cash_flow_months=6,
        as_of="2026-07-31",
    )

    assert agent.arguments == {
        "cash_flow_months": 6,
        "as_of": "2026-07-31",
    }
    assert result["report"]["meta"]["query_type"] == "deep_scan"
    assert result["report"]["meta"]["cash_flow_months"] == 6
    assert result["metric_summary"]["net_burn_runway_months"] == 6.7
    assert result["metric_summary"]["net_burn_runway_state"] == "finite"
    assert result["metric_summary"]["monthly_net_burn"] == "3000.0"


@pytest.mark.asyncio
async def test_quant_deep_scan_rejects_unsupported_cash_flow_window() -> None:
    with pytest.raises(ValueError, match="cash_flow_months must be one of 3, 6, 12"):
        await quant_deep_scan_impl(agent=_StubAgent(), cash_flow_months=5)


@pytest.mark.asyncio
async def test_quant_deep_scan_impl_returns_json_safe_tool_event_payload() -> None:
    result = await quant_deep_scan_impl(
        agent=_StubAgent(),
        cash_flow_months=3,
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
        async def perform_deep_scan(self, **arguments):
            report = await super().perform_deep_scan(**arguments)
            report.meta["source_issues"] = ["resilience_floor_inputs"]
            return report

    result = await quant_deep_scan_impl(
        agent=_PartialAgent(),
        cash_flow_months=3,
        as_of="2026-07-31",
    )

    assert result["health"]["status"] == "partial"
    assert result["health"]["failed_sources"] == ["resilience_floor_inputs"]
    assert result["health"]["missing_data_types"] == ["resilience_floor"]


@pytest.mark.asyncio
async def test_budget_history_read_preserves_raw_complete_month_snapshot() -> None:
    history = {
        "as_of": "2026-08-20",
        "start_date": "2026-05-01",
        "end_date": "2026-07-31",
        "months": ["2026-05", "2026-06", "2026-07"],
        "currency": "HKD",
        "categories": [
            {
                "category_id": "expense-food",
                "category": "餐饮",
                "monthly_amounts": {
                    "2026-05": 100.0,
                    "2026-06": 150.0,
                    "2026-07": 125.0,
                },
            }
        ],
        "source_transaction_count": 3,
    }

    class _BudgetRepo:
        async def get_budget_category_history(self, *, months, as_of):
            assert months == 3
            assert as_of.isoformat() == "2026-08-20"
            return history

    result = await BudgetCategoryHistoryService(_BudgetRepo()).read(
        months=3,
        as_of=date(2026, 8, 20),
    )

    assert result["budget_history"] == history
    category = result["budget_history"]["categories"][0]
    assert set(category) == {"category_id", "category", "monthly_amounts"}

    observations = extract_budget_history_evidence(result)
    assert [item.locator for item in observations] == [
        "budget_history.categories.0.monthly_amounts.2026-05",
        "budget_history.categories.0.monthly_amounts.2026-06",
        "budget_history.categories.0.monthly_amounts.2026-07",
    ]


def test_deep_scan_preserves_balance_fields_at_their_actual_snapshot_locators():
    position = {
        "net_worth": "170.22",
        "total_assets": "200.22",
        "total_liabilities": "30.00",
        "reporting_currency": "HKD",
        "financial_structure": {
            "liquid_assets": "115.10",
            "cash_assets": "0",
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
            "Liquid Assets (Ledger Classification)",
            "Classified Cash Assets",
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
    assert scan["Classified Cash Assets"].numeric_value == 0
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
            {"name": "Pluse", "account_type": "credit_card", "value": "300"},
            {"name": "Cash", "account_type": "asset", "value": "5000"},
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
        assert by_label["Total Liabilities"].numeric_value == Decimal("0")
        assert by_label["Net Worth"].numeric_value == Decimal("5300")
    assert balance == original


@pytest.mark.parametrize("account_type", ["asset", "liability", "credit_card"])
def test_account_and_quant_share_the_same_evidence_and_model_amount_scope(account_type):
    from copy import deepcopy

    from vestry.agents.ledger.evidence import (
        extract_account_snapshot_evidence,
        extract_accounts_read_evidence,
    )
    from vestry.orchestrator.tools.model_projection import (
        project_account_snapshot_for_model,
        project_accounts_read_for_model,
    )

    account = {
        "id": "account-1",
        "name": "Pluse",
        "type": account_type,
        "currency_code": "CNY",
        "current_balance": -1981.30,
        "installment_outstanding_amount": 300,
    }
    original = deepcopy(account)
    inventory = extract_accounts_read_evidence({"accounts": [account]})
    snapshot = extract_account_snapshot_evidence({"account": account})
    assert [(item.label, item.numeric_value) for item in inventory] == [
        (item.label, item.numeric_value) for item in snapshot
    ]
    views = (
        project_accounts_read_for_model({"accounts": [account]})["accounts"][0],
        project_account_snapshot_for_model({"account": account})["account"],
    )
    if account_type == "credit_card":
        for view in views:
            assert "current_balance" in view
            assert "unposted_installment_commitments" in view
            assert view["statement_lookup"] == {
                "tool": "ledger_card_statement_read",
                "arguments": {"account_id": "account-1"},
            }
    assert inventory[0].numeric_value == Decimal("-1981.30")
    if account_type == "credit_card":
        from vestry.attribution.references import model_evidence_cell
        from vestry.orchestrator.tools.evidence import _attach_evidence

        materialized = _attach_evidence("quant_account_snapshot", {"account": account})
        balance_fact = next(
            e
            for e in materialized["evidence"]
            if e["locator"] == "account.current_balance"
        )
        cell = model_evidence_cell("v1", balance_fact)
        assert "positive is overpayment" in cell["definition"]
        assert "negative is accounting liability" in cell["definition"]
    assert all("current_balance" in view for view in views)
    assert account == original
