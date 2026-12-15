"""Cash-flow windows retain one monetary value across reports and source rows."""

import os
from datetime import date
from decimal import Decimal

import pytest

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.test_goal_assessment_service import _factor
from vestry.application.services.financial_analysis import cashflow, health
from vestry.application.services.financial_dashboard import dashboard_report
from vestry.application.services.goal_assessment import GoalAssessmentService
from vestry.financial.evidence import extract_financial_evidence
from vestry.financial.flow_summary import FinancialFlowSummaryReader
from vestry.ledger.cashflow_windows import CashFlowWindow
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.attribution.formula_semantics import evaluate_decimal_expression

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("amount", ["1.00", "90071992547409.91"])
async def test_cashflow_window_agrees_across_reports_and_wire(card_case, amount):
    income = Decimal(amount)
    expense = income + 1
    for kind, value in [("income", income), ("expense", expense)]:
        await card_case["transactions"].create(
            {
                "type": kind,
                "category_id": card_case[f"{kind}_category"],
                "amount": str(value),
                "currency": "HKD",
                "source_account_id": card_case["cash"],
                "date": "2026-09-30",
                "description": f"Window test {kind}",
                "tags": ["Daily Expenses"],
            }
        )
    provider = card_case["transactions"]._market_data_provider
    repo = LedgerAnalyticsRepository(
        owner_user_id=card_case["owner"], market_data_provider=provider
    )
    window = CashFlowWindow.resolve(
        mode="complete_months", months=3, as_of=date(2026, 10, 3)
    )
    result = await cashflow(repo, window=window)
    report = await health(repo, window=window)
    metrics = report["report"]["metrics"]
    summary = result["cash_flow_summary"]
    average_net = Decimal(-1) / 3
    assert summary["month_count"] == 3
    assert summary["net_total"] == -1
    assert Decimal(summary["monthly_average"]["net"]) == average_net
    assert Decimal(str(metrics["avg_monthly_net_flow"])) == average_net
    assert Decimal(metrics["survival_runway"]["monthly_net_burn"]) == -average_net
    by_month = {row["period"]: row for row in metrics["cash_flow"]}
    assert {period: row["transaction_count"] for period, row in by_month.items()} == {
        "2026-07": 0,
        "2026-08": 0,
        "2026-09": 2,
    }
    last = by_month["2026-09"]
    source = next(row for row in result["cash_flow"] if row["period"] == "2026-09")
    assert Decimal(str(last["income"])) == source["income"] == income
    assert Decimal(str(last["expense"])) == source["expense"] == expense
    assert last["income"] == str(income)
    month_end = date(2026, 9, 30)
    summary_report = await FinancialFlowSummaryReader(repo).read(as_of=month_end)
    tagged_report = await dashboard_report(repo, as_of=month_end, tag="Daily Expenses")
    tagged_wire = tagged_report.model_dump(mode="json")
    observations = {
        row.metric_id: row
        for row in extract_financial_evidence(
            {"report": tagged_wire, "reporting_currency": "HKD"}
        )
    }
    empty = await repo.get_mtd_comparisons("Fixed Expenses", as_of=month_end)
    for kind, value in (("expense", expense), ("income", income)):
        field = f"current_mtd_{kind}"
        metric = f"{kind}_mtd_month"
        assert tagged_wire["metrics"][metric][field] == last[kind]
        assert (
            summary_report.model_dump(mode="json")["metrics"][metric][field]
            == last[kind]
        )
        assert observations[f"{metric}.{field}"].numeric_value == value
        assert empty[kind][field] == 0
    evidence = extract_financial_evidence(report)
    burn = next(
        row
        for row in evidence
        if row.locator.endswith("survival_runway.monthly_net_burn")
    )
    assert burn.derivation.expression == "max(-x0, 0)"
    assert burn.derivation.inputs[0].locator.endswith("avg_monthly_net_flow")
    replay, _, _ = evaluate_decimal_expression(
        burn.derivation.expression, (average_net,)
    )
    assert replay == burn.numeric_value == -average_net

    goals = GoalAssessmentService(
        market_data_provider=provider, analytics_repository=repo
    )
    for key in (
        "monthly_net_cash_flow",
        "savings_rate_percent",
        "survival_runway_months",
    ):
        observation = await goals._observe(
            _factor(
                "test", metric_key=key, window={"kind": "trailing_months", "months": 3}
            ),
            ledger_id=str(card_case["ledger"]),
            as_of=window.end_date,
            period_state="closed",
        )
        proof = observation["derivation"]
        inputs = proof["inputs"]
        expected = {
            "monthly_net_cash_flow": average_net,
            "savings_rate_percent": Decimal(str(metrics["savings_rate_percent"])),
            "survival_runway_months": Decimal(
                str(metrics["survival_runway"]["months"])
            ),
        }[key]
        assert observation["canonical_value"] == expected
        expression = proof["expression"]
        for index, name in enumerate(inputs):
            expression = expression.replace(name, f"x{index}")
        replay, _, _ = evaluate_decimal_expression(expression, tuple(inputs.values()))
        assert replay == observation["canonical_value"]
