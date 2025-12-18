"""
Chat Analysis Service v3.1 - Unified Chat Service.

Consolidated from v2.1 and v3.0:
- Semantic routing with Voyage AI embeddings
- LangGraph decision graphs for complex intents
- Spending scenario simulation (from v2.1)
- Full streaming support with execution logs

Architecture:
1. Quick Reply Check (instant responses for greetings)
2. Semantic Routing (intent classification via embeddings)
3. Graph Selection (RSU, BuyRent, Spending, or General)
4. Graph Execution (LangGraph state machine)
5. Response Formatting (schema-based output)
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any

from vestry.logging import get_logger
from vestry.orchestrator import (
    ExecutionPlan,
    Orchestrator,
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
from vestry.orchestrator.models import QuantDirectives, ScoutDirectives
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

    # =========================================================================
    # Spending Scenario Analysis (migrated from v2.1)
    # =========================================================================

    async def stream_spending_scenario(
        self,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str = "HKD",
        portfolio_context: list[str] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Stream analysis of a spending scenario with real-time logs.

        Migrated from ChatAnalysisService v2.1.

        Yields NDJSON strings:
        - {"type": "log", "agent": "...", "action": "..."}
        - {"type": "result", "data": {...}}
        - {"type": "error", "detail": "..."}
        """
        queue: asyncio.Queue = asyncio.Queue()

        async def log(agent: str, action: str):
            await queue.put({"type": "log", "agent": agent, "action": action})

        pipeline_task = asyncio.create_task(
            self._run_spending_pipeline(
                queue,
                log,
                scenario_query,
                proposed_expense,
                expense_currency,
                portfolio_context,
            )
        )

        try:
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=0.5)
                    yield json.dumps(msg) + "\n"

                    if msg.get("type") in ["result", "error"]:
                        break

                except asyncio.TimeoutError:
                    if pipeline_task.done():
                        exc = pipeline_task.exception()
                        if exc:
                            yield json.dumps({"type": "error", "detail": str(exc)}) + "\n"
                        break
                    continue
        finally:
            if not pipeline_task.done():
                pipeline_task.cancel()
                try:
                    await pipeline_task
                except asyncio.CancelledError:
                    pass

    async def _run_spending_pipeline(
        self,
        queue: asyncio.Queue,
        log_func,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str,
        portfolio_context: list[str] | None,
    ):
        """Internal pipeline for spending scenario analysis."""
        from vestry.agents.quant.agent import QuantAgent
        from vestry.agents.quant.models import SpendingSimulationReport
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.strategist import StrategistAgent

        total_start = time.time()
        execution_logs = []

        async def log(agent: str, action: str):
            execution_logs.append({"agent": agent, "action": action})
            await log_func(agent, action)

        await log("System", "Starting analysis pipeline")
        await log("System", f'Query: "{scenario_query[:50]}..."')
        await log("System", f"Expense: {expense_currency} {proposed_expense:,.0f}")

        orchestrator = Orchestrator()
        scout = ScoutAgent()
        quant = QuantAgent()
        strategist = StrategistAgent()

        try:
            # Create execution plan
            plan = await self._create_spending_plan(
                scenario_query=scenario_query,
                proposed_expense=proposed_expense,
                expense_currency=expense_currency,
                portfolio_context=portfolio_context,
            )

            await log("Scout", "Intent parsed")
            if plan.scout_config.target_tickers:
                await log("Scout", f"Target FX: {', '.join(plan.scout_config.target_tickers)}")

            # Parallel execution
            await log("System", "Phase 2: Parallel Data Fetch")

            scout_task = asyncio.create_task(scout.execute(plan.scout_config))
            quant_task = asyncio.create_task(quant.execute(plan.quant_config))

            results = await asyncio.gather(scout_task, quant_task, return_exceptions=True)
            scout_result, quant_result = results

            # Process Scout
            scout_payload = {}
            scout_intel = None
            if not isinstance(scout_result, Exception):
                scout_intel = scout_result
                scout_payload = scout_result.model_dump()
                if scout_result.market_data:
                    await log("Scout", f"Received {len(scout_result.market_data)} FX rate(s)")
            else:
                logger.error("scout_failed", error=str(scout_result))
                await log("Scout", "Market data unavailable")

            # Process Quant
            if isinstance(quant_result, Exception):
                logger.error("quant_failed", error=str(quant_result))
                await log("Quant", "Ledger analysis failed")
                raise quant_result

            # Extract simulation data
            if isinstance(quant_result, SpendingSimulationReport):
                sim = quant_result.simulation.model_dump()
                metrics = quant_result.metrics
                await log("Quant", f"Runway: {sim.get('runway_pre_months', 0):.1f} → {sim.get('runway_post_months', 0):.1f} months")
            else:
                sim = {}
                metrics = {}

            # Strategist synthesis
            await log("Strategist", "Synthesizing recommendation...")
            strat_report = await strategist.synthesize(
                scout=scout_payload,
                quant=quant_result.model_dump() if hasattr(quant_result, "model_dump") else {},
                issues=[],
                user_query=scenario_query,
            )

            total_time = time.time() - total_start
            await log("System", f"Pipeline complete ({total_time:.1f}s)")

            response = self._build_spending_response(
                scenario_query=scenario_query,
                proposed_expense=proposed_expense,
                expense_currency=expense_currency,
                sim=sim,
                metrics=metrics,
                strat_report=strat_report,
                scout_intel=scout_intel,
                execution_logs=execution_logs,
            )

            await queue.put({"type": "result", "data": response})

        except Exception as e:
            logger.exception("spending_pipeline_failed", error=str(e))
            await queue.put({"type": "error", "detail": str(e)})

        finally:
            await asyncio.gather(
                orchestrator.close(),
                scout.close(),
                strategist.close(),
                return_exceptions=True,
            )

    async def _create_spending_plan(
        self,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str,
        portfolio_context: list[str] | None,
    ) -> ExecutionPlan:
        """Create execution plan for spending scenario."""
        target_tickers = []

        # Add FX ticker based on expense currency
        currency_fx_map = {
            "JPY": "USDJPY=X",
            "USD": "USDHKD=X",
            "CNY": "USDCNY=X",
            "EUR": "USDEUR=X",
            "GBP": "USDGBP=X",
            "AUD": "USDAUD=X",
            "CAD": "USDCAD=X",
            "SGD": "USDSGD=X",
        }
        if expense_currency in currency_fx_map:
            target_tickers.append(currency_fx_map[expense_currency])

        # Portfolio context
        if portfolio_context:
            for item in portfolio_context:
                item_upper = item.upper().strip()
                if item_upper == "HKD":
                    continue
                if item_upper in scenario_query.upper():
                    if item_upper in currency_fx_map:
                        fx_ticker = f"USD{item_upper}=X"
                        if fx_ticker not in target_tickers:
                            target_tickers.append(fx_ticker)

        return ExecutionPlan(
            intent_summary=f"Spending simulation: {expense_currency} {proposed_expense}",
            current_date_context=datetime.now().strftime("%Y-%m-%d"),
            quant_config=QuantDirectives(
                analysis_mode="simulation",
                target_categories_intent=[],
                time_window_months=12,
                simulation_params={
                    "amount": proposed_expense,
                    "currency": expense_currency,
                    "frequency": "one-off",
                },
            ),
            scout_config=ScoutDirectives(
                should_search=True,
                search_topic=scenario_query[:100],
                target_tickers=target_tickers,
                fetch_macro=False,
            ),
            reasoning=f"Spending scenario: {expense_currency} {proposed_expense}",
        )

    def _build_spending_response(
        self,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str,
        sim: dict[str, Any],
        metrics: dict[str, Any],
        strat_report: dict[str, Any],
        scout_intel: Any | None,
        execution_logs: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Build the final spending scenario response."""
        avg_income = metrics.get("avg_monthly_income", 0) if isinstance(metrics, dict) else getattr(metrics, "avg_monthly_income", 0)
        avg_expense = metrics.get("avg_monthly_expense", 0) if isinstance(metrics, dict) else getattr(metrics, "avg_monthly_expense", 0)
        avg_net = metrics.get("avg_monthly_net_flow", 0) if isinstance(metrics, dict) else getattr(metrics, "avg_monthly_net_flow", 0)

        scout_section = {
            "summary": "Scout data unavailable",
            "signals": [],
            "market_data": {},
        }
        if scout_intel is not None:
            scout_section = {
                "summary": scout_intel.summary,
                "signals": [s.model_dump() for s in scout_intel.signals],
                "market_data": {k: v.model_dump() for k, v in scout_intel.market_data.items()},
            }

        return {
            "query": scenario_query,
            "proposed_expense": {
                "amount": proposed_expense,
                "currency": expense_currency,
                "hkd_equivalent": sim.get("expense_base_hkd", proposed_expense),
            },
            "current_position": {
                "liquid_assets": sim.get("liquid_assets_pre", 0),
                "avg_monthly_income": avg_income,
                "avg_monthly_expense": avg_expense,
                "avg_net_flow": avg_net,
                "current_runway_months": sim.get("runway_pre_months", 0),
            },
            "post_trip_projection": {
                "simulated_expense": avg_expense + sim.get("expense_buffered_hkd", 0),
                "simulated_net_flow": avg_net - sim.get("expense_buffered_hkd", 0),
                "new_runway_months": sim.get("runway_post_months", 0),
                "cash_after_trip": sim.get("liquid_assets_post", 0),
            },
            "assessment": strat_report.get("assessment", "Assessment unavailable"),
            "tactical_options": strat_report.get("tactical_options", []),
            "scout_intel": scout_section,
            "execution_logs": execution_logs or [],
        }


# Convenience function
def get_chat_service_v3() -> ChatAnalysisServiceV3:
    """Get a new instance of ChatAnalysisServiceV3."""
    return ChatAnalysisServiceV3()