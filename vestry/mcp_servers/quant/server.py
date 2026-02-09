"""
Quant MCP server - exposes Quant Agent capabilities as tools.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, Callable, Literal

from pydantic import BaseModel

from vestry.agents.quant.reports import build_report
from vestry.domain.health import DataHealthReport
from vestry.logging import get_logger
from vestry.mcp_servers.base import ToolResult
from vestry.mcp_servers.quant.tools import QUANT_TOOL_SPECS

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent

logger = get_logger(__name__)

DEFAULT_SHOCK_INCOME_DROP_PCT = 0.2
DEFAULT_SHOCK_EXPENSE_INCREASE_PCT = 0.15
SHOCK_PROFILE_PRESETS: dict[str, tuple[float, float]] = {
    "mild": (0.1, 0.05),
    "standard": (0.2, 0.15),
    "severe": (0.3, 0.2),
}


def _health_to_dict(health: DataHealthReport) -> dict[str, Any]:
    return dataclasses.asdict(health)


def _normalize_output(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump()
    if dataclasses.is_dataclass(value):
        return dataclasses.asdict(value)
    try:
        import pandas as pd

        if isinstance(value, pd.DataFrame):
            return value.to_dict(orient="list")
    except Exception:
        pass
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "__dict__"):
        return value.__dict__
    return value


class QuantMcpServer:
    server_name = "quant"

    def __init__(self, quant_agent: "QuantAgent | None" = None) -> None:
        if quant_agent is None:
            # Lazy import to avoid circular dependency
            from vestry.agents.quant import QuantAgent
            quant_agent = QuantAgent()
        self._quant = quant_agent

    def list_tools(self):
        return QUANT_TOOL_SPECS

    def _build_light_report(
        self,
        expenses: list[tuple[str, str]] | None = None,
        incomes: list[tuple[str, str]] | None = None,
        cash_flow: list[dict[str, float]] | None = None,
        net_worth: dict[str, Any] | None = None,
        tx_count: int = 0,
        meta: dict[str, Any] | None = None,
    ):
        burn_series = [max(-cf.get("net", 0.0), 0.0) for cf in (cash_flow or [])]
        burn_stats = self._quant.scoring_engine.calculate_burn_stats(burn_series)

        report = build_report(
            expenses=expenses or [],
            incomes=incomes or [],
            cash_flow=cash_flow or [],
            burn_stats=burn_stats,
            runway={
                "months": 0,
                "status": "N/A - Limited Query",
                "recommendation": "",
            },
            shock_case={
                "baseline_income": 0.0,
                "baseline_expense": 0.0,
                "baseline_net": 0.0,
                "shock_income": 0.0,
                "shock_expense": 0.0,
                "shock_net": 0.0,
                "shock_burn": 0.0,
                "income_drop_pct": 0.0,
                "expense_increase_pct": 0.0,
                "recovery_months": 0,
            },
            anomalies={"monthly_expense_spikes": [], "duplicate_transactions": []},
            tx_count=tx_count,
            net_worth=net_worth,
        )

        if meta:
            report.meta.update(meta)

        return report

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> ToolResult:
        """
        Execute a Quant tool with optional fine-grained event streaming.

        Args:
            tool_name: Name of the tool
            arguments: Tool arguments
            on_event: Optional callback for streaming internal step events
        """
        try:
            match tool_name:
                case "quant_deep_scan":
                    cash_flow_series = arguments.get("cash_flow_series")
                    cash_flow_months = arguments.get("cash_flow_months", 12)
                    if not isinstance(cash_flow_months, int):
                        cash_flow_months = 12

                    shock_profile = arguments.get("shock_profile")
                    shock_profile_value = (
                        shock_profile.strip().lower()
                        if isinstance(shock_profile, str) and shock_profile.strip()
                        else None
                    )
                    shock_income_drop_pct = arguments.get("shock_income_drop_pct")
                    if not isinstance(shock_income_drop_pct, (int, float)):
                        shock_income_drop_pct = None
                    shock_expense_increase_pct = arguments.get("shock_expense_increase_pct")
                    if not isinstance(shock_expense_increase_pct, (int, float)):
                        shock_expense_increase_pct = None

                    if shock_profile_value in SHOCK_PROFILE_PRESETS:
                        default_income, default_expense = SHOCK_PROFILE_PRESETS[shock_profile_value]
                        if shock_income_drop_pct is None:
                            shock_income_drop_pct = default_income
                        if shock_expense_increase_pct is None:
                            shock_expense_increase_pct = default_expense

                    if shock_income_drop_pct is None:
                        shock_income_drop_pct = DEFAULT_SHOCK_INCOME_DROP_PCT
                    if shock_expense_increase_pct is None:
                        shock_expense_increase_pct = DEFAULT_SHOCK_EXPENSE_INCREASE_PCT

                    if on_event:
                        metadata = {
                            "shock_profile": shock_profile_value,
                            "shock_income_drop_pct": shock_income_drop_pct,
                            "shock_expense_increase_pct": shock_expense_increase_pct,
                            "cash_flow_months": cash_flow_months,
                        }
                        on_event("quant", "Running deep financial scan", "tools", metadata)
                    if cash_flow_series is not None:
                        if on_event:
                            on_event("quant", "Analyzing provided cash flow data", "tools", {"months": len(cash_flow_series)})
                        report = await self._quant.perform_deep_scan(
                            cash_flow_series=cash_flow_series,
                            current_cash=arguments.get("current_cash", 0.0),
                            cash_flow_months=cash_flow_months,
                            shock_income_drop_pct=shock_income_drop_pct,
                            shock_expense_increase_pct=shock_expense_increase_pct,
                            fx_rates=arguments.get("fx_rates"),
                        )
                        output = {"report": report.model_dump(), "health": _health_to_dict(DataHealthReport.healthy())}
                    else:
                        if on_event:
                            on_event("quant", "Fetching transaction data from Firefly", "tools", None)
                        # Lazy import to avoid circular dependency
                        from vestry.orchestrator.models import QuantDirectives
                        directives = QuantDirectives(
                            analysis_mode="deep_scan",
                            time_window_months=cash_flow_months,
                            shock_profile=shock_profile_value,
                            shock_income_drop_pct=shock_income_drop_pct,
                            shock_expense_increase_pct=shock_expense_increase_pct,
                        )
                        if on_event:
                            on_event("quant", "Connecting to Firefly SQL", "tools", None)
                        result = await self._quant.execute_with_health(directives)
                        if on_event:
                            # Build indicator_values for key Quant metrics display
                            indicator_values: list[dict[str, Any]] = []
                            report = result.report
                            if hasattr(report, "metrics"):
                                metrics = report.metrics
                                # Net worth
                                if metrics.net_worth and metrics.net_worth.net_worth:
                                    nw = metrics.net_worth.net_worth
                                    nw_str = f"HKD {nw/1e6:.2f}M" if nw >= 1e6 else f"HKD {nw/1e3:.0f}K"
                                    indicator_values.append({"indicator": "Net Worth", "value": nw_str})
                                # Runway
                                if metrics.survival_runway and metrics.survival_runway.months:
                                    runway = metrics.survival_runway.months
                                    runway_str = f"{runway:.1f} months" if runway < 100 else "100+ months"
                                    indicator_values.append({"indicator": "Runway", "value": runway_str})
                                # Burn rate
                                if metrics.burn_rate and metrics.burn_rate.mean:
                                    burn = metrics.burn_rate.mean
                                    burn_str = f"HKD {burn/1e3:.1f}K/mo"
                                    indicator_values.append({"indicator": "Burn Rate", "value": burn_str})
                                # Savings rate
                                if metrics.savings_rate is not None:
                                    indicator_values.append({"indicator": "Savings Rate", "value": f"{metrics.savings_rate:.1f}%"})
                                # Debt quality score (from financial_structure)
                                if (
                                    metrics.net_worth
                                    and metrics.net_worth.financial_structure
                                    and metrics.net_worth.financial_structure.debt_quality_score is not None
                                ):
                                    dqs = metrics.net_worth.financial_structure.debt_quality_score
                                    indicator_values.append({"indicator": "Debt Quality", "value": f"{dqs:.0f}/100"})
                                # Liquidity coverage
                                if (
                                    metrics.net_worth
                                    and metrics.net_worth.financial_structure
                                    and metrics.net_worth.financial_structure.liquidity_coverage_months is not None
                                ):
                                    lc = metrics.net_worth.financial_structure.liquidity_coverage_months
                                    indicator_values.append({"indicator": "Liquidity Coverage", "value": f"{lc:.1f} months"})
                                # Monte Carlo survival rate
                                if metrics.monte_carlo and metrics.monte_carlo.success_rate is not None:
                                    mc = metrics.monte_carlo.success_rate
                                    indicator_values.append({"indicator": "5Y Survival", "value": f"{mc:.0f}%"})
                            on_event("quant", f"Analysis complete: {result.health.status.value}", "tools", {
                                "status": result.health.status.value,
                                "indicator_values": indicator_values if indicator_values else None,
                            })
                        output = {
                            "report": result.report.model_dump(),
                            "health": _health_to_dict(result.health),
                        }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_get_balance":
                    include_breakdown = arguments.get("include_breakdown", False)
                    if on_event:
                        on_event("quant", "Fetching balance summary", "tools", None)
                    net_worth = await self._quant.sql_repo.get_net_worth(
                        avg_monthly_expense=0.0
                    )
                    financial_structure = net_worth.get("financial_structure", {})
                    balance_summary = {
                        "total_assets": net_worth.get("total_assets", 0.0),
                        "total_liabilities": net_worth.get("total_liabilities", 0.0),
                        "net_worth": net_worth.get("net_worth", 0.0),
                        "liquid_assets": financial_structure.get("liquid_assets", 0.0),
                        "currency": net_worth.get("base_currency", "HKD"),
                    }
                    if include_breakdown:
                        balance_summary["assets_breakdown"] = net_worth.get(
                            "assets_breakdown", []
                        )
                        balance_summary["financial_structure"] = financial_structure

                    report = self._build_light_report(
                        net_worth=net_worth,
                        tx_count=-1,
                        meta={"query_type": "balance"},
                    )
                    output = {
                        "report": report.model_dump(),
                        "health": _health_to_dict(DataHealthReport.healthy()),
                        "balance": balance_summary,
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_get_expenses":
                    period = arguments.get("period", "last_month")
                    start_date = arguments.get("start_date")
                    end_date = arguments.get("end_date")
                    compare_to = arguments.get("compare_to")
                    categories = arguments.get("categories")
                    exclude_categories = arguments.get("exclude_categories")
                    min_amount = arguments.get("min_amount")
                    max_amount = arguments.get("max_amount")
                    group_by = arguments.get("group_by", "category")
                    sort_by = arguments.get("sort_by", "amount")
                    include_transactions = arguments.get("include_transactions", False)
                    top_n = arguments.get("top_n", 10)

                    # Build event description
                    period_desc = f"{start_date} to {end_date}" if start_date else period
                    if on_event:
                        on_event(
                            "quant",
                            f"Fetching expenses ({period_desc})",
                            "tools",
                            {
                                "period": period_desc,
                                "group_by": group_by,
                                "compare_to": compare_to,
                            },
                        )

                    result = await self._quant.sql_repo.get_expenses_by_period(
                        period=period,
                        start_date=start_date,
                        end_date=end_date,
                        compare_to=compare_to,
                        categories=categories,
                        exclude_categories=exclude_categories,
                        min_amount=min_amount,
                        max_amount=max_amount,
                        group_by=group_by,
                        sort_by=sort_by,
                        include_transactions=include_transactions,
                        top_n=top_n,
                    )

                    currency = result.get("currency", "HKD")
                    expenses = [
                        (item["name"], f"{item['amount']:,.2f} {currency}")
                        for item in result.get("categories", [])
                    ]

                    # Build meta with all relevant info
                    meta: dict[str, Any] = {
                        "query_type": "expense_breakdown",
                        "period": result.get("period", period),
                        "total_expense": result.get("total_expense", 0.0),
                        "group_by": group_by,
                    }
                    if result.get("comparison"):
                        meta["comparison"] = result["comparison"]
                    if result.get("trend"):
                        meta["has_trend"] = True

                    report = self._build_light_report(
                        expenses=expenses,
                        tx_count=-1,
                        meta=meta,
                    )
                    
                    # Emit completion with key metrics
                    if on_event:
                        indicator_values: list[dict[str, Any]] = []
                        total_expense = result.get("total_expense", 0.0)
                        total_str = f"HKD {total_expense/1e3:.1f}K" if total_expense >= 1000 else f"HKD {total_expense:.0f}"
                        indicator_values.append({"indicator": "Total", "value": total_str})
                        
                        categories = result.get("categories", [])
                        if categories:
                            indicator_values.append({"indicator": "Categories", "value": str(len(categories))})
                            # Top category
                            top = categories[0]
                            indicator_values.append({"indicator": "Top", "value": f"{top['name']} ({top['percentage']:.0f}%)"})
                        
                        if result.get("comparison"):
                            comp = result["comparison"]
                            change = comp.get("change_percentage", 0)
                            indicator_values.append({"indicator": "vs Prev", "value": f"{change:+.1f}%"})
                        
                        on_event("quant", f"Expense analysis complete", "tools", {
                            "indicator_values": indicator_values,
                        })
                    
                    output = {
                        "report": report.model_dump(),
                        "health": _health_to_dict(DataHealthReport.healthy()),
                        "expense_breakdown": result,
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_get_income":
                    period = arguments.get("period", "last_month")
                    top_n = arguments.get("top_n", 10)
                    if on_event:
                        on_event(
                            "quant",
                            f"Fetching income ({period})",
                            "tools",
                            {"period": period},
                        )
                    result = await self._quant.sql_repo.get_income_by_period(
                        period=period,
                        top_n=top_n,
                    )
                    currency = result.get("currency", "HKD")
                    incomes = [
                        (item["name"], f"{item['amount']:,.2f} {currency}")
                        for item in result.get("sources", [])
                    ]
                    report = self._build_light_report(
                        incomes=incomes,
                        tx_count=-1,
                        meta={
                            "query_type": "income_breakdown",
                            "period": result.get("period", period),
                            "total_income": result.get("total_income", 0.0),
                        },
                    )
                    
                    # Emit completion with key metrics
                    if on_event:
                        indicator_values: list[dict[str, Any]] = []
                        total_income = result.get("total_income", 0.0)
                        total_str = f"HKD {total_income/1e3:.1f}K" if total_income >= 1000 else f"HKD {total_income:.0f}"
                        indicator_values.append({"indicator": "Total", "value": total_str})
                        
                        sources = result.get("sources", [])
                        if sources:
                            indicator_values.append({"indicator": "Sources", "value": str(len(sources))})
                            top = sources[0]
                            indicator_values.append({"indicator": "Top", "value": f"{top['name']} ({top['percentage']:.0f}%)"})
                        
                        on_event("quant", f"Income analysis complete", "tools", {
                            "indicator_values": indicator_values,
                        })
                    
                    output = {
                        "report": report.model_dump(),
                        "health": _health_to_dict(DataHealthReport.healthy()),
                        "income_breakdown": result,
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_get_cashflow":
                    months = arguments.get("months", 6)
                    if on_event:
                        on_event(
                            "quant",
                            f"Fetching cash flow ({months} months)",
                            "tools",
                            {"months": months},
                        )
                    cash_flow = await self._quant.sql_repo.get_monthly_cashflow(
                        months=months
                    )
                    report = self._build_light_report(
                        cash_flow=cash_flow,
                        tx_count=-1,
                        meta={"query_type": "cashflow", "months": months},
                    )
                    
                    # Emit completion with key metrics
                    if on_event and cash_flow:
                        indicator_values: list[dict[str, Any]] = []
                        
                        # Calculate averages
                        avg_income = sum(cf.get("income", 0) for cf in cash_flow) / len(cash_flow) if cash_flow else 0
                        avg_expense = sum(cf.get("expense", 0) for cf in cash_flow) / len(cash_flow) if cash_flow else 0
                        avg_net = avg_income - avg_expense
                        
                        income_str = f"HKD {avg_income/1e3:.1f}K/mo" if avg_income >= 1000 else f"HKD {avg_income:.0f}/mo"
                        expense_str = f"HKD {avg_expense/1e3:.1f}K/mo" if avg_expense >= 1000 else f"HKD {avg_expense:.0f}/mo"
                        net_str = f"HKD {avg_net/1e3:+.1f}K/mo" if abs(avg_net) >= 1000 else f"HKD {avg_net:+.0f}/mo"
                        
                        indicator_values.append({"indicator": "Avg Income", "value": income_str})
                        indicator_values.append({"indicator": "Avg Expense", "value": expense_str})
                        indicator_values.append({"indicator": "Avg Net", "value": net_str})
                        
                        on_event("quant", f"Cash flow analysis complete ({months} months)", "tools", {
                            "indicator_values": indicator_values,
                        })
                    
                    output = {
                        "report": report.model_dump(),
                        "health": _health_to_dict(DataHealthReport.healthy()),
                        "cash_flow": cash_flow,
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_simulate_spending":
                    expense_amount = arguments.get("expense_amount")
                    if expense_amount is None:
                        return ToolResult(
                            name=tool_name,
                            ok=False,
                            error="Missing required argument 'expense_amount'. Get price from scout_web_search first if unknown.",
                        )
                    expense_currency = arguments.get("expense_currency", "HKD")
                    if on_event:
                        on_event("quant", f"Simulating {expense_currency} {expense_amount:,.0f} expense", "tools", {
                            "amount": expense_amount,
                            "currency": expense_currency,
                        })
                    if on_event:
                        on_event("quant", "Fetching financial snapshot", "tools", None)
                    report = await self._quant.simulate_spending_plan(
                        expense_amount=expense_amount,
                        expense_currency=expense_currency,
                        fx_rate=arguments.get("fx_rate", 1.0),
                        safety_margin_pct=arguments.get("safety_margin_pct", 0.05),
                        source=arguments.get("source", "sql"),
                    )
                    if on_event:
                        # Build rich indicator_values for simulation results
                        sim = report.simulation
                        risk = report.risk_assessment
                        indicator_values: list[dict[str, Any]] = []
                        
                        # Runway change
                        runway_pre = sim.runway_pre_months
                        runway_post = sim.runway_post_months
                        if isinstance(runway_pre, (int, float)) and isinstance(runway_post, (int, float)):
                            indicator_values.append({
                                "indicator": "Runway",
                                "value": f"{runway_pre:.1f} → {runway_post:.1f} months",
                            })
                        
                        if risk:
                            # Recommendation
                            indicator_values.append({
                                "indicator": "Recommendation",
                                "value": risk.recommendation,
                            })
                            # Concentration
                            if risk.concentration_ratio is not None:
                                indicator_values.append({
                                    "indicator": "Concentration",
                                    "value": f"{risk.concentration_ratio * 100:.1f}%",
                                })
                            # Emergency fund
                            if risk.liquidity_coverage_post is not None:
                                indicator_values.append({
                                    "indicator": "Emergency Fund",
                                    "value": f"{risk.liquidity_coverage_post:.1f} months",
                                })
                            # Opportunity cost
                            if risk.opportunity_cost_10yr is not None and risk.opportunity_cost_10yr > 0:
                                opp_cost = risk.opportunity_cost_10yr
                                opp_str = f"HKD {opp_cost/1e3:.0f}K" if opp_cost < 1e6 else f"HKD {opp_cost/1e6:.1f}M"
                                indicator_values.append({
                                    "indicator": "Opportunity Cost (10yr)",
                                    "value": opp_str,
                                })
                        
                        on_event("quant", f"Simulation complete: {sim.status}", "tools", {
                            "status": sim.status,
                            "indicator_values": indicator_values if indicator_values else None,
                        })
                    output = {
                        "report": report.model_dump(),
                        "health": _health_to_dict(DataHealthReport.healthy()),
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_analyze_drawdown":
                    scenario = arguments.get("scenario", "2020_covid")
                    if on_event:
                        on_event("quant", f"Analyzing historical drawdown: {scenario}", "tools", {"scenario": scenario})
                    result = await self._quant.analyze_historical_drawdown(
                        scenario=scenario,
                        use_sql=arguments.get("use_sql", True),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "quant_get_accounts":
                    if on_event:
                        on_event("quant", "Fetching account schema", "tools", None)
                    accounts = await self._quant.get_account_schema_summary()
                    return ToolResult(name=tool_name, ok=True, output=accounts)

                case "cashflow_project_runway":
                    if on_event:
                        on_event("quant", "Projecting financial runway", "tools", {
                            "liquid_assets": arguments["liquid_assets"],
                        })
                    result = self._quant.cashflow_engine.project_runway(
                        liquid_assets=arguments["liquid_assets"],
                        monthly_income=arguments["monthly_income"],
                        monthly_expense=arguments["monthly_expense"],
                        monthly_burn=arguments.get("monthly_burn"),
                        scenarios=arguments.get("scenarios"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "cashflow_simulate_life_event":
                    event_type = arguments["event_type"]
                    if on_event:
                        on_event("quant", f"Simulating life event: {event_type}", "tools", {"event_type": event_type})
                    result = self._quant.cashflow_engine.simulate_life_event(
                        event_type=event_type,
                        liquid_assets=arguments["liquid_assets"],
                        monthly_income=arguments["monthly_income"],
                        monthly_expense=arguments["monthly_expense"],
                        event_params=arguments.get("event_params"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "cashflow_bankruptcy_prob":
                    if on_event:
                        on_event("quant", "Running Monte Carlo bankruptcy simulation", "tools", {
                            "simulations": arguments.get("num_simulations", 10000),
                        })
                    result = self._quant.cashflow_engine.calculate_bankruptcy_probability(
                        liquid_assets=arguments["liquid_assets"],
                        monthly_income=arguments["monthly_income"],
                        monthly_expense=arguments["monthly_expense"],
                        num_simulations=arguments.get("num_simulations", 10000),
                        months=arguments.get("months", 120),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_portfolio_analysis":
                    if on_event:
                        on_event("quant", "Analyzing portfolio risk metrics", "tools", None)
                    historical_returns = _to_dataframe(arguments["historical_returns"])
                    result = self._quant.risk_model_engine.calculate_portfolio_risk(
                        holdings=arguments["holdings"],
                        historical_returns=historical_returns,
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_optimize_allocation":
                    objective = arguments.get("objective", "risk_parity")
                    if on_event:
                        on_event("quant", f"Optimizing allocation: {objective}", "tools", {"objective": objective})
                    historical_returns = _to_dataframe(arguments["historical_returns"])
                    result = self._quant.risk_model_engine.optimize_allocation(
                        holdings=arguments["holdings"],
                        historical_returns=historical_returns,
                        objective=objective,
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_stress_test":
                    scenario = arguments["scenario"]
                    if on_event:
                        on_event("quant", f"Running stress test: {scenario}", "tools", {"scenario": scenario})
                    result = await self._quant.risk_model_engine.run_stress_test(
                        holdings=arguments["holdings"],
                        scenario=scenario,
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_analyze_drawdown":
                    scenario = arguments.get("scenario", "2020_covid")
                    if on_event:
                        on_event("quant", f"Analyzing drawdown scenario: {scenario}", "tools", {"scenario": scenario})
                    result = await self._quant.risk_model_engine.analyze_historical_drawdown(
                        portfolio_holdings=arguments["portfolio_holdings"],
                        current_net_worth=arguments["current_net_worth"],
                        current_liquid_assets=arguments["current_liquid_assets"],
                        scenario=scenario,
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "valuation_debt_score":
                    if on_event:
                        on_event("quant", "Calculating comprehensive debt score", "tools", None)
                    result = self._quant.valuation_engine.calculate_comprehensive_debt_score(
                        mortgage_principal=arguments["mortgage_principal"],
                        mortgage_rate=arguments["mortgage_rate"],
                        mortgage_term_years=arguments["mortgage_term_years"],
                        other_debt_monthly=arguments["other_debt_monthly"],
                        monthly_income=arguments["monthly_income"],
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "valuation_prepay_vs_invest":
                    if on_event:
                        on_event("quant", "Comparing prepayment vs investment", "tools", {
                            "prepay_amount": arguments["prepay_amount"],
                        })
                    result = self._quant.valuation_engine.compare_prepay_vs_invest(
                        prepay_amount=arguments["prepay_amount"],
                        mortgage_rate=arguments["mortgage_rate"],
                        expected_return=arguments["expected_return"],
                        years=arguments["years"],
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "market_fx_rates":
                    base_currency = arguments.get("base_currency", "HKD")
                    if on_event:
                        on_event("quant", f"Fetching FX rates (base: {base_currency})", "tools", None)
                    raw_rates = await self._quant.market_data_engine.get_fx_rates(
                        base_currency=base_currency
                    )
                    # Wrap in structured format with cross-pair keys for inject_from compatibility
                    # Raw: {"USD": 0.128} (1 HKD = 0.128 USD)
                    # Structured: {"rates": {"USD_HKD": 7.81, "HKD_USD": 0.128}, "base_currency": "HKD"}
                    structured_rates: dict[str, float] = {}
                    for currency, rate in (raw_rates or {}).items():
                        # Forward: base→currency (e.g., HKD_USD = 0.128)
                        structured_rates[f"{base_currency}_{currency}"] = round(rate, 6)
                        # Reverse: currency→base (e.g., USD_HKD = 7.8125)
                        if rate > 0:
                            structured_rates[f"{currency}_{base_currency}"] = round(1 / rate, 6)
                    output = {
                        "base_currency": base_currency,
                        "rates": structured_rates,
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "market_macro_indicators":
                    if on_event:
                        on_event("quant", "Fetching macro indicators", "tools", None)
                    result = await self._quant.market_data_engine.get_macro_indicators()
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "market_historical_returns":
                    tickers = arguments["tickers"]
                    period = arguments.get("period", "5y")
                    if on_event:
                        on_event("quant", f"Fetching {period} historical returns: {', '.join(tickers[:3])}...", "tools", None)
                    result = await self._quant.market_data_engine.get_historical_returns(
                        tickers=tickers,
                        period=period,
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "scoring_anomaly_detection":
                    if on_event:
                        on_event("quant", "Detecting anomalies in data", "tools", None)
                    result = self._quant.scoring_engine.detect_anomalies(
                        values=arguments["values"],
                        z_threshold=arguments.get("z_threshold", 2.5),
                        labels=arguments.get("labels"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "scoring_burn_stats":
                    if on_event:
                        on_event("quant", "Calculating burn statistics", "tools", None)
                    result = self._quant.scoring_engine.calculate_burn_stats(
                        arguments["burn_series"]
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "quant_eval_formula":
                    from vestry.mcp_servers.quant.calc import FormulaError, safe_eval

                    formulas = arguments.get("formulas", [])
                    extra_context = arguments.get("extra_context", {})

                    if on_event:
                        on_event("quant", f"Evaluating {len(formulas)} formula(s)", "tools", None)

                    # Fetch balance data once for all formulas
                    net_worth_data = await self._quant.sql_repo.get_net_worth(
                        avg_monthly_expense=0.0,
                    )
                    fs = net_worth_data.get("financial_structure", {})
                    context: dict[str, float] = {
                        "net_worth": float(net_worth_data.get("net_worth", 0)),
                        "total_assets": float(net_worth_data.get("total_assets", 0)),
                        "total_liabilities": float(net_worth_data.get("total_liabilities", 0)),
                        "liquid_assets": float(fs.get("liquid_assets", 0)),
                    }
                    # Financial structure fields
                    for key in (
                        "mortgage_debt", "other_debt", "operational_net_worth",
                        "liquidity_coverage_months",
                    ):
                        val = fs.get(key)
                        if val is not None:
                            try:
                                context[key] = float(val)
                            except (TypeError, ValueError):
                                pass
                    # Merge extra context (e.g. ground-truth registry values)
                    for k, v in extra_context.items():
                        try:
                            context[k] = float(v)
                        except (TypeError, ValueError):
                            pass

                    # Evaluate each formula
                    results: list[dict[str, Any]] = []
                    for item in formulas:
                        if not isinstance(item, dict):
                            continue
                        formula_str = item.get("formula")
                        expected = item.get("expected")
                        label = item.get("label", "")

                        if not formula_str or not isinstance(formula_str, str):
                            results.append({
                                "formula": formula_str,
                                "ok": False,
                                "error": "Missing or invalid formula",
                            })
                            continue

                        try:
                            computed = safe_eval(formula_str, context)
                        except FormulaError as e:
                            results.append({
                                "formula": formula_str,
                                "label": label,
                                "ok": False,
                                "error": str(e),
                            })
                            continue

                        entry: dict[str, Any] = {
                            "formula": formula_str,
                            "label": label,
                            "ok": True,
                            "computed": round(computed, 6),
                        }
                        # If expected provided, compute match info
                        if expected is not None:
                            try:
                                exp = float(expected)
                                if exp != 0:
                                    rel_err = abs(computed - exp) / abs(exp)
                                else:
                                    rel_err = abs(computed)
                                entry["expected"] = exp
                                entry["rel_error"] = round(rel_err, 6)
                                entry["match"] = rel_err <= 0.02  # 2% tolerance
                            except (TypeError, ValueError):
                                pass
                        results.append(entry)

                    output = {
                        "results": results,
                        "context_snapshot": {k: round(v, 2) for k, v in list(context.items())[:20]},
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case _:
                    return ToolResult(
                        name=tool_name,
                        ok=False,
                        error=f"Unknown tool: {tool_name}",
                    )

        except Exception as exc:
            logger.exception("quant_mcp_tool_failed", tool=tool_name, error=str(exc))
            return ToolResult(name=tool_name, ok=False, error=str(exc))


def _to_dataframe(data: dict[str, Any]):
    import pandas as pd

    if isinstance(data, pd.DataFrame):
        return data
    if isinstance(data, dict):
        return pd.DataFrame(data)
    raise ValueError("historical_returns must be a dict or DataFrame")
