"""
RSU Vesting Decision Graph.

Implements the RSU decision tree from the strategic report:
1. Scout gathers stock price, volatility, vesting schedule, cash reserves
2. Quant calculates concentration risk, tax impact, liquidity buffer
3. Guardian checks wash sale rule, compliance
4. Strategist synthesizes recommendation

Flow:
    start -> scout_gather -> quant_analyze -> guardian_audit -> strategist_output -> end
                                  |                  |
                                  v                  v
                           [insufficient data] -> ask_clarification
                           [compliance blocked] -> blocked_response
"""

from __future__ import annotations

from typing import Literal

from langgraph.graph import END, StateGraph

from vestry.logging import get_logger
from vestry.orchestrator.graphs.state import (
    AgentState,
    GuardianData,
    NodeResult,
    QuantData,
    ScoutData,
    StateStatus,
    StrategistData,
)
from vestry.presentation.schemas.contracts import (
    ComplianceAudit,
    ResponseType,
)

logger = get_logger(__name__)

# =============================================================================
# Node Functions
# =============================================================================


async def route_entry(state: AgentState) -> AgentState:
    """
    Entry node: Initialize state for RSU processing.
    """
    logger.info(
        "rsu_graph_entry",
        query=state.get("user_query", "")[:100],
        session_id=state.get("session_id"),
    )

    state["status"] = StateStatus.GATHERING
    state["executed_nodes"] = state.get("executed_nodes", []) + ["route_entry"]

    return state


async def scout_gather(state: AgentState) -> AgentState:
    """
    Scout Node: Gather market data, vesting schedule, and cash position.

    Data to collect:
    - Current stock price and volatility (Beta)
    - Vesting schedule from user context
    - Current cash reserves from Firefly
    - Analyst ratings (optional)
    """
    import time

    start = time.perf_counter()

    try:
        # TODO: Integrate with actual Scout agent
        # For now, create placeholder data structure

        scout_data: ScoutData = {
            "market_data": {
                "stock_price": None,  # To be filled by Scout
                "volatility_beta": None,
                "analyst_rating": None,
                "pe_ratio": None,
            },
            "account_data": {
                "vesting_schedule": [],  # List of upcoming vests
                "current_holdings_shares": None,
                "current_holdings_value": None,
                "cash_reserves": None,
            },
            "raw_context": "",
        }

        state["scout_data"] = scout_data
        state["status"] = StateStatus.COMPUTING

        duration = int((time.perf_counter() - start) * 1000)

        state["node_results"] = state.get("node_results", []) + [
            NodeResult(
                success=True,
                node_name="scout_gather",
                data={"collected_fields": list(scout_data.get("market_data", {}).keys())},
                duration_ms=duration,
            )
        ]
        state["executed_nodes"] = state.get("executed_nodes", []) + ["scout_gather"]

        logger.info(
            "scout_gather_complete",
            duration_ms=duration,
        )

    except Exception as e:
        logger.exception("scout_gather_failed", error=str(e))
        state["errors"] = state.get("errors", []) + [f"Scout failed: {e}"]
        state["last_error"] = str(e)
        state["status"] = StateStatus.FAILED

    return state


