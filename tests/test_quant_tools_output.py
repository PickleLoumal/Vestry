from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

import vestry
from vestry.agents.quant.models import (
    BurnRate,
    QuantMetrics,
    QuantReport,
    ShockCase,
    SurvivalRunway,
)
from vestry.domain.health import DataHealthReport
from vestry.runtime.contracts import ToolResultEvent

_root = Path(vestry.__file__).resolve().parent


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_quant_tools_mod = _load_module(
    "_test_vestry_agents_quant_tools",
    _root / "agents" / "quant" / "tools.py",
)
quant_deep_scan_impl = _quant_tools_mod.quant_deep_scan_impl


class _StubReport:
    def __init__(self) -> None:
        self.meta = {"transactions_analyzed": -1}

    def model_dump(self) -> dict[str, object]:
        return {
            "metrics": {
                "net_worth": {
                    "financial_structure": {
                        "liquidity_coverage": {
                            "state": "available",
                            "months": 3.9,
                        },
                    },
                },
                "survival_runway": {
                    "months": 6.7,
                    "status": "Warning",
                    "recommendation": "Reduce burn",
                }
            },
            "meta": dict(self.meta),
        }


class _StubAgent:
    def __init__(self) -> None:
        self.directives = None

    async def execute_with_health(self, directives):
        self.directives = directives
        return SimpleNamespace(
            report=_StubReport(),
            health=DataHealthReport.healthy(),
        )


class _TupleReportAgent:
    async def execute_with_health(self, directives):
        del directives
        report = QuantReport(
            metrics=QuantMetrics(
                burn_rate=BurnRate(
                    mean=12000.0,
                    median=11800.0,
                    std=500.0,
                    mad=0.0,
                    volatility="Low",
                ),
                survival_runway=SurvivalRunway(
                    months=6.7,
                    status="Warning",
                    recommendation="Reduce burn",
                ),
                cash_flow=[],
                shock_case=ShockCase(
                    baseline_income=27800.0,
                    baseline_expense=24000.0,
                    baseline_net=3800.0,
                    shock_income=22240.0,
                    shock_expense=27600.0,
                    shock_net=-5360.0,
                    shock_burn=5360.0,
                    income_drop_pct=0.2,
                    expense_increase_pct=0.15,
                    recovery_months=0,
                ),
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
        return SimpleNamespace(report=report, health=DataHealthReport.healthy())


@pytest.mark.asyncio
async def test_quant_deep_scan_impl_emits_meta_for_fact_context() -> None:
    agent = _StubAgent()

    result = await quant_deep_scan_impl(agent=agent, cash_flow_months=6)

    assert result["report"]["meta"]["query_type"] == "deep_scan"
    assert result["report"]["meta"]["cash_flow_months"] == 6
    assert result["summary"]["net_burn_runway_months"] == 6.7
    assert result["summary"]["zero_income_emergency_coverage_months"] == 3.9


@pytest.mark.asyncio
async def test_quant_deep_scan_impl_passes_as_of_into_execution_directives() -> None:
    agent = _StubAgent()

    await quant_deep_scan_impl(
        agent=agent,
        cash_flow_months=6,
        as_of="2026-07-31",
    )

    assert agent.directives.as_of.isoformat() == "2026-07-31"


@pytest.mark.asyncio
async def test_quant_deep_scan_impl_returns_json_safe_report_for_tool_events() -> None:
    agent = _TupleReportAgent()

    result = await quant_deep_scan_impl(agent=agent, cash_flow_months=3)

    assert result["report"]["metrics"]["income_summary"][0]["amount"] == 27_800.0
    assert result["report"]["metrics"]["top_expenses"][0]["amount"] == 8_500.0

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
async def test_deep_scan_producer_summary_satisfies_strict_tool_contract() -> None:
    from vestry.orchestrator.tools.handlers.financial import (
        contractualize_financial_tool_result,
        resolve_financial_tool_context,
    )

    class _Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-quant-summary"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    result = await quant_deep_scan_impl(
        agent=_TupleReportAgent(),
        cash_flow_months=3,
    )
    contract_agent = SimpleNamespace(sql_repo=_Repo())
    context = await resolve_financial_tool_context(
        contract_agent,
        as_of="2026-08-14",
    )
    contracted = contractualize_financial_tool_result(
        tool_name="quant_deep_scan",
        arguments={"cash_flow_months": 3},
        result=result,
        context=context,
    )

    assert contracted["summary"]["avg_burn"] == 12_000.0
    assert contracted["summary"]["volatility"] == "Low"
