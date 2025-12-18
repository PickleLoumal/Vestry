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
    ClassificationResult,
    ExecutionPlan,
    ScoutDirectives,
    QuantDirectives,
    detect_quick_reply,
    get_intent_classifier,
    get_query_analyzer,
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

    async def _ensure_classifier_initialized(self) -> None:
        """Lazily initialize the intent classifier."""
        if not self._router_initialized:
            classifier = get_intent_classifier()
            await classifier.initialize()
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
        await self._ensure_classifier_initialized()
        yield json.dumps({
            "type": "log",
            "agent": "System",
            "action": "Intent classifier ready",
        }) + "\n"

        # Phase 2: Intent Classification
        classifier = get_intent_classifier()
        classify_start = time.perf_counter()

        classification = await classifier.classify(query)
        classify_duration = int((time.perf_counter() - classify_start) * 1000)

        yield json.dumps({
            "type": "log",
            "agent": "Classifier",
            "action": f"Intent: {classification.intent.code} (confidence: {classification.confidence:.2f})",
        }) + "\n"

        logger.info(
            "intent_classification_complete",
            intent=classification.intent.code,
            domain=classification.intent.domain.value,
            confidence=classification.confidence,
            duration_ms=classify_duration,
        )

        # Phase 3: Create Initial State
        state = create_initial_state(
            user_query=query,
            session_id=session_id,
            memory_context=memory_context,
        )
        state["intent"] = classification.intent
        state["intent_code"] = classification.intent.code
        state["intent_domain"] = classification.intent.domain
        state["route_confidence"] = classification.confidence
        state["output_schema"] = classification.intent.output_schema
        state["required_agents"] = classification.intent.required_agents

        yield json.dumps({
            "type": "log",
            "agent": "System",
            "action": f"Output schema: {classification.intent.output_schema.value}",
        }) + "\n"

        # Phase 4: Select and Execute Graph
        try:
            final_state = await self._execute_graph(
                state=state,
                classification=classification,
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
            classification=classification,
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
        classification: ClassificationResult,
        log_callback,
    ) -> AgentState:
        """
        Execute the appropriate LangGraph based on intent.

        Args:
            state: Initial agent state
            classification: Result from intent classifier
            log_callback: Callback for logging

        Returns:
            Final state after graph execution
        """
        intent = classification.intent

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

        v3.0 Pipeline (No legacy Orchestrator):
        1. RAG Retrieve (ScoutMemory)
        2. Build directives from intent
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

            # Phase 1: Build directives using LLM-powered Query Analyzer
            intent = state.get("intent")
            user_query = state["user_query"]
            
            # Use QueryAnalyzer for intelligent Scout directive generation
            analyzer = get_query_analyzer()
            analyze_start = time.perf_counter()
            scout_config = await analyzer.analyze(user_query, intent)
            analyze_duration = int((time.perf_counter() - analyze_start) * 1000)
            
            # Quant directives still use deterministic logic (internal data only)
            quant_config = self._build_quant_directives(user_query, intent)
            
            state["executed_nodes"].append("query_analyzed")
            logger.info(
                "query_analysis_complete",
                intent_code=intent.code if intent else "unknown",
                scout_should_search=scout_config.should_search,
                scout_search_topic=scout_config.search_topic[:50] if scout_config.search_topic else "",
                quant_mode=quant_config.analysis_mode,
                duration_ms=analyze_duration,
            )

            # Phase 2: Parallel Execution
            state["status"] = StateStatus.COMPUTING
            exec_start = time.perf_counter()

            scout_task = asyncio.create_task(
                self._execute_scout_safe(scout, scout_config),
                name="scout_general",
            )
            quant_task = asyncio.create_task(
                self._execute_quant_safe(quant, quant_config),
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
                # QuantReport has structure: {focus, metrics: QuantMetrics, meta, issues}
                # Strategist prompt expects: {metrics: {survival_runway, burn_rate, ...}}
                raw_payload = quant_result.model_dump() if hasattr(quant_result, "model_dump") else {}
                
                # Extract the actual metrics for Strategist consumption
                if "metrics" in raw_payload:
                    quant_payload = raw_payload  # Already has metrics key
                else:
                    quant_payload = {"metrics": raw_payload}
                
                state["quant_data"] = quant_payload
                state["executed_nodes"].append("quant_analyze")
                
                logger.info(
                    "quant_data_processed",
                    has_metrics="metrics" in quant_payload,
                    net_worth=quant_payload.get("metrics", {}).get("net_worth", {}).get("total_assets", 0),
                )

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
                intent_code = intent.code if intent else "general"
                scout.memory.add(
                    text=f"User Query: {state['user_query']}\nAnalysis: {summary}",
                    meta={"type": "chat_interaction", "intent": intent_code},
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
            await self._cleanup(scout, quant, strategist)

        return state
    
    def _build_scout_directives(self, user_query: str, intent) -> ScoutDirectives:
        """
        Build ScoutDirectives from intent and query.
        
        Deterministic logic based on intent domain - no LLM call needed.
        """
        query_lower = user_query.lower()
        
        # Default: no external search for internal data queries
        should_search = False
        search_topic = ""
        target_tickers = []
        fetch_macro = False
        
        # Determine if external search is needed based on intent domain
        if intent:
            domain = intent.domain.value if hasattr(intent.domain, 'value') else str(intent.domain)
            
            # Investment domain often needs market data
            if domain == "investment":
                should_search = True
                # Extract potential tickers from query
                target_tickers = self._extract_tickers(user_query)
                search_topic = f"{user_query[:50]} market analysis"
            
            # Liquidity domain with affordability needs external price research
            elif domain == "liquidity" and intent.code == "affordability_check":
                should_search = True
                search_topic = self._extract_search_topic(user_query)
            
            # Equity comp needs stock prices
            elif domain == "equity_comp":
                should_search = True
                target_tickers = self._extract_tickers(user_query)
                
        return ScoutDirectives(
            should_search=should_search,
            search_topic=search_topic,
            target_tickers=target_tickers,
            fetch_macro=fetch_macro,
        )
    
    def _build_quant_directives(self, user_query: str, intent) -> QuantDirectives:
        """
        Build QuantDirectives from intent and query.
        
        Deterministic logic based on intent code - no LLM call needed.
        """
        query_lower = user_query.lower()
        
        # Default mode
        analysis_mode = "deep_scan"
        target_categories = []
        time_window_months = 12
        simulation_params = None
        
        if intent:
            code = intent.code
            
            # Burn rate / expense analysis
            if code == "analyze_burn_rate":
                analysis_mode = "deep_scan"
                time_window_months = 6
            
            # Runway check
            elif code == "check_runway":
                analysis_mode = "balance_check"
            
            # Affordability / simulation
            elif code == "affordability_check":
                analysis_mode = "simulation"
                # Try to extract expense amount from query
                simulation_params = self._extract_simulation_params(user_query)
            
            # Income query (explicit intent)
            elif code == "check_income":
                analysis_mode = "specific_query"
                target_categories = ["Income"]
                time_window_months = self._extract_time_window(user_query)
            
            # Expense query (explicit intent)
            elif code == "check_expenses":
                analysis_mode = "specific_query"
                target_categories = ["Expenses"]
                time_window_months = self._extract_time_window(user_query)
            
            # Fallback: keyword-based category detection for general queries
            elif "income" in query_lower or "收入" in query_lower or "earn" in query_lower:
                analysis_mode = "specific_query"
                target_categories = ["Income"]
                time_window_months = self._extract_time_window(user_query)
                
            elif "expense" in query_lower or "spend" in query_lower or "支出" in query_lower or "花" in query_lower:
                analysis_mode = "specific_query"
                target_categories = ["Expenses"]
                time_window_months = self._extract_time_window(user_query)
        
        return QuantDirectives(
            analysis_mode=analysis_mode,
            target_categories_intent=target_categories,
            time_window_months=time_window_months,
            simulation_params=simulation_params,
        )
    
    def _extract_tickers(self, query: str) -> list[str]:
        """Extract stock/crypto tickers from query."""
        import re
        tickers = []
        
        # Common patterns: $AAPL, AAPL, BTC-USD
        ticker_pattern = r'\$?([A-Z]{1,5})(?:-USD)?'
        matches = re.findall(ticker_pattern, query.upper())
        
        # Filter out common words
        common_words = {"THE", "AND", "FOR", "CAN", "USD", "HKD", "CNY", "EUR", "GBP"}
        tickers = [m for m in matches if m not in common_words and len(m) >= 2]
        
        # Keyword-based extraction
        keyword_tickers = {
            "bitcoin": "BTC-USD",
            "ethereum": "BTC-USD", 
            "gold": "GC=F",
            "sp500": "^GSPC",
            "nasdaq": "^IXIC",
            "tesla": "TSLA",
            "apple": "AAPL",
            "google": "GOOGL",
            "nvidia": "NVDA",
        }
        
        query_lower = query.lower()
        for keyword, ticker in keyword_tickers.items():
            if keyword in query_lower and ticker not in tickers:
                tickers.append(ticker)
        
        return tickers[:5]  # Limit to 5 tickers
    
    def _extract_search_topic(self, query: str) -> str:
        """Extract search topic from affordability query."""
        # Remove common prefixes
        prefixes = ["can i afford", "should i buy", "is it safe to", "我能负担", "我可以买"]
        topic = query.lower()
        for prefix in prefixes:
            topic = topic.replace(prefix, "")
        return f"average cost of {topic.strip()}"
    
    def _extract_time_window(self, query: str) -> int:
        """Extract time window from query."""
        query_lower = query.lower()
        
        if "last month" in query_lower or "上个月" in query_lower:
            return 1
        elif "last 3 months" in query_lower or "past 3 months" in query_lower:
            return 3
        elif "last 6 months" in query_lower or "past 6 months" in query_lower:
            return 6
        elif "this year" in query_lower or "今年" in query_lower:
            return 12
        elif "last year" in query_lower or "去年" in query_lower:
            return 12
        else:
            return 12  # Default to 12 months
    
    def _extract_simulation_params(self, query: str) -> dict | None:
        """Extract simulation parameters from query."""
        import re
        
        # Try to find currency amounts
        patterns = [
            r'(?:HK\$|USD\$|¥|€|£)\s*([\d,]+(?:\.\d+)?)',  # $50,000
            r'([\d,]+(?:\.\d+)?)\s*(?:k|K)',  # 50k
            r'([\d,]+(?:\.\d+)?)\s*(?:万|萬)',  # 5万
        ]
        
        for pattern in patterns:
            match = re.search(pattern, query)
            if match:
                amount_str = match.group(1).replace(',', '')
                try:
                    amount = float(amount_str)
                    # Handle k/万 multipliers
                    if 'k' in query.lower() or 'K' in query:
                        amount *= 1000
                    if '万' in query or '萬' in query:
                        amount *= 10000
                    return {
                        "amount": amount,
                        "currency": "HKD",
                        "frequency": "one-off",
                    }
                except ValueError:
                    pass
        
        return None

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
        classification: ClassificationResult,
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
        raw_quant = state.get("quant_data") or {}
        
        # raw_quant structure from _execute_general_pipeline:
        # Can be either QuantReport directly (has "focus" key) or wrapped {"metrics": QuantReport}
        if "focus" in raw_quant:
            # raw_quant IS the QuantReport directly
            quant_report = raw_quant
        else:
            # raw_quant = {"metrics": QuantReport}
            quant_report = raw_quant.get("metrics") or {}
        
        # quant_report is QuantReport = {focus, metrics: QuantMetrics, meta}
        quant_metrics = quant_report.get("metrics") or {}  # This is QuantMetrics
        
        # Extract net_worth and survival_runway from QuantMetrics
        net_worth = quant_metrics.get("net_worth") or {}
        survival_runway = quant_metrics.get("survival_runway") or {}
        burn_rate = quant_metrics.get("burn_rate") or {}
        
        # Build quant_data with frontend-compatible structure
        # Frontend expects: quant_data.metrics.net_worth.total_assets
        quant_data = {
            "metrics": {
                "net_worth": net_worth,
                "survival_runway": survival_runway,
                "burn_rate": burn_rate,
                # Include legacy fields for backward compatibility
                "avg_monthly_income": quant_metrics.get("avg_monthly_income", 0),
                "avg_monthly_expense": quant_metrics.get("avg_monthly_expense", 0),
                "avg_monthly_net_flow": quant_metrics.get("avg_monthly_net_flow", 0),
            },
            # Keep simulation for legacy frontend code
            "simulation": {},
        }
        
        # Build current_position for additional frontend compatibility
        total_assets = net_worth.get("total_assets", 0) if isinstance(net_worth, dict) else 0
        runway_months = survival_runway.get("months", 0) if isinstance(survival_runway, dict) else 0
        
        current_position = {
            "liquid_assets": total_assets,
            "current_runway_months": runway_months,
            "avg_monthly_income": quant_metrics.get("avg_monthly_income", 0),
            "avg_monthly_expense": quant_metrics.get("avg_monthly_expense", 0),
            "avg_net_flow": quant_metrics.get("avg_monthly_net_flow", 0),
        }

        return {
            "query": query,
            "is_quick_reply": False,
            "response_type": classification.intent.output_schema.value,
            "intent": {
                "code": classification.intent.code,
                "domain": classification.intent.domain.value,
                "confidence": classification.confidence,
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

        scout = ScoutAgent()
        quant = QuantAgent()
        strategist = StrategistAgent()

        init_time = time.time() - init_start
        await log("System", f"3 agents ready ({init_time:.2f}s)")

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
            await self._cleanup(scout, quant, strategist)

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