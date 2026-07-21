"""
Reporting helpers for QuantAgent.
"""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.engines.models import HistoricalDrawdownAnalysis
from vestry.domain.financial_metrics import SavingsRate
from vestry.agents.quant.models import (
    AccountActivitySeries,
    AnomalyReport,
    AssetBreakdownItem,
    BurnRate,
    CashFlowItem,
    ExpenseChartAverages,
    ExpenseSpike,
    ExpenseMtdMonthComparison,
    ExpenseOverviewDayCategory,
    ExpenseOverviewDayPoint,
    ExpenseOverviewOneMonth,
    FinancialStructure,
    IncomeMtdMonthComparison,
    IncomeOverviewDayPoint,
    IncomeOverviewOneMonth,
    DuplicateReviewGroup,
    MonteCarloResult,
    MonthlySnapshot,
    NetWorth,
    QuantMetrics,
    QuantReport,
    RebalancingResult,
    RebalancingTarget,
    ResilienceFloor,
    ShockCase,
    SurvivalRunway,
)


def _expense_chart_averages(
    sorted_cash_flow: list[CashFlowItem], one_month_daily_avg: float
) -> ExpenseChartAverages:
    exps = [c.expense for c in sorted_cash_flow]
    n = len(exps)

    def tail_mean(k: int) -> float:
        if n == 0 or k <= 0:
            return 0.0
        take = min(k, n)
        slice_ = exps[-take:]
        return round(sum(slice_) / len(slice_), 2)

    return ExpenseChartAverages(
        one_month_daily=round(float(one_month_daily_avg), 2),
        three_month=tail_mean(3),
        six_month=tail_mean(6),
        one_year=tail_mean(12),
        all_months=tail_mean(n),
    )


