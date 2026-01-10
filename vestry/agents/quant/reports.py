"""
Reporting helpers for QuantAgent.
"""

from __future__ import annotations

from typing import Any

from vestry.agents.quant.engines.models import HistoricalDrawdownAnalysis
from vestry.agents.quant.models import (
    Anomaly,
    AnomalyReport,
    AssetBreakdownItem,
    BurnRate,
    CashFlowItem,
    FinancialStructure,
    MonteCarloResult,
    MonthlySnapshot,
    NetWorth,
    QuantMetrics,
    QuantReport,
    RebalancingResult,
    RebalancingTarget,
    ShockCase,
    SurvivalRunway,
)


def build_report(
    expenses: list[tuple[str, str]],
    incomes: list[tuple[str, str]],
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
) -> QuantReport:
    """Assemble a structured report for Strategist consumption."""

    # Convert dicts to Pydantic models

    burn_rate_model = BurnRate(**burn_stats)

    # Handle potential "Inf" in runway
    # Pydantic handles "Inf" string to float conversion
    runway_model = SurvivalRunway(**runway)

    cash_flow_models = [CashFlowItem(**item) for item in cash_flow]
    shock_case_model = ShockCase(**shock_case)

    net_worth_model = None
    if net_worth:
        items = [AssetBreakdownItem(**i) for i in net_worth.get("assets_breakdown", [])]
        
        # Build financial_structure if present
        financial_structure = None
        if "financial_structure" in net_worth:
            financial_structure = FinancialStructure(**net_worth["financial_structure"])
        
        # Calculate MoM change from cash_flow data
        mom_change = None
        if len(cash_flow) >= 2:
            # Use last two months' net flow to estimate MoM change
            current_nw = net_worth["net_worth"]
            last_month_net = cash_flow[-1]["net"] if cash_flow else 0
            # Estimate previous month's net worth
            prev_nw = current_nw - last_month_net
            if prev_nw != 0:
                mom_change = ((current_nw - prev_nw) / abs(prev_nw)) * 100
        
        net_worth_model = NetWorth(
            total_assets=net_worth["total_assets"],
            total_liabilities=net_worth["total_liabilities"],
            net_worth=net_worth["net_worth"],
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
        spikes = [Anomaly(**a) for a in anomalies.get("monthly_expense_spikes", [])]
        dups = [Anomaly(**a) for a in anomalies.get("duplicate_transactions", [])]
        anomaly_report = AnomalyReport(
            monthly_expense_spikes=spikes, duplicate_transactions=dups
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
    
    # Calculate savings rate: (avg_net_flow / avg_income) * 100
    # Only calculate if there's positive income to avoid division by zero
    savings_rate_val = (avg_net / avg_inc * 100) if avg_inc > 0 else None

    # Build monthly snapshots for trend visualization
    # Reconstruct historical net worth from cash flow data (working backwards from current)
    monthly_snapshots = None
    if net_worth and cash_flow_models:
        current_nw = net_worth["net_worth"]
        snapshots = []
        
        # Month abbreviations for display
        month_abbr = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", 
                      "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        
        # Work backwards from current net worth using net cash flow
        running_nw = current_nw
        for cf in reversed(cash_flow_models):
            # Extract month from period (YYYY-MM format)
            try:
                month_num = int(cf.period.split("-")[1])
                month_label = month_abbr[month_num - 1]
            except (IndexError, ValueError):
                month_label = cf.period[-2:]  # Fallback to last 2 chars
            
            snapshots.insert(0, MonthlySnapshot(month=month_label, net_worth=running_nw))
            # Subtract this month's net flow to get previous month's net worth
            running_nw -= cf.net
        
        # Keep only last 6 months for display
        monthly_snapshots = snapshots[-6:] if len(snapshots) > 6 else snapshots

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
        savings_rate=savings_rate_val,
        monthly_snapshots=monthly_snapshots,
    )

    return QuantReport(metrics=metrics, meta={"transactions_analyzed": tx_count})
