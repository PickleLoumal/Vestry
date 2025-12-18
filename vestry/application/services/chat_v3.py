"""
Chat Analysis Service v3.0 - Semantic Router & LangGraph Integration.

Major upgrade from v2.1:
- Uses SemanticRouter for intent classification (Voyage AI embeddings)
- Routes to specialized LangGraph decision graphs based on intent
- Supports multiple output templates (TacticalAction, Simulation, DeepContext)
- Maintains backward compatibility with v2.1 API

Architecture:
1. Quick Reply Check (instant responses for greetings)
2. Semantic Routing (intent classification via embeddings)
3. Graph Selection (RSU, BuyRent, or General)
4. Graph Execution (LangGraph state machine)
5. Response Formatting (schema-based output)
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator import (
    RouteResult,
    detect_quick_reply,
    get_semantic_router,
)
from vestry.orchestrator.graphs import (
    AgentState,
    StateStatus,
    buyrent_graph,
    create_initial_state,
    rsu_graph,
)
from vestry.orchestrator.taxonomy import IntentDomain
from vestry.presentation.schemas.contracts import ResponseType

logger = get_logger(__name__)


class ChatAnalysisServiceV3:
    """
    Chat Analysis Service v3.0.

    Uses semantic routing and LangGraph for structured decision flows.
    Falls back to general pipeline for unmatched intents.
    """

    def __init__(self):
        """Initialize the service."""
        self._router_initialized = False

    async def _ensure_router_initialized(self) -> None:
        """Lazily initialize the semantic router."""
        if not self._router_initialized:
            router = get_semantic_router()
            await router.initialize()
            self._router_initialized = True

    async def stream_chat(
        self,
        query: str,
        session_id: str | None = None,
        memory_context: list[str] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Stream chat analysis with semantic routing.

        Yields NDJSON logs and final result.
        
        Args:
            query: User's natural language query
            session_id: Optional session ID for context
            memory_context: Optional memory from previous sessions
        """
        total_start = time.perf_counter()

        # Phase 0: Quick Reply Detection
        quick_reply = detect_quick_reply(query)
        if quick_reply:
            logger.info(
                "quick_reply_triggered",
                query_type=quick_reply.query_type.value,
            )
            yield json.dumps({
                "type": "log",
                "agent": "System",
                "action": f"Quick reply: {quick_reply.query_type.value}",
            }) + "\n"

            response = {
                "query": query,
                "is_quick_reply": True,
                "query_type": quick_reply.query_type.value,
                "response_type": ResponseType.GENERAL_ADVICE.value,
                "result": {
                    "response_type": "general_advice",
                    "status": "ok",
                    "advice": quick_reply.response,
                    "assessment": {},
                    "tactical_options": [],
                    "data_sources": [],
                },
                "execution_logs": [
                    {"agent": "System", "action": "Quick reply - no analysis needed"}
                ],
            }
            yield json.dumps({"type": "result", "data": response}) + "\n"
            return

        # Phase 1: Initialize Router
        await self._ensure_router_initialized()
        yield json.dumps({
            "type": "log",
            "agent": "System",
            "action": "Semantic router ready",
        }) + "\n"

        # Phase 2: Semantic Routing
        router = get_semantic_router()
        route_start = time.perf_counter()

        route_result = await router.route(query)
        route_duration = int((time.perf_counter() - route_start) * 1000)

        yield json.dumps({
            "type": "log",
            "agent": "Router",
            "action": f"Intent: {route_result.intent.code} (confidence: {route_result.confidence:.2f})",
        }) + "\n"

        logger.info(
            "semantic_route_complete",
            intent=route_result.intent.code,
            domain=route_result.intent.domain.value,
            confidence=route_result.confidence,
            duration_ms=route_duration,
        )

        # Phase 3: Create Initial State
        state = create_initial_state(
            user_query=query,
            session_id=session_id,
            memory_context=memory_context,
        )
        state["intent"] = route_result.intent
        state["intent_code"] = route_result.intent.code
        state["intent_domain"] = route_result.intent.domain
        state["route_confidence"] = route_result.confidence
        state["output_schema"] = route_result.intent.output_schema
        state["required_agents"] = route_result.intent.required_agents

        yield json.dumps({
            "type": "log",
            "agent": "System",
            "action": f"Output schema: {route_result.intent.output_schema.value}",
        }) + "\n"

        # Phase 4: Select and Execute Graph
        try:
            final_state = await self._execute_graph(
                state=state,
                route_result=route_result,
                log_callback=lambda agent, action: self._emit_log(agent, action),
            )

            # Emit node execution logs
            for node in final_state.get("executed_nodes", []):
                yield json.dumps({
                    "type": "log",
                    "agent": "Graph",
                    "action": f"Node executed: {node}",
                }) + "\n"

        except Exception as e:
            logger.exception("graph_execution_failed", error=str(e))
            yield json.dumps({
                "type": "error",
                "detail": str(e),
            }) + "\n"
            return

        # Phase 5: Build Response
        total_duration = int((time.perf_counter() - total_start) * 1000)

        response = self._build_response(
            query=query,
            state=final_state,
            route_result=route_result,
            total_duration_ms=total_duration,
        )

        yield json.dumps({
            "type": "log",
            "agent": "System",
            "action": f"Complete ({total_duration}ms)",
        }) + "\n"

        yield json.dumps({"type": "result", "data": response}) + "\n"

    async def _execute_graph(
        self,
        state: AgentState,
        route_result: RouteResult,
        log_callback,
    ) -> AgentState:
        """
        Execute the appropriate LangGraph based on intent.

        Args:
            state: Initial agent state
            route_result: Result from semantic router
            log_callback: Callback for logging

        Returns:
            Final state after graph execution
        """
        intent = route_result.intent

        # Select graph based on intent code
        if intent.code == "rsu_vesting_strategy":
            logger.info("executing_rsu_graph")
            result = await rsu_graph.ainvoke(state)
            return result

        elif intent.code == "buy_vs_rent":
            logger.info("executing_buyrent_graph")
            result = await buyrent_graph.ainvoke(state)
            return result

        elif intent.code in ("iso_exercise_decision", "tax_loss_harvesting", "concentration_risk"):
            # These could use RSU graph with modifications
            logger.info("executing_rsu_graph_variant", intent=intent.code)
            result = await rsu_graph.ainvoke(state)
            return result

        elif intent.code in ("fire_planning", "savings_projection"):
            # These could use buyrent graph with modifications
            logger.info("executing_simulation_graph", intent=intent.code)
            result = await buyrent_graph.ainvoke(state)
            return result

        else:
            # General fallback - execute minimal graph
            logger.info("executing_general_pipeline", intent=intent.code)
            return await self._execute_general_pipeline(state)

    async def _execute_general_pipeline(self, state: AgentState) -> AgentState:
        """
        Execute general pipeline for intents without specialized graphs.

        This is a simplified version that doesn't use LangGraph.
        Will be replaced with a general_graph in future.
        """
        # Import here to avoid circular imports
        from vestry.agents.quant.agent import QuantAgent
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.strategist import StrategistAgent

        state["status"] = StateStatus.GATHERING
        state["executed_nodes"] = ["general_entry"]

        try:
            # Initialize agents
            scout = ScoutAgent()
            quant = QuantAgent()
            strategist = StrategistAgent()

            # Gather context
            state["status"] = StateStatus.GATHERING
            memory_items = scout.memory.query(state["user_query"], n_results=3)
            memory_context = [item.content for item in memory_items]

            state["memory_context"] = memory_context
            state["executed_nodes"].append("scout_memory")

            # Get account schema
            account_schema = await quant.get_account_schema_summary()
            state["account_schema"] = account_schema
            state["executed_nodes"].append("quant_schema")

            # Execute analysis
            state["status"] = StateStatus.COMPUTING
            quant_result = await quant.deep_scan()

            state["quant_data"] = {
                "metrics": quant_result.model_dump() if hasattr(quant_result, "model_dump") else {},
            }
            state["executed_nodes"].append("quant_analyze")

            # Synthesize
            state["status"] = StateStatus.SYNTHESIZING
            strat_result = await strategist.synthesize(
                scout={},
                quant=state["quant_data"].get("metrics", {}),
                issues=[],
                user_query=state["user_query"],
            )

            state["strategist_data"] = {
                "response_type": ResponseType.GENERAL_ADVICE,
                "structured_output": strat_result,
            }
            state["final_response"] = strat_result
            state["executed_nodes"].append("strategist_synthesize")
            state["status"] = StateStatus.COMPLETED

            # Cleanup
            await asyncio.gather(
                scout.close(),
                strategist.close(),
                return_exceptions=True,
            )

        except Exception as e:
            logger.exception("general_pipeline_failed", error=str(e))
            state["status"] = StateStatus.FAILED
            state["last_error"] = str(e)
            state["errors"].append(str(e))

        return state

    def _build_response(
        self,
        query: str,
        state: AgentState,
        route_result: RouteResult,
        total_duration_ms: int,
    ) -> dict[str, Any]:
        """Build the final API response from state."""
        # Get final response or build from strategist data
        final_response = state.get("final_response")

        if final_response is None:
            strategist_data = state.get("strategist_data", {})
            final_response = strategist_data.get("structured_output", {
                "response_type": "general_advice",
                "status": "error" if state.get("status") == StateStatus.FAILED else "ok",
                "advice": "Unable to generate analysis.",
                "assessment": {},
                "tactical_options": [],
                "data_sources": [],
            })

        return {
            "query": query,
            "is_quick_reply": False,
            "response_type": route_result.intent.output_schema.value,
            "intent": {
                "code": route_result.intent.code,
                "domain": route_result.intent.domain.value,
                "confidence": route_result.confidence,
            },
            "result": final_response,
            "metadata": {
                "session_id": state.get("session_id"),
                "executed_nodes": state.get("executed_nodes", []),
                "status": state.get("status", StateStatus.COMPLETED).value,
                "total_duration_ms": total_duration_ms,
                "errors": state.get("errors", []),
            },
            "execution_logs": [
                {"agent": "Node", "action": node}
                for node in state.get("executed_nodes", [])
            ],
        }

    @staticmethod
    def _emit_log(agent: str, action: str) -> str:
        """Create a log message JSON."""
        return json.dumps({"type": "log", "agent": agent, "action": action})


# Convenience function for migration
def get_chat_service_v3() -> ChatAnalysisServiceV3:
    """Get a new instance of ChatAnalysisServiceV3."""
    return ChatAnalysisServiceV3()

