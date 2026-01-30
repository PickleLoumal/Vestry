"""
Quant MCP server - exposes Quant Agent capabilities as tools.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any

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

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> ToolResult:
        try:
            match tool_name:
                case "quant_deep_scan":
                    cash_flow_series = arguments.get("cash_flow_series")
                    if cash_flow_series is not None:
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
                        # Lazy import to avoid circular dependency
                        from vestry.orchestrator.models import QuantDirectives
                        directives = QuantDirectives(analysis_mode="deep_scan")
                        result = await self._quant.execute_with_health(directives)
                        output = {
                            "report": result.report.model_dump(),
                            "health": _health_to_dict(result.health),
                        }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_simulate_spending":
                    report = await self._quant.simulate_spending_plan(
                        expense_amount=arguments["expense_amount"],
                        expense_currency=arguments.get("expense_currency", "HKD"),
                        fx_rate=arguments.get("fx_rate", 1.0),
                        safety_margin_pct=arguments.get("safety_margin_pct", 0.05),
                        source=arguments.get("source", "sql"),
                    )
                    output = {
                        "report": report.model_dump(),
                        "health": _health_to_dict(DataHealthReport.healthy()),
                    }
                    return ToolResult(name=tool_name, ok=True, output=output)

                case "quant_analyze_drawdown":
                    result = await self._quant.analyze_historical_drawdown(
                        scenario=arguments.get("scenario", "2020_covid"),
                        use_sql=arguments.get("use_sql", True),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "quant_get_accounts":
                    accounts = await self._quant.get_account_schema_summary()
                    return ToolResult(name=tool_name, ok=True, output=accounts)

                case "cashflow_project_runway":
                    result = self._quant.cashflow_engine.project_runway(
                        liquid_assets=arguments["liquid_assets"],
                        monthly_income=arguments["monthly_income"],
                        monthly_expense=arguments["monthly_expense"],
                        monthly_burn=arguments.get("monthly_burn"),
                        scenarios=arguments.get("scenarios"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "cashflow_simulate_life_event":
                    result = self._quant.cashflow_engine.simulate_life_event(
                        event_type=arguments["event_type"],
                        liquid_assets=arguments["liquid_assets"],
                        monthly_income=arguments["monthly_income"],
                        monthly_expense=arguments["monthly_expense"],
                        event_params=arguments.get("event_params"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "cashflow_bankruptcy_prob":
                    result = self._quant.cashflow_engine.calculate_bankruptcy_probability(
                        liquid_assets=arguments["liquid_assets"],
                        monthly_income=arguments["monthly_income"],
                        monthly_expense=arguments["monthly_expense"],
                        num_simulations=arguments.get("num_simulations", 10000),
                        months=arguments.get("months", 120),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "cashflow_simulate_discrete_expense":
                    result = self._quant.cashflow_engine.simulate_discrete_expense(
                        current_liquid_assets=arguments["current_liquid_assets"],
                        monthly_burn=arguments["monthly_burn"],
                        expense_amount=arguments["expense_amount"],
                        expense_currency=arguments.get("expense_currency", "HKD"),
                        fx_rate=arguments.get("fx_rate", 1.0),
                        safety_margin_pct=arguments.get("safety_margin_pct", 0.05),
                        monthly_expense=arguments.get("monthly_expense", 0.0),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_portfolio_analysis":
                    historical_returns = _to_dataframe(arguments["historical_returns"])
                    result = self._quant.risk_model_engine.calculate_portfolio_risk(
                        holdings=arguments["holdings"],
                        historical_returns=historical_returns,
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_optimize_allocation":
                    historical_returns = _to_dataframe(arguments["historical_returns"])
                    result = self._quant.risk_model_engine.optimize_allocation(
                        holdings=arguments["holdings"],
                        historical_returns=historical_returns,
                        objective=arguments.get("objective", "risk_parity"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_stress_test":
                    result = await self._quant.risk_model_engine.run_stress_test(
                        holdings=arguments["holdings"],
                        scenario=arguments["scenario"],
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "risk_analyze_drawdown":
                    result = await self._quant.risk_model_engine.analyze_historical_drawdown(
                        portfolio_holdings=arguments["portfolio_holdings"],
                        current_net_worth=arguments["current_net_worth"],
                        current_liquid_assets=arguments["current_liquid_assets"],
                        scenario=arguments.get("scenario", "2020_covid"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "valuation_debt_score":
                    result = self._quant.valuation_engine.calculate_comprehensive_debt_score(
                        mortgage_principal=arguments["mortgage_principal"],
                        mortgage_rate=arguments["mortgage_rate"],
                        mortgage_term_years=arguments["mortgage_term_years"],
                        other_debt_monthly=arguments["other_debt_monthly"],
                        monthly_income=arguments["monthly_income"],
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "valuation_prepay_vs_invest":
                    result = self._quant.valuation_engine.compare_prepay_vs_invest(
                        prepay_amount=arguments["prepay_amount"],
                        mortgage_rate=arguments["mortgage_rate"],
                        expected_return=arguments["expected_return"],
                        years=arguments["years"],
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "market_fx_rates":
                    result = await self._quant.market_data_engine.get_fx_rates(
                        base_currency=arguments.get("base_currency", "HKD")
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "market_macro_indicators":
                    result = await self._quant.market_data_engine.get_macro_indicators()
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "market_historical_returns":
                    result = await self._quant.market_data_engine.get_historical_returns(
                        tickers=arguments["tickers"],
                        period=arguments.get("period", "5y"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "scoring_anomaly_detection":
                    result = self._quant.scoring_engine.detect_anomalies(
                        values=arguments["values"],
                        z_threshold=arguments.get("z_threshold", 2.5),
                        labels=arguments.get("labels"),
                    )
                    return ToolResult(name=tool_name, ok=True, output=_normalize_output(result))

                case "scoring_burn_stats":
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
