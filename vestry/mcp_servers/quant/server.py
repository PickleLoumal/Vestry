"""
Quant MCP server - exposes Quant Agent capabilities as tools.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, Callable, Literal

from pydantic import BaseModel

from vestry.domain.health import DataHealthReport
from vestry.logging import get_logger
from vestry.mcp_servers.base import ToolResult
from vestry.mcp_servers.quant.tools import QUANT_TOOL_SPECS

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent

logger = get_logger(__name__)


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
                    if on_event:
                        on_event("quant", "Running deep financial scan", "tools", None)
                    
                    cash_flow_series = arguments.get("cash_flow_series")
                    if cash_flow_series is not None:
                        if on_event:
                            on_event("quant", "Analyzing provided cash flow data", "tools", {"months": len(cash_flow_series)})
                        report = await self._quant.perform_deep_scan(
                            cash_flow_series=cash_flow_series,
                            current_cash=arguments.get("current_cash", 0.0),
                            cash_flow_months=arguments.get("cash_flow_months", 12),
                            shock_income_drop_pct=arguments.get(
                                "shock_income_drop_pct", 0.2
                            ),
                            shock_expense_increase_pct=arguments.get(
                                "shock_expense_increase_pct", 0.15
                            ),
                            fx_rates=arguments.get("fx_rates"),
                        )
                        output = {"report": report.model_dump(), "health": _health_to_dict(DataHealthReport.healthy())}
                    else:
                        if on_event:
                            on_event("quant", "Fetching transaction data from Firefly", "tools", None)
                        # Lazy import to avoid circular dependency
                        from vestry.orchestrator.models import QuantDirectives
                        directives = QuantDirectives(analysis_mode="deep_scan")
                        if on_event:
                            on_event("quant", "Connecting to Firefly SQL", "tools", None)
                        result = await self._quant.execute_with_health(directives)
                        if on_event:
                            on_event("quant", f"Analysis complete: {result.health.status.value}", "tools", {
                                "status": result.health.status.value,
                            })
                        output = {
                            "report": result.report.model_dump(),
                            "health": _health_to_dict(result.health),
                        }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_simulate_spending":
                    expense_amount = arguments["expense_amount"]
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
                        on_event("quant", f"Simulation complete: {report.simulation.status}", "tools", {
                            "status": report.simulation.status,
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

                case "cashflow_simulate_discrete_expense":
                    expense_amount = arguments["expense_amount"]
                    if on_event:
                        on_event("quant", f"Simulating discrete expense: {expense_amount:,.0f}", "tools", None)
                    result = self._quant.cashflow_engine.simulate_discrete_expense(
                        current_liquid_assets=arguments["current_liquid_assets"],
                        monthly_burn=arguments["monthly_burn"],
                        expense_amount=expense_amount,
                        expense_currency=arguments.get("expense_currency", "HKD"),
                        fx_rate=arguments.get("fx_rate", 1.0),
                        safety_margin_pct=arguments.get("safety_margin_pct", 0.05),
                        monthly_expense=arguments.get("monthly_expense", 0.0),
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
                    result = await self._quant.market_data_engine.get_fx_rates(
                        base_currency=base_currency
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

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
