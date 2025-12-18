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


class ChatAnalysisService:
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

        Full pipeline from v2.1:
        1. RAG Retrieve (ScoutMemory)
        2. Orchestrator Plan
        3. Execute Agents (Parallel)
        4. Synthesize (Strategist)
        5. Memorize
        """
        # Import here to avoid circular imports
        from vestry.agents.quant.agent import QuantAgent
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.strategist import StrategistAgent

        state["status"] = StateStatus.GATHERING
        state["executed_nodes"] = ["general_entry"]

        orchestrator = Orchestrator()
        scout = ScoutAgent()
        quant = QuantAgent()
        strategist = StrategistAgent()

        try:
            # Phase 0: RAG Retrieval
            rag_start = time.perf_counter()
            memory_items = scout.memory.query(state["user_query"], n_results=3)
            memory_context = [item.content for item in memory_items]
            state["memory_context"] = memory_context
            state["executed_nodes"].append("scout_memory")
            logger.info(
                "rag_retrieval_complete",
                memory_count=len(memory_context),
                duration_ms=int((time.perf_counter() - rag_start) * 1000),
            )

            # Phase 1: Get account schema for planning context
            account_schema = await quant.get_account_schema_summary()
            state["account_schema"] = account_schema
            state["executed_nodes"].append("quant_schema")

            # Phase 2: Orchestrator Planning
            plan_start = time.perf_counter()
            plan = await orchestrator.plan(
                user_query=state["user_query"],
                account_schema=account_schema,
                memory_context=memory_context,
            )
            state["executed_nodes"].append("orchestrator_plan")
            logger.info(
                "orchestrator_plan_complete",
                reasoning=plan.reasoning[:100],
                duration_ms=int((time.perf_counter() - plan_start) * 1000),
            )

            # Phase 3: Parallel Execution
            state["status"] = StateStatus.COMPUTING
            exec_start = time.perf_counter()

            scout_task = asyncio.create_task(
                self._execute_scout_safe(scout, plan.scout_config),
                name="scout_general",
            )
            quant_task = asyncio.create_task(
                self._execute_quant_safe(quant, plan.quant_config),
                name="quant_general",
            )

            results = await asyncio.gather(scout_task, quant_task, return_exceptions=True)
            scout_result, quant_result = results

            logger.info(
                "parallel_execution_complete",
                duration_ms=int((time.perf_counter() - exec_start) * 1000),
            )

            # Process Scout result
            scout_payload = {}
            scout_intel = None
            if not isinstance(scout_result, Exception) and scout_result is not None:
                scout_intel = scout_result
                scout_payload = scout_result.model_dump()
                state["scout_data"] = scout_payload
                state["executed_nodes"].append("scout_execute")
                if scout_result.market_data:
                    logger.info("scout_market_data", count=len(scout_result.market_data))
                if scout_result.signals:
                    logger.info("scout_signals", count=len(scout_result.signals))
            else:
                if isinstance(scout_result, Exception):
                    logger.warning("scout_execution_failed", error=str(scout_result))
                state["executed_nodes"].append("scout_skipped")

            # Process Quant result
            quant_payload = {}
            if isinstance(quant_result, Exception):
                logger.error("quant_execution_failed", error=str(quant_result))
                state["executed_nodes"].append("quant_failed")
                # Don't raise - continue with empty quant data
            else:
                quant_payload = quant_result.model_dump() if hasattr(quant_result, "model_dump") else {}
                state["quant_data"] = {"metrics": quant_payload}
                state["executed_nodes"].append("quant_analyze")

            # Phase 4: Strategist Synthesis
            state["status"] = StateStatus.SYNTHESIZING
            synth_start = time.perf_counter()

            strat_result = await strategist.synthesize(
                scout=scout_payload,
                quant=quant_payload,
                issues=[],
                user_query=state["user_query"],
            )

            logger.info(
                "strategist_synthesis_complete",
                duration_ms=int((time.perf_counter() - synth_start) * 1000),
            )

            state["strategist_data"] = {
                "response_type": ResponseType.GENERAL_ADVICE,
                "structured_output": strat_result,
            }
            state["final_response"] = strat_result
            state["executed_nodes"].append("strategist_synthesize")

            # Phase 5: Memorize interaction
            summary = strat_result.get("assessment", {})
            if summary:
                scout.memory.add(
                    text=f"User Query: {state['user_query']}\nAnalysis: {summary}",
                    meta={"type": "chat_interaction", "intent": plan.intent_summary},
                )
                state["executed_nodes"].append("scout_memorize")

            state["status"] = StateStatus.COMPLETED

        except Exception as e:
            logger.exception("general_pipeline_failed", error=str(e))
            state["status"] = StateStatus.FAILED
            state["last_error"] = str(e)
            state["errors"].append(str(e))

        finally:
            # Cleanup all agents
            await asyncio.gather(
                orchestrator.close(),
                scout.close(),
                strategist.close(),
                return_exceptions=True,
            )

        return state

    async def _execute_scout_safe(self, scout, config: ScoutDirectives):
        """Execute Scout with error boundary."""
        try:
            return await scout.execute(config)
        except Exception as e:
            logger.warning("scout_execute_error", error=str(e))
            return e

    async def _execute_quant_safe(self, quant, config: QuantDirectives):
        """Execute Quant with error boundary."""
        try:
            return await quant.execute(config)
        except Exception as e:
            logger.warning("quant_execute_error", error=str(e))
            return e

    async def _cleanup(self, *agents) -> None:
        """Clean up agent resources gracefully."""
        close_tasks = []
        for agent in agents:
            if hasattr(agent, "close"):
                close_tasks.append(agent.close())
        if close_tasks:
            await asyncio.gather(*close_tasks, return_exceptions=True)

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
            strategist_data = state.get("strategist_data") or {}
            final_response = strategist_data.get("structured_output") if strategist_data else None
            if final_response is None:
                final_response = {
                    "response_type": "general_advice",
                    "status": "error" if state.get("status") == StateStatus.FAILED else "ok",
                    "advice": "Unable to generate analysis.",
                    "assessment": {},
                    "tactical_options": [],
                    "data_sources": [],
                }

        # Build scout_data section from state
        scout_data = state.get("scout_data", {})
        scout_section = {
            "summary": scout_data.get("summary", "Scout data unavailable"),
            "signals": scout_data.get("signals", []),
            "market_data": scout_data.get("market_data", {}),
        }

        # Build quant_data section from state - restructure for frontend compatibility
        raw_quant = state.get("quant_data", {})
        
        # Extract simulation from nested structure for frontend compatibility
        # Frontend expects: quant_data.simulation.liquid_assets_pre OR current_position.liquid_assets
        metrics = raw_quant.get("metrics", {})
        simulation = metrics.get("simulation", {})
        metrics_data = metrics.get("metrics", {})
        
        # Build quant_data with proper structure
        quant_data = {
            "simulation": simulation,
            "metrics": metrics_data,
        }
        
        # Build current_position for additional frontend compatibility
        current_position = {
            "liquid_assets": simulation.get("liquid_assets_pre", 0) if isinstance(simulation, dict) else 0,
            "current_runway_months": simulation.get("runway_pre_months", 0) if isinstance(simulation, dict) else 0,
            "avg_monthly_income": metrics_data.get("avg_monthly_income", 0) if isinstance(metrics_data, dict) else 0,
            "avg_monthly_expense": metrics_data.get("avg_monthly_expense", 0) if isinstance(metrics_data, dict) else 0,
            "avg_net_flow": metrics_data.get("avg_monthly_net_flow", 0) if isinstance(metrics_data, dict) else 0,
        }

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
            # Include scout and quant data for frontend (v2.1 compatibility)
            "scout_data": scout_section,
            "quant_data": quant_data,
            "current_position": current_position,  # For frontend runway/asset display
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
        """Internal pipeline for spending scenario analysis (v2.1 full logging)."""
        from vestry.agents.quant.agent import QuantAgent
        from vestry.agents.quant.models import SpendingSimulationReport
        from vestry.agents.scout.agent import ScoutAgent
        from vestry.agents.strategist import StrategistAgent
        from vestry.config import settings

        total_start = time.time()
        execution_logs = []

        async def log(agent: str, action: str):
            execution_logs.append({"agent": agent, "action": action})
            await log_func(agent, action)

        # Phase 0: Initialize
        init_start = time.time()
        await log("System", "Starting analysis pipeline")
        await log("System", f'Query: "{scenario_query[:50]}..."')
        await log("System", f"Expense: {expense_currency} {proposed_expense:,.0f}")
        await log("System", "Initializing agent swarm...")

        orchestrator = Orchestrator()
        scout = ScoutAgent()
        quant = QuantAgent()
        strategist = StrategistAgent()

        init_time = time.time() - init_start
        await log("System", f"4 agents ready ({init_time:.2f}s)")

        try:
            # Phase 1: Planning
            plan_start = time.time()
            await log("Scout", "Phase 1: Intent Analysis")
            await log("Scout", f"Parsing: {expense_currency} {proposed_expense:,.0f} expense scenario")

            plan = await self._create_spending_plan(
                scenario_query=scenario_query,
                proposed_expense=proposed_expense,
                expense_currency=expense_currency,
                portfolio_context=portfolio_context,
            )

            plan_time = time.time() - plan_start
            await log("Scout", f"Intent parsed ({plan_time:.2f}s)")

            if plan.scout_config.target_tickers:
                await log("Scout", f"Target tickers: {', '.join(plan.scout_config.target_tickers)}")
            if plan.scout_config.should_search:
                await log("Scout", "Web search: enabled")

            # Phase 2: Parallel Execution
            exec_start = time.time()
            await log("System", "Phase 2: Parallel Data Fetch")
            await log("Scout", "Fetching real-time market data...")
            await log("Quant", "Connecting to ledger...")

            scout_task = asyncio.create_task(scout.execute(plan.scout_config))
            quant_task = asyncio.create_task(quant.execute(plan.quant_config))

            results = await asyncio.gather(scout_task, quant_task, return_exceptions=True)
            scout_result, quant_result = results

            exec_time = time.time() - exec_start
            await log("System", f"Data fetch complete ({exec_time:.1f}s)")

            # Phase 3: Process Results
            await log("System", "Phase 3: Processing Results")

            # Process Scout
            scout_payload = {}
            scout_intel = None
            if isinstance(scout_result, Exception):
                logger.error("scout_failed", error=str(scout_result))
                await log("Scout", f"Market data unavailable: {type(scout_result).__name__}")
            else:
                scout_intel = scout_result
                scout_payload = scout_result.model_dump()
                if scout_result.market_data:
                    await log("Scout", f"Received {len(scout_result.market_data)} rate(s):")
                    for ticker, data in scout_result.market_data.items():
                        change_str = f" ({data.change_percent:+.2f}%)" if data.change_percent else ""
                        await log("Scout", f"   {ticker}: {data.price:.4f}{change_str}")
                if scout_result.signals:
                    await log("Scout", f"{len(scout_result.signals)} market signal(s):")
                    for sig in scout_result.signals[:3]:
                        await log("Scout", f"   {sig.description[:50]}")

            # Process Quant
            if isinstance(quant_result, Exception):
                logger.error("quant_failed", error=str(quant_result))
                await log("Quant", f"Ledger analysis failed: {type(quant_result).__name__}")
                raise quant_result

            # Extract simulation data
            if isinstance(quant_result, SpendingSimulationReport):
                sim = quant_result.simulation.model_dump()
                metrics = quant_result.metrics
                runway_pre = sim.get("runway_pre_months", 0)
                runway_post = sim.get("runway_post_months", 0)
                status = sim.get("status", "Unknown")
                liquid_pre = sim.get("liquid_assets_pre", 0)
                expense_hkd = sim.get("expense_base_hkd", proposed_expense)

                await log("Quant", f"Ledger loaded: {liquid_pre:,.0f} HKD liquid assets")
                await log("Quant", "Running simulation...")
                await log("Quant", f"   Expense impact: -{expense_hkd:,.0f} HKD")
                await log("Quant", f"   Runway: {runway_pre:.1f} → {runway_post:.1f} months")
                await log("Quant", f"   Status: {status}")
            else:
                await log("Quant", "Using fallback simulation")
                sim = {"liquid_assets_pre": 0, "liquid_assets_post": 0}
                metrics = {}

            # Phase 4: Strategist Synthesis
            strat_start = time.time()
            await log("System", "Phase 4: AI Synthesis")
            await log("Strategist", f"Invoking LLM: {settings.grok_model}")
            await log("Strategist", "Analyzing financial data...")
            await log("Strategist", "Generating tactical recommendations...")

            strat_report = await strategist.synthesize(
                scout=scout_payload,
                quant=quant_result.model_dump() if hasattr(quant_result, "model_dump") else {},
                issues=[],
                user_query=scenario_query,
            )

            strat_time = time.time() - strat_start
            strat_status = strat_report.get("status", "unknown")

            # Check if fallback was used
            assessment = strat_report.get("assessment", {})
            is_fallback = (
                assessment.get("cash_flow_status") == "UNKNOWN"
                or assessment.get("runway_status") == "UNKNOWN"
            )

            if is_fallback:
                await log("Strategist", f"Using fallback analysis ({strat_time:.1f}s)")
            else:
                await log("Strategist", f"LLM response received ({strat_time:.1f}s)")
            await log("Strategist", f"   Assessment: {strat_status.upper()}")

            tactics = strat_report.get("tactical_options", [])
            if tactics:
                await log("Strategist", f"   Generated {len(tactics)} tactical option(s)")

            # Build response
            total_time = time.time() - total_start
            await log("System", "Building response...")
            await log("System", f"Pipeline complete in {total_time:.1f}s")
            await log("System", f"   Scout: {len(scout_payload.get('market_data', {}))} rates")
            await log("System", "   Quant: Simulation ready")
            await log("System", f"   Strategist: {len(tactics)} recommendations")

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

        # 1. Add FX ticker based on expense currency
        currency_fx_map = {
            "JPY": "USDJPY=X",
            "USD": "USDHKD=X",
            "CNY": "USDCNY=X",
            "EUR": "USDEUR=X",
            "GBP": "USDGBP=X",
            "AUD": "USDAUD=X",
            "CAD": "USDCAD=X",
            "SGD": "USDSGD=X",
            "CHF": "USDCHF=X",
        }
        if expense_currency in currency_fx_map:
            target_tickers.append(currency_fx_map[expense_currency])

        # 2. Portfolio context - only add if mentioned in query
        if portfolio_context:
            for item in portfolio_context:
                item_upper = item.upper().strip()
                if item_upper == "HKD":
                    continue
                is_mentioned = item_upper in scenario_query.upper()
                if is_mentioned:
                    if "=X" in item or len(item) > 4:
                        if item not in target_tickers:
                            target_tickers.append(item)
                    elif item_upper in currency_fx_map:
                        fx_ticker = f"USD{item_upper}=X"
                        if fx_ticker not in target_tickers:
                            target_tickers.append(fx_ticker)

        # 3. Keyword-based tickers extraction
        query_lower = scenario_query.lower()
        keyword_tickers = {
            ("bitcoin", "btc"): "BTC-USD",
            ("ethereum", "eth"): "ETH-USD",
            ("gold",): "GC=F",
            ("oil",): "CL=F",
            ("sp500", "s&p", "标普"): "^GSPC",
            ("nasdaq", "纳斯达克"): "^IXIC",
            ("hang seng", "恒生", "hsi"): "^HSI",
            ("shanghai", "上证", "sse"): "000001.SS",
        }
        for keywords, ticker in keyword_tickers.items():
            if any(kw in query_lower for kw in keywords):
                if ticker not in target_tickers:
                    target_tickers.append(ticker)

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
def get_chat_service() -> ChatAnalysisService:
    """Get a new instance of ChatAnalysisService."""
    return ChatAnalysisService()