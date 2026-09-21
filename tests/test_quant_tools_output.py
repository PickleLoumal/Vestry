from __future__ import annotations

from datetime import date

import pytest

from vestry.agents.ledger.evidence import extract_budget_history_evidence
from vestry.agents.quant.models import BurnRate, QuantMetrics, QuantReport
from vestry.agents.quant.tools import quant_deep_scan_impl
from vestry.application.services.budget_history import BudgetCategoryHistoryService
from vestry.domain.financial_metrics import RunwayMetric, RunwayState
from vestry.runtime.contracts import ToolResultEvent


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
    assert result["metric_summary"]["monthly_net_burn"] == 3_000.0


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