def build_report(
    expenses: list[dict[str, Any]],
    incomes: list[dict[str, Any]],
    cash_flow: list[dict[str, float]],
    burn_stats: dict[str, Any],
    runway: dict[str, Any],
    shock_case: dict[str, Any],
    anomalies: dict[str, Any],
    tx_count: int,
    net_worth: dict[str, Any] | None = None,
    monte_carlo: dict[str, Any] | None = None,
    rebalancing: dict[str, Any] | None = None,
    historical_drawdown: HistoricalDrawdownAnalysis | None = None,
    account_activity: AccountActivitySeries | None = None,
    expense_overview_1m: dict[str, Any] | None = None,
    expense_mtd_month: dict[str, Any] | None = None,
    income_overview_1m: dict[str, Any] | None = None,
    income_mtd_month: dict[str, Any] | None = None,
    resilience_floor: dict[str, Any] | None = None,
    baseline_resolution: dict[str, Any] | None = None,
    analysis_scope: dict[str, Any] | None = None,
    duplicate_scan: dict[str, Any] | None = None,
) -> QuantReport:
    """Assemble a structured report for Strategist consumption."""

    # Convert dicts to Pydantic models

    burn_rate_model = BurnRate(**burn_stats)

    runway_model = SurvivalRunway(**runway)

    cash_flow_models = [CashFlowItem(**item) for item in cash_flow]
    sorted_cash_flow_models = sorted(cash_flow_models, key=lambda x: x.period)
    shock_case_model = ShockCase(**shock_case)

    net_worth_model = None
    if net_worth:
        items = [AssetBreakdownItem(**i) for i in net_worth.get("assets_breakdown", [])]

        # Build financial_structure if present
        financial_structure = None
        if "financial_structure" in net_worth:
            financial_structure = FinancialStructure(**net_worth["financial_structure"])

        # Quant is the SSOT for net-worth deltas. Use the latest cash-flow month
        # to infer the immediately preceding month-end net worth.
        mom_change = None
        if sorted_cash_flow_models:
            current_nw = net_worth["net_worth"]
            latest_month_net = sorted_cash_flow_models[-1].net
            prev_nw = current_nw - latest_month_net
            if prev_nw != 0:
                mom_change = ((current_nw - prev_nw) / abs(prev_nw)) * 100

        net_worth_model = NetWorth(
            total_assets=net_worth["total_assets"],
            total_liabilities=net_worth["total_liabilities"],
            net_worth=net_worth["net_worth"],
            reporting_currency=str(net_worth["reporting_currency"]),
            mom_change=mom_change,
            assets_breakdown=items,
            financial_structure=financial_structure,
        )

    rebalancing_model = None
    if rebalancing:
        targets = [RebalancingTarget(**t) for t in rebalancing.get("targets", [])]
        rebalancing_model = RebalancingResult(
            targets=targets,
            total_rebalance_amount=rebalancing.get("total_rebalance_amount", 0.0),
        )

    monte_carlo_model = None
    if monte_carlo:
        monte_carlo_model = MonteCarloResult(**monte_carlo)

    anomaly_report = None
    if anomalies:
        spikes = [
            ExpenseSpike(**item)
            for item in anomalies.get("monthly_expense_spikes", [])
        ]
        groups = [
            DuplicateReviewGroup(**item)
            for item in anomalies.get("duplicate_review_groups", [])
        ]
        anomaly_report = AnomalyReport(
            monthly_expense_spikes=spikes,
            duplicate_review_groups=groups,
        )

    # Calculate averages
    avg_inc = (
        sum(c.income for c in cash_flow_models) / len(cash_flow_models)
        if cash_flow_models
        else 0.0
    )
    avg_exp = (
        sum(c.expense for c in cash_flow_models) / len(cash_flow_models)
        if cash_flow_models
        else 0.0
    )
    avg_net = (
        sum(c.net for c in cash_flow_models) / len(cash_flow_models)
        if cash_flow_models
        else 0.0
    )
    if baseline_resolution is not None:
        avg_inc = float(baseline_resolution["monthly_income"])
        avg_exp = float(baseline_resolution["monthly_expense"])
        avg_net = avg_inc - avg_exp

    savings_rate = SavingsRate.from_flows(net=avg_net, income=avg_inc)

    # Build monthly snapshots for trend visualization
    # Reconstruct historical net worth from cash flow data (working backwards from current)
    monthly_snapshots = None
    if net_worth and sorted_cash_flow_models:
        current_nw = net_worth["net_worth"]

        # Month abbreviations for display
        month_abbr = [
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ]

        # Work backwards from current net worth using net cash flow
        # Iterate from NEWEST to OLDEST to reconstruct historical values
        running_nw = current_nw
        snapshots = []

        for cf in reversed(sorted_cash_flow_models):  # newest to oldest
            # Extract year and month from period (YYYY-MM format)
            try:
                parts = cf.period.split("-")
                year = parts[0][-2:]  # Last 2 digits of year (e.g., "25" for 2025)
                month_num = int(parts[1])
                month_label = f"{month_abbr[month_num - 1]} '{year}"  # e.g., "Jan '25"
            except (IndexError, ValueError):
                month_label = cf.period  # Fallback to full period string

            # Insert at beginning to maintain chronological order (oldest first)
            snapshots.insert(
                0, MonthlySnapshot(month=month_label, net_worth=running_nw)
            )
            # Subtract this month's net flow to get previous month's net worth
            running_nw -= cf.net

        # Add starting point (net worth BEFORE the first month of data)
        # This ensures the Total Change in the chart matches the Cash Flow Total
        if sorted_cash_flow_models:
            first_cf = sorted_cash_flow_models[0]
            try:
                parts = first_cf.period.split("-")
                year = int(parts[0])
                month_num = int(parts[1])
                # Calculate previous month
                if month_num == 1:
                    prev_year = year - 1
                    prev_month = 12
                else:
                    prev_year = year
                    prev_month = month_num - 1
                start_label = f"{month_abbr[prev_month - 1]} '{str(prev_year)[-2:]}"
            except (IndexError, ValueError):
                start_label = "Start"

            # Insert starting point at the beginning
            snapshots.insert(
                0, MonthlySnapshot(month=start_label, net_worth=running_nw)
            )

        # Return all snapshots in chronological order (oldest to newest)
        monthly_snapshots = snapshots

    expense_overview_model: ExpenseOverviewOneMonth | None = None
    daily_avg_1m = 0.0
    if expense_overview_1m and expense_overview_1m.get("days"):
        expense_overview_model = ExpenseOverviewOneMonth(
            days=[
                ExpenseOverviewDayPoint(
                    date=d["date"],
                    expense=float(d["expense"]),
                    prior_period_expense=float(d["prior_period_expense"]),
                    by_category=[
                        ExpenseOverviewDayCategory(**c)
                        for c in d.get("by_category") or []
                    ],
                    prior_by_category=[
                        ExpenseOverviewDayCategory(**c)
                        for c in d.get("prior_by_category") or []
                    ],
                )
                for d in expense_overview_1m["days"]
            ],
            daily_average_expense=float(
                expense_overview_1m.get("daily_average_expense", 0.0)
            ),
            current_window_total_expense=float(
                expense_overview_1m.get("current_window_total_expense", 0.0)
            ),
            prior_window_total_expense=float(
                expense_overview_1m.get("prior_window_total_expense", 0.0)
            ),
        )
        daily_avg_1m = expense_overview_model.daily_average_expense

    expense_chart_avgs = _expense_chart_averages(sorted_cash_flow_models, daily_avg_1m)

    expense_mtd_model: ExpenseMtdMonthComparison | None = None
    if expense_mtd_month is not None:
        expense_mtd_model = ExpenseMtdMonthComparison(
            current_mtd_expense=float(
                expense_mtd_month.get("current_mtd_expense", 0.0)
            ),
            prior_mtd_expense=float(expense_mtd_month.get("prior_mtd_expense", 0.0)),
        )

    income_overview_model: IncomeOverviewOneMonth | None = None
    if income_overview_1m and income_overview_1m.get("days"):
        income_overview_model = IncomeOverviewOneMonth(
            days=[
                IncomeOverviewDayPoint(
                    date=d["date"],
                    income=float(d["income"]),
                    prior_period_income=float(d["prior_period_income"]),
                    by_category=[
                        ExpenseOverviewDayCategory(**c)
                        for c in d.get("by_category") or []
                    ],
                    prior_by_category=[
                        ExpenseOverviewDayCategory(**c)
                        for c in d.get("prior_by_category") or []
                    ],
                )
                for d in income_overview_1m["days"]
            ],
            daily_average_income=float(
                income_overview_1m.get("daily_average_income", 0.0)
            ),
            current_window_total_income=float(
                income_overview_1m.get("current_window_total_income", 0.0)
            ),
            prior_window_total_income=float(
                income_overview_1m.get("prior_window_total_income", 0.0)
            ),
        )

    income_mtd_model: IncomeMtdMonthComparison | None = None
    if income_mtd_month is not None:
        income_mtd_model = IncomeMtdMonthComparison(
            current_mtd_income=float(income_mtd_month.get("current_mtd_income", 0.0)),
            prior_mtd_income=float(income_mtd_month.get("prior_mtd_income", 0.0)),
        )

    resilience_floor_model = (
        ResilienceFloor(**resilience_floor) if resilience_floor is not None else None
    )

    metrics = QuantMetrics(
        burn_rate=burn_rate_model,
        survival_runway=runway_model,
        cash_flow=cash_flow_models,
        shock_case=shock_case_model,
        top_expenses=expenses[:10],
        income_summary=incomes[:10],
        net_worth=net_worth_model,
        rebalancing=rebalancing_model,
        monte_carlo=monte_carlo_model,
        anomalies=anomaly_report,
        historical_drawdown=historical_drawdown,
        avg_monthly_income=avg_inc,
        avg_monthly_expense=avg_exp,
        avg_monthly_net_flow=avg_net,
        resilience_floor=resilience_floor_model,
        savings_rate_ratio=savings_rate.ratio,
        savings_rate_percent=savings_rate.percent,
        monthly_snapshots=monthly_snapshots,
        account_activity=account_activity,
        expense_overview_1m=expense_overview_model,
        income_overview_1m=income_overview_model,
        expense_chart_averages=expense_chart_avgs,
        expense_mtd_month=expense_mtd_model,
        income_mtd_month=income_mtd_model,
    )

    meta: dict[str, Any] = {"transactions_analyzed": tx_count}
    if baseline_resolution is not None:
        meta["financial_baseline"] = {
            "source": baseline_resolution["source"],
            "complete_month_count": baseline_resolution["complete_month_count"],
            "periods": baseline_resolution["periods"],
        }
    if analysis_scope is not None:
        meta["analysis_scope"] = dict(analysis_scope)
    if duplicate_scan is not None:
        meta["duplicate_scan"] = dict(duplicate_scan)
    return QuantReport(metrics=metrics, meta=meta)