async def quant_analyze(state: AgentState) -> AgentState:
    """
    Quant Node: Perform RSU-specific calculations.

    Calculations:
    1. Concentration Risk Score = (Asset_Value / Net_Worth) * Volatility
    2. Tax Impact Simulation (Sell-to-Cover vs Hold-All)
    3. Liquidity Buffer Check (6-month runway)
    """
    import time

    start = time.perf_counter()

    try:
        scout_data = state.get("scout_data", {})

        # TODO: Integrate with actual Quant agent
        # Placeholder calculation structure

        quant_data: QuantData = {
            "metrics": {
                "concentration_risk_score": None,  # 0-100
                "concentration_threshold_exceeded": False,
                "marginal_tax_rate_federal": None,
                "marginal_tax_rate_state": None,
                "marginal_tax_rate_fica": None,
            },
            "simulations": {
                "sell_to_cover": {
                    "shares_sold": None,
                    "cash_after_tax": None,
                    "shares_remaining": None,
                },
                "hold_all": {
                    "tax_liability": None,
                    "cash_needed": None,
                    "shares_remaining": None,
                },
            },
            "calculations": {
                "liquidity_buffer_months": None,
                "liquidity_sufficient": None,
                "recommended_action": None,  # "sell", "hold", "partial_sell"
            },
            "recommendations": [],
        }

        # Decision logic (to be implemented with real data)
        # if concentration_risk > 15%: recommend "sell"
        # if liquidity_buffer < 6 months: recommend "sell"
        # else: recommend based on tax efficiency

        state["quant_data"] = quant_data
        state["status"] = StateStatus.AUDITING

        duration = int((time.perf_counter() - start) * 1000)

        state["node_results"] = state.get("node_results", []) + [
            NodeResult(
                success=True,
                node_name="quant_analyze",
                data={"metrics_computed": list(quant_data.get("metrics", {}).keys())},
                duration_ms=duration,
            )
        ]
        state["executed_nodes"] = state.get("executed_nodes", []) + ["quant_analyze"]

        logger.info(
            "quant_analyze_complete",
            duration_ms=duration,
        )

    except Exception as e:
        logger.exception("quant_analyze_failed", error=str(e))
        state["errors"] = state.get("errors", []) + [f"Quant failed: {e}"]
        state["last_error"] = str(e)
        state["status"] = StateStatus.FAILED

    return state


async def guardian_audit(state: AgentState) -> AgentState:
    """
    Guardian Node: Compliance verification.

    Checks:
    1. Wash Sale Rule: Any purchases in past 30 days?
    2. Data Validation: Are Quant's tax rates current?
    3. Disclosure: SEC Rule 144 applicability?
    """
    import time
    from datetime import datetime

    start = time.perf_counter()

    try:
        # TODO: Integrate with actual Guardian agent

        guardian_data: GuardianData = {
            "audit": ComplianceAudit(
                guardian_verified=True,
                verification_timestamp=datetime.now(),
                disclaimer_codes=["SEC_RULE_144"],
                warnings=[],
                blocked=False,
                block_reason=None,
            ),
            "warnings": [],
            "blocked": False,
            "block_reason": None,
        }

        # Placeholder wash sale check
        # if wash_sale_detected:
        #     guardian_data["audit"].warnings.append("Wash sale rule may apply")
        #     guardian_data["warnings"].append("Wash sale detected in past 30 days")

        state["guardian_data"] = guardian_data
        state["status"] = StateStatus.SYNTHESIZING

        duration = int((time.perf_counter() - start) * 1000)

        state["node_results"] = state.get("node_results", []) + [
            NodeResult(
                success=True,
                node_name="guardian_audit",
                data={
                    "verified": guardian_data.get("audit", {}).guardian_verified
                    if guardian_data.get("audit")
                    else False,
                    "warnings_count": len(guardian_data.get("warnings", [])),
                },
                duration_ms=duration,
            )
        ]
        state["executed_nodes"] = state.get("executed_nodes", []) + ["guardian_audit"]

        logger.info(
            "guardian_audit_complete",
            duration_ms=duration,
            blocked=guardian_data.get("blocked", False),
        )

    except Exception as e:
        logger.exception("guardian_audit_failed", error=str(e))
        state["errors"] = state.get("errors", []) + [f"Guardian failed: {e}"]
        state["last_error"] = str(e)
        state["status"] = StateStatus.FAILED

    return state


