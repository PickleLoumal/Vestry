"""
Buy vs Rent Decision Graph.

Implements the Buy vs Rent decision tree from the strategic report:
1. Scout gathers macro data (price-to-rent ratio, mortgage rates, property tax)
2. Quant runs Monte Carlo simulations comparing scenarios
3. Strategist synthesizes with value alignment

Flow:
    start -> scout_macro -> quant_simulate -> strategist_synthesize -> end

Output: StrategicSimulationMatrix schema
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal

from langgraph.graph import END, StateGraph

from vestry.logging import get_logger
from vestry.orchestrator.graphs.state import (
    AgentState,
    NodeResult,
    QuantData,
    ScoutData,
    StateStatus,
    StrategistData,
)
from vestry.presentation.schemas.contracts import (
    ResponseType,
)

logger = get_logger(__name__)

# =============================================================================
# Node Functions
# =============================================================================


async def route_entry(state: AgentState) -> AgentState:
    """
    Entry node: Initialize state for Buy vs Rent analysis.
    """
    logger.info(
        "buyrent_graph_entry",
        query=state.get("user_query", "")[:100],
        session_id=state.get("session_id"),
    )

    state["status"] = StateStatus.GATHERING
    state["executed_nodes"] = state.get("executed_nodes", []) + ["route_entry"]

    return state


async def scout_macro(state: AgentState) -> AgentState:
    """
    Scout Node: Gather macro economic data for housing decision.

    Data to collect:
    - Price-to-Rent ratio for target area
    - Current 30-year fixed mortgage rate
    - Property tax rates
    - Historical appreciation rates
    - User's expected residency duration
    """
    start = time.perf_counter()

    try:
        scout_data: ScoutData = {
            "market_data": {
                "price_to_rent_ratio": None,  # e.g., 20-25 typical
                "mortgage_rate_30yr": None,  # e.g., 6.5%
                "property_tax_rate": None,  # e.g., 1.2%
                "historical_appreciation_5yr": None,  # e.g., 3%
                "maintenance_cost_pct": None,  # e.g., 1%
            },
            "account_data": {
                "available_down_payment": None,
                "monthly_income": None,
                "current_rent": None,
                "expected_residency_years": None,  # Key variable
            },
            "external_research": {
                "area_growth_outlook": None,
                "rental_market_tightness": None,
            },
            "raw_context": "",
        }

        state["scout_data"] = scout_data
        state["status"] = StateStatus.COMPUTING

        duration = int((time.perf_counter() - start) * 1000)

        state["node_results"] = state.get("node_results", []) + [
            NodeResult(
                success=True,
                node_name="scout_macro",
                data={"collected_fields": list(scout_data.get("market_data", {}).keys())},
                duration_ms=duration,
            )
        ]
        state["executed_nodes"] = state.get("executed_nodes", []) + ["scout_macro"]

        logger.info(
            "scout_macro_complete",
            duration_ms=duration,
        )

    except Exception as e:
        logger.exception("scout_macro_failed", error=str(e))
        state["errors"] = state.get("errors", []) + [f"Scout failed: {e}"]
        state["last_error"] = str(e)
        state["status"] = StateStatus.FAILED

    return state


async def quant_simulate(state: AgentState) -> AgentState:
    """
    Quant Node: Run Monte Carlo simulations for Buy vs Rent.

    Simulations:
    - Scenario A: Buy (down payment + mortgage + maintenance + appreciation)
    - Scenario B: Rent (rent + invest remainder in S&P 500)

    Key Metrics:
    - Net worth at end of simulation horizon
    - Breakeven horizon (when buying starts to outperform)
    - Sensitivity to appreciation rate
    """
    start = time.perf_counter()

    try:
        scout_data = state.get("scout_data", {})

        # TODO: Integrate with actual Quant agent Monte Carlo simulation

        quant_data: QuantData = {
            "metrics": {
                "simulation_horizon_years": 10,
                "monte_carlo_iterations": 1000,
                "breakeven_year": None,  # When buying starts outperforming
                "buy_wins_probability": None,  # % of paths where buying wins
            },
            "simulations": {
                "scenario_buy": {
                    "id": "A",
                    "name": "购房方案",
                    "net_worth_median": None,
                    "net_worth_p10": None,
                    "net_worth_p90": None,
                    "liquidity_score": None,  # 0-100
                    "risk_level": "medium",
                    "key_assumptions": [
                        "30年固定利率贷款",
                        "房屋年增值率3%",
                        "维护成本占房价1%/年",
                    ],
                },
                "scenario_rent": {
                    "id": "B",
                    "name": "租房+投资方案",
                    "net_worth_median": None,
                    "net_worth_p10": None,
                    "net_worth_p90": None,
                    "liquidity_score": None,
                    "risk_level": "medium",
                    "key_assumptions": [
                        "首付资金投资S&P 500",
                        "股市年化收益7%",
                        "租金年增长2%",
                    ],
                },
            },
            "calculations": {
                "crossover_point": None,  # "Year 8"
                "break_even_appreciation_rate": None,  # "3.8%"
            },
            "recommendations": [],
        }

        # Decision logic (placeholder)
        # if breakeven > 7 years AND expected_residency < 5 years:
        #     recommend RENT
        # if buy_wins_probability > 60%:
        #     recommend BUY

        state["quant_data"] = quant_data
        state["status"] = StateStatus.SYNTHESIZING

        duration = int((time.perf_counter() - start) * 1000)

        state["node_results"] = state.get("node_results", []) + [
            NodeResult(
                success=True,
                node_name="quant_simulate",
                data={
                    "scenarios_simulated": 2,
                    "iterations": quant_data.get("metrics", {}).get("monte_carlo_iterations"),
                },
                duration_ms=duration,
            )
        ]
        state["executed_nodes"] = state.get("executed_nodes", []) + ["quant_simulate"]

        logger.info(
            "quant_simulate_complete",
            duration_ms=duration,
        )

    except Exception as e:
        logger.exception("quant_simulate_failed", error=str(e))
        state["errors"] = state.get("errors", []) + [f"Quant failed: {e}"]
        state["last_error"] = str(e)
        state["status"] = StateStatus.FAILED

    return state


async def strategist_synthesize(state: AgentState) -> AgentState:
    """
    Strategist Node: Generate Strategic Simulation Matrix output.

    Synthesizes Quant simulation results with user values and context.
    Produces the StrategicSimulationMatrix schema.
    """
    start = time.perf_counter()

    try:
        quant_data = state.get("quant_data", {})
        simulations = quant_data.get("simulations", {})
        calculations = quant_data.get("calculations", {})

        # Build scenarios for output
        scenarios = []

        buy_sim = simulations.get("scenario_buy", {})
        scenarios.append(
            {
                "scenario_id": buy_sim.get("id", "A"),
                "scenario_name": buy_sim.get("name", "购房方案"),
                "description": "购买房产并长期持有",
                "outcome": {
                    "net_worth_outcome": {
                        "amount": buy_sim.get("net_worth_median"),
                        "currency": "HKD",
                    },
                    "liquidity_score": buy_sim.get("liquidity_score", 40),
                    "risk_level": buy_sim.get("risk_level", "medium"),
                    "key_assumptions": buy_sim.get("key_assumptions", []),
                },
            }
        )

        rent_sim = simulations.get("scenario_rent", {})
        scenarios.append(
            {
                "scenario_id": rent_sim.get("id", "B"),
                "scenario_name": rent_sim.get("name", "租房+投资方案"),
                "description": "继续租房，将首付资金投资于市场",
                "outcome": {
                    "net_worth_outcome": {
                        "amount": rent_sim.get("net_worth_median"),
                        "currency": "HKD",
                    },
                    "liquidity_score": rent_sim.get("liquidity_score", 85),
                    "risk_level": rent_sim.get("risk_level", "medium"),
                    "key_assumptions": rent_sim.get("key_assumptions", []),
                },
            }
        )

        strategist_data: StrategistData = {
            "response_type": ResponseType.SIMULATION_MATRIX,
            "structured_output": {
                "response_type": "simulation_matrix",
                "simulation_title": "10年期居住方案财富模拟 (Buy vs Rent)",
                "simulation_horizon": "10 years",
                "scenarios": scenarios,
                "decision_metrics": {
                    "crossover_point": calculations.get("crossover_point", "Year 8 (第8年起买房开始跑赢)"),
                    "break_even_horizon": calculations.get("break_even_appreciation_rate", "3.8%"),
                    "recommended_scenario": "B",  # Placeholder
                    "confidence_level": 65,
                },
                "sensitivity_analysis": [
                    {
                        "variable": "房屋年增值率",
                        "base_value": "3%",
                        "impact_statement": "若房屋年增值率从3%上升至5%，买房方案将在第4年反超。",
                    },
                    {
                        "variable": "居住年限",
                        "base_value": "5年",
                        "impact_statement": "若计划居住超过8年，买房方案优势更明显。",
                    },
                ],
                "monte_carlo_iterations": quant_data.get("metrics", {}).get("monte_carlo_iterations", 1000),
                "data_sources": ["market_rates", "property_data", "investment_returns"],
            },
            "narrative": "虽然买房能带来归属感，但数据表明，租房并将首付投资于指数基金，十年后您的净资产可能更高，且保持了职业流动的灵活性。",
        }

        state["strategist_data"] = strategist_data
        state["final_response"] = strategist_data.get("structured_output")
        state["status"] = StateStatus.COMPLETED

        duration = int((time.perf_counter() - start) * 1000)

        state["node_results"] = state.get("node_results", []) + [
            NodeResult(
                success=True,
                node_name="strategist_synthesize",
                data={"response_type": "simulation_matrix", "scenarios": len(scenarios)},
                duration_ms=duration,
            )
        ]
        state["executed_nodes"] = state.get("executed_nodes", []) + ["strategist_synthesize"]

        logger.info(
            "strategist_synthesize_complete",
            duration_ms=duration,
            response_type="simulation_matrix",
        )

    except Exception as e:
        logger.exception("strategist_synthesize_failed", error=str(e))
        state["errors"] = state.get("errors", []) + [f"Strategist failed: {e}"]
        state["last_error"] = str(e)
        state["status"] = StateStatus.FAILED

    return state


# =============================================================================
# Graph Builder
# =============================================================================


def build_buyrent_graph() -> StateGraph:
    """
    Build the Buy vs Rent decision graph.

    Returns:
        Compiled LangGraph StateGraph
    """
    graph = StateGraph(AgentState)

    # Add nodes
    graph.add_node("entry", route_entry)
    graph.add_node("scout", scout_macro)
    graph.add_node("quant", quant_simulate)
    graph.add_node("strategist", strategist_synthesize)

    # Linear flow for Buy vs Rent (no Guardian needed for this decision type)
    graph.set_entry_point("entry")
    graph.add_edge("entry", "scout")
    graph.add_edge("scout", "quant")
    graph.add_edge("quant", "strategist")
    graph.add_edge("strategist", END)

    return graph.compile()


# Compiled graph instance
buyrent_graph = build_buyrent_graph()