async def strategist_output(state: AgentState) -> AgentState:
    """
    Strategist Node: Generate final structured output.

    Output: TacticalActionProtocol schema with:
    - Summary card (headline, urgency, rationale)
    - Quantitative impact (cash flow, tax, opportunity cost)
    - Execution plan (step-by-step actions)
    - Compliance audit (from Guardian)
    """
    import time
    import uuid

    start = time.perf_counter()

    try:
        quant_data = state.get("quant_data", {})
        guardian_data = state.get("guardian_data", {})

        # TODO: Integrate with actual Strategist agent

        strategist_data: StrategistData = {
            "response_type": ResponseType.TACTICAL_ACTION,
            "structured_output": {
                "response_type": "tactical_action",
                "decision_id": str(uuid.uuid4()),
                "intent": "RSU_VESTING",
                "summary_card": {
                    "headline": "建议：卖出以覆盖税费 (Sell-to-Cover)",
                    "urgency_level": "medium",
                    "primary_rationale": "基于当前市场状况和您的财务需求分析",
                },
                "quantitative_impact": {
                    "cash_inflow_estimate": None,
                    "tax_liability_reserved": None,
                    "opportunity_cost": None,
                },
                "execution_plan": [
                    {
                        "step_number": 1,
                        "action": "审查归属日期和股数",
                        "details": "确认即将归属的RSU数量和日期",
                    },
                    {
                        "step_number": 2,
                        "action": "选择处置策略",
                        "details": "在经纪账户中选择'卖出以覆盖税费'选项",
                    },
                    {
                        "step_number": 3,
                        "action": "记录税务影响",
                        "details": "保留交易记录用于年度报税",
                    },
                ],
                "compliance_audit": guardian_data.get("audit"),
                "data_sources": ["market_data", "account_data"],
            },
            "narrative": "",
        }

        state["strategist_data"] = strategist_data
        state["final_response"] = strategist_data.get("structured_output")
        state["status"] = StateStatus.COMPLETED

        duration = int((time.perf_counter() - start) * 1000)

        state["node_results"] = state.get("node_results", []) + [
            NodeResult(
                success=True,
                node_name="strategist_output",
                data={"response_type": "tactical_action"},
                duration_ms=duration,
            )
        ]
        state["executed_nodes"] = state.get("executed_nodes", []) + ["strategist_output"]

        logger.info(
            "strategist_output_complete",
            duration_ms=duration,
            response_type="tactical_action",
        )

    except Exception as e:
        logger.exception("strategist_output_failed", error=str(e))
        state["errors"] = state.get("errors", []) + [f"Strategist failed: {e}"]
        state["last_error"] = str(e)
        state["status"] = StateStatus.FAILED

    return state


# =============================================================================
# Conditional Edges
# =============================================================================


def should_continue_after_scout(state: AgentState) -> Literal["quant", "clarify"]:
    """Determine next step after Scout."""
    scout_data = state.get("scout_data", {})

    # Check if we have minimum required data
    market_data = scout_data.get("market_data", {})
    if market_data.get("stock_price") is None:
        # In real implementation, might ask for clarification
        # For now, continue anyway
        pass

    return "quant"


def should_continue_after_guardian(state: AgentState) -> Literal["strategist", "blocked"]:
    """Determine next step after Guardian audit."""
    guardian_data = state.get("guardian_data", {})

    if guardian_data.get("blocked", False):
        return "blocked"

    return "strategist"


# =============================================================================
# Graph Builder
# =============================================================================


def build_rsu_graph() -> StateGraph:
    """
    Build the RSU vesting decision graph.

    Returns:
        Compiled LangGraph StateGraph
    """
    # Create graph with AgentState
    graph = StateGraph(AgentState)

    # Add nodes
    graph.add_node("entry", route_entry)
    graph.add_node("scout", scout_gather)
    graph.add_node("quant", quant_analyze)
    graph.add_node("guardian", guardian_audit)
    graph.add_node("strategist", strategist_output)

    # Add edges
    graph.set_entry_point("entry")
    graph.add_edge("entry", "scout")

    # Conditional: Scout -> Quant or Clarify
    graph.add_conditional_edges(
        "scout",
        should_continue_after_scout,
        {
            "quant": "quant",
            "clarify": END,  # Would go to clarification node in full impl
        },
    )

    graph.add_edge("quant", "guardian")

    # Conditional: Guardian -> Strategist or Blocked
    graph.add_conditional_edges(
        "guardian",
        should_continue_after_guardian,
        {
            "strategist": "strategist",
            "blocked": END,  # Would go to blocked response node
        },
    )

    graph.add_edge("strategist", END)

    return graph.compile()


# Compiled graph instance
rsu_graph = build_rsu_graph()

