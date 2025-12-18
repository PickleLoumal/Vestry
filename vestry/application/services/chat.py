"""
Chat Analysis Service (v2.1 - Quick Reply Support).

Handles spending scenario analysis using the Orchestrator-driven pipeline.

v2.1 Update:
- Added quick reply detection for greetings and casual messages
- Skips full agent pipeline for instant responses on non-analytical queries
- Improves UX by providing natural, conversational responses

Architecture Note:
- Uses Orchestrator for planning (consistent with run_pipeline)
- Creates explicit ExecutionPlan for chat scenarios
- Parallel execution of Scout + Quant with error boundaries
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator

from vestry.agents.quant.agent import QuantAgent
from vestry.agents.quant.models import QuantReport, SpendingSimulationReport
from vestry.agents.scout.agent import ScoutAgent
from vestry.agents.scout.models import IntelligencePayload
from vestry.agents.strategist import StrategistAgent
from vestry.orchestrator import ExecutionPlan, Orchestrator, detect_quick_reply
from vestry.orchestrator.models import QuantDirectives, ScoutDirectives

logger = logging.getLogger(__name__)

# Configure logging: suppress noisy third-party loggers
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("yfinance").setLevel(logging.WARNING)
logging.getLogger("peewee").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)


class ChatAnalysisService:
    """
    Service for chat-based spending analysis.

    v2.0: Uses Orchestrator-driven architecture for consistency.
    - Creates structured ExecutionPlan for chat scenarios
    - Parallel execution with error boundaries
    - Full observability (streaming logs)
    """

    async def stream_chat(
        self,
        query: str,
    ) -> AsyncGenerator[str, None]:
        """
        Stream generic chat analysis (RAG + Orchestrator + Agents).

        v2.1: Now includes quick reply detection for greetings and casual messages.
        
        Yields NDJSON logs and final result.
        """
        # Phase 0: Quick Reply Detection (instant response for greetings, etc.)
        quick_reply = detect_quick_reply(query)
        if quick_reply:
            print(f"[ChatService] ⚡ Quick reply triggered: {quick_reply.query_type.value}")
            # Yield instant response without pipeline
            response = {
                "query": query,
                "is_quick_reply": True,
                "query_type": quick_reply.query_type.value,
                "result": {
                    "status": "ok",
                    "advice": quick_reply.response,
                    "assessment": {
                        "cash_flow_status": None,
                        "runway_status": None,
                        "recommendation": quick_reply.response,
                    },
                    "tactical_options": [],
                },
                "scout_data": {},
                "quant_data": {},
                "execution_logs": [
                    {"agent": "System", "action": "Quick reply - no analysis needed"}
                ],
            }
            yield json.dumps({"type": "result", "data": response}) + "\n"
            return

        # Full pipeline for analytical queries
        queue: asyncio.Queue = asyncio.Queue()

        async def log(agent: str, action: str):
            await queue.put({"type": "log", "agent": agent, "action": action})
            print(f"[{agent}] {action}")

        # Start pipeline
        pipeline_task = asyncio.create_task(self._run_chat_pipeline(queue, log, query))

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
                            yield (
                                json.dumps({"type": "error", "detail": str(exc)}) + "\n"
                            )
                        break
                    continue
        finally:
            if not pipeline_task.done():
                pipeline_task.cancel()
                try:
                    await pipeline_task
                except asyncio.CancelledError:
                    pass

    async def _run_chat_pipeline(self, queue: asyncio.Queue, log_func, query: str):
        """
        Generic Chat Pipeline:
        1. RAG Retrieve (ScoutMemory)
        2. Orchestrator Plan
        3. Execute Agents (Parallel)
        4. Synthesize (Strategist)
        5. Memorize
        """
        total_start = time.time()
        execution_logs = []

        async def log(agent: str, action: str):
            execution_logs.append({"agent": agent, "action": action})
            await log_func(agent, action)

        print(f"\n{'=' * 60}")
        print("[ChatService] 🚀 START stream_chat")

        # Initialize agents
        init_start = time.time()
        await log("System", "Initializing agent swarm...")
        orchestrator = Orchestrator()
        scout = ScoutAgent()
        quant = QuantAgent()
        strategist = StrategistAgent()
        init_time = time.time() - init_start
        await log("System", f"Agents ready ({init_time:.2f}s)")

        try:
            # Phase 0: RAG Retrieval
            rag_start = time.time()
            await log("Scout", "Phase 0: Memory Retrieval (RAG)")
            memory_items = scout.memory.query(query, n_results=3)
            memory_context = [item.content for item in memory_items]
            if memory_context:
                await log("Scout", f"Found {len(memory_context)} relevant memories")
            else:
                await log("Scout", "No relevant memory found")
            rag_time = time.time() - rag_start

            # Phase 1: Planning
            plan_start = time.time()
            await log("Orchestrator", "Phase 1: Intent Analysis & Planning")
            
            # Get account schema for context
            account_schema = await quant.get_account_schema_summary()
            
            plan = await orchestrator.plan(
                user_query=query,
                account_schema=account_schema,
                memory_context=memory_context
            )
            plan_time = time.time() - plan_start
            await log("Orchestrator", f"Plan generated ({plan_time:.2f}s)")
            await log("Orchestrator", f"   Reasoning: {plan.reasoning}")

            # Phase 2: Execution
            exec_start = time.time()
            await log("System", "Phase 2: Parallel Execution")

            scout_task = asyncio.create_task(
                self._execute_scout_with_queue(scout, plan.scout_config, log_func),
                name="scout_chat",
            )
            quant_task = asyncio.create_task(
                self._execute_quant_with_queue(quant, plan.quant_config, log_func),
                name="quant_chat",
            )

            results = await asyncio.gather(
                scout_task, quant_task, return_exceptions=True
            )
            exec_time = time.time() - exec_start
            await log("System", f"Execution complete ({exec_time:.2f}s)")

            scout_result, quant_result = results

            # Handle Results
            scout_payload = {}
            quant_payload = {}
            scout_intel = None

            if not isinstance(scout_result, Exception):
                scout_intel = scout_result
                scout_payload = scout_result.model_dump()
            else:
                logger.error(f"Scout failed: {scout_result}")
                await log("Scout", "Failed to gather intelligence")

            if not isinstance(quant_result, Exception):
                if hasattr(quant_result, "model_dump"):
                    quant_payload = quant_result.model_dump()
            else:
                logger.error(f"Quant failed: {quant_result}")
                await log("Quant", "Failed to analyze ledger")

            # Phase 3: Synthesis
            strat_start = time.time()
            await log("Strategist", "Phase 3: Synthesis")
            
            strat_report = await strategist.synthesize(
                scout=scout_payload,
                quant=quant_payload,
                issues=[],
                user_query=query,
            )
            strat_time = time.time() - strat_start
            await log("Strategist", f"Synthesis complete ({strat_time:.2f}s)")

            # Phase 4: Memorize
            await log("Scout", "Phase 4: Memorization")
            summary = strat_report.get("assessment", "")
            if summary:
                 scout.memory.add(
                    text=f"User Query: {query}\nAnalysis: {summary}",
                    meta={"type": "chat_interaction", "intent": plan.intent_summary}
                )
                 await log("Scout", "Interaction memorized")

            # Build final response
            response = {
                "query": query,
                "plan": plan.model_dump(),
                "result": strat_report,
                "scout_data": scout_payload,
                "quant_data": quant_payload,
                "execution_logs": execution_logs
            }

            await queue.put({"type": "result", "data": response})

        except Exception as e:
            logger.exception("Chat pipeline failed")
            await queue.put({"type": "error", "detail": str(e)})
        finally:
            await self._cleanup(orchestrator, scout, strategist)

    async def stream_spending_scenario(
        self,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str = "HKD",
        portfolio_context: list[str] | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Stream analysis of a spending scenario with real-time logs.

        Yields NDJSON strings:
        - {"type": "log", "agent": "...", "action": "..."}
        - {"type": "result", "data": {...}}
        - {"type": "error", "detail": "..."}
        """
        queue: asyncio.Queue = asyncio.Queue()

        # Helper to add logs to queue
        async def log(agent: str, action: str):
            await queue.put({"type": "log", "agent": agent, "action": action})
            print(f"[{agent}] {action}")

        # Start the pipeline in background
        pipeline_task = asyncio.create_task(
            self._run_pipeline(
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
                # Wait for next message from queue with a timeout
                # This allows us to check if the pipeline task has failed
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=0.5)
                    yield json.dumps(msg) + "\n"

                    # Stop if we got the final result or error
                    if msg.get("type") in ["result", "error"]:
                        break

                except asyncio.TimeoutError:
                    # Check if pipeline task crashed
                    if pipeline_task.done():
                        exc = pipeline_task.exception()
                        if exc:
                            yield (
                                json.dumps({"type": "error", "detail": str(exc)}) + "\n"
                            )
                        break
                    # Otherwise, continue waiting for more messages
                    continue
        finally:
            # Ensure pipeline task is cleaned up
            if not pipeline_task.done():
                pipeline_task.cancel()
                try:
                    await pipeline_task
                except asyncio.CancelledError:
                    pass

    async def _run_pipeline(
        self,
        queue: asyncio.Queue,
        log_func,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str,
        portfolio_context: list[str] | None,
    ):
        """Internal pipeline execution logic."""
        total_start = time.time()
        execution_logs = []  # Keep track for final result if needed

        # Wrapper to collect logs locally too
        async def log(agent: str, action: str):
            execution_logs.append({"agent": agent, "action": action})
            await log_func(agent, action)

        print(f"\n{'=' * 60}")
        print("[ChatService] 🚀 START stream_spending_scenario")

        # Initialize agents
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
            # Phase 1: Plan
            plan_start = time.time()
            await log("Scout", "Phase 1: Intent Analysis")
            await log(
                "Scout",
                f"Parsing: {expense_currency} {proposed_expense:,.0f} expense scenario",
            )

            plan = await self._create_chat_plan(
                orchestrator=orchestrator,
                scenario_query=scenario_query,
                proposed_expense=proposed_expense,
                expense_currency=expense_currency,
                portfolio_context=portfolio_context,
            )
            plan_time = time.time() - plan_start
            await log("Scout", f"Intent parsed ({plan_time:.2f}s)")

            if plan.scout_config.target_tickers:
                await log(
                    "Scout",
                    f"Target FX pairs: {', '.join(plan.scout_config.target_tickers)}",
                )
            if plan.scout_config.should_search:
                await log("Scout", "Web search: enabled")

            # Phase 2: Parallel Execution
            exec_start = time.time()
            await log("System", "Phase 2: Parallel Data Fetch")
            await log("Scout", "Fetching real-time market data...")
            await log("Quant", "Connecting to Firefly III ledger...")

            scout_task = asyncio.create_task(
                self._execute_scout_with_queue(scout, plan.scout_config, log_func),
                name="scout_chat",
            )
            quant_task = asyncio.create_task(
                self._execute_quant_with_queue(quant, plan.quant_config, log_func),
                name="quant_chat",
            )

            results = await asyncio.gather(
                scout_task, quant_task, return_exceptions=True
            )
            exec_time = time.time() - exec_start
            await log("System", f"Data fetch complete ({exec_time:.1f}s)")

            scout_result, quant_result = results

            # Phase 3: Processing
            await log("System", "Phase 3: Processing Results")

            # Handle Scout
            if isinstance(scout_result, Exception):
                logger.error(f"Scout failed: {scout_result}")
                await log(
                    "Scout", f"Market data unavailable: {type(scout_result).__name__}"
                )
                scout_intel = None
                scout_payload = {}
            else:
                scout_intel = scout_result
                scout_payload = scout_result.model_dump()
                if scout_result.market_data:
                    await log(
                        "Scout", f"Received {len(scout_result.market_data)} FX rate(s):"
                    )
                    for ticker, data in scout_result.market_data.items():
                        change_str = (
                            f" ({data.change_percent:+.2f}%)"
                            if data.change_percent
                            else ""
                        )
                        await log("Scout", f"   {ticker}: {data.price:.4f}{change_str}")
                if scout_result.signals:
                    await log("Scout", f"{len(scout_result.signals)} market signal(s):")
                    for sig in scout_result.signals[:3]:
                        await log("Scout", f"   {sig.description[:50]}")

            # Handle Quant
            if isinstance(quant_result, Exception):
                logger.error(f"Quant failed: {quant_result}")
                await log(
                    "Quant", f"Ledger analysis failed: {type(quant_result).__name__}"
                )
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

                await log(
                    "Quant", f"Ledger loaded: {liquid_pre:,.0f} HKD liquid assets"
                )
                await log("Quant", "Running simulation...")
                await log("Quant", f"   Expense impact: -{expense_hkd:,.0f} HKD")
                await log(
                    "Quant", f"   Runway: {runway_pre:.1f} → {runway_post:.1f} months"
                )
                await log("Quant", f"   Status: {status}")
            else:
                await log("Quant", "Using fallback simulation")
                sim = {"liquid_assets_pre": 0, "liquid_assets_post": 0}
                metrics = {}

            # Phase 4: Strategist
            strat_start = time.time()
            from vestry.config import settings

            await log("System", "Phase 4: AI Synthesis")
            await log("Strategist", f"Invoking LLM: {settings.grok_model}")
            await log("Strategist", "Analyzing financial data...")
            await log("Strategist", "Generating tactical recommendations...")

            strat_report = await strategist.synthesize(
                scout=scout_payload,
                quant=quant_result.model_dump()
                if hasattr(quant_result, "model_dump")
                else {},
                issues=[],
                user_query=scenario_query,
            )
            strat_time = time.time() - strat_start

            strat_status = strat_report.get("status", "unknown")

            # Check if fallback was used (no tactical_options or assessment has UNKNOWN)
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
                await log(
                    "Strategist", f"   Generated {len(tactics)} tactical option(s)"
                )

            # Build response
            total_time = time.time() - total_start
            await log("System", "Building response...")
            await log("System", f"Pipeline complete in {total_time:.1f}s")
            await log(
                "System",
                f"   Scout: {len(scout_payload.get('market_data', {}))} FX rates",
            )
            await log("System", "   Quant: Simulation ready")
            await log(
                "System",
                f"   Strategist: {len(strat_report.get('tactical_options', []))} recommendations",
            )

            response = self._build_response(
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
            logger.exception("Pipeline failed")
            await queue.put({"type": "error", "detail": str(e)})

        finally:
            await self._cleanup(orchestrator, scout, strategist)

    async def _execute_scout_with_queue(
        self, scout: ScoutAgent, config: ScoutDirectives, log_func
    ) -> IntelligencePayload:
        start = time.time()
        await log_func("Scout", "Starting...")
        try:
            result = await scout.execute(config)
            await log_func("Scout", f"Done ({time.time() - start:.2f}s)")
            return result
        except Exception as e:
            await log_func("Scout", f"Error: {e}")
            raise

    async def _execute_quant_with_queue(
        self, quant: QuantAgent, config: QuantDirectives, log_func
    ) -> QuantReport:
        start = time.time()
        await log_func("Quant", "Starting...")
        try:
            result = await quant.execute(config)
            await log_func("Quant", f"Done ({time.time() - start:.2f}s)")
            return result
        except Exception as e:
            await log_func("Quant", f"Error: {e}")
            raise

    async def _create_chat_plan(
        self,
        orchestrator: Orchestrator,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str,
        portfolio_context: list[str] | None,
    ) -> ExecutionPlan:
        """
        Create execution plan for chat scenario.
        """
        from datetime import datetime

        target_tickers = []

        # 1. Add FX ticker based on expense currency
        if expense_currency == "JPY":
            target_tickers.append("USDJPY=X")
        elif expense_currency == "USD":
            target_tickers.append("USDHKD=X")
        elif expense_currency == "CNY":
            target_tickers.append("USDCNY=X")
        elif expense_currency in ["EUR", "GBP", "AUD", "CAD", "SGD"]:
            target_tickers.append(f"USD{expense_currency}=X")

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
                    elif item_upper in ["JPY", "EUR", "GBP", "CNY", "SGD", "AUD", "CAD", "CHF"]:
                        fx_ticker = f"USD{item_upper}=X"
                        if fx_ticker not in target_tickers:
                            target_tickers.append(fx_ticker)
                    elif item_upper == "USD":
                        if "USDHKD=X" not in target_tickers:
                            target_tickers.append("USDHKD=X")

        # 3. Keyword-based tickers
        query_lower = scenario_query.lower()
        if "bitcoin" in query_lower or "btc" in query_lower:
            target_tickers.append("BTC-USD")
        if "ethereum" in query_lower or "eth" in query_lower:
            target_tickers.append("ETH-USD")
        if "gold" in query_lower:
            target_tickers.append("GC=F")
        if "oil" in query_lower:
            target_tickers.append("CL=F")
        if "sp500" in query_lower or "s&p" in query_lower:
            target_tickers.append("^GSPC")
        if "nasdaq" in query_lower:
            target_tickers.append("^IXIC")

        plan = ExecutionPlan(
            intent_summary=f"Chat: Spending simulation for {expense_currency} {proposed_expense}",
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
            reasoning=f"Chat scenario: User wants to simulate spending {expense_currency} {proposed_expense}.",
        )
        return plan

    async def _cleanup(
        self, orchestrator: Orchestrator, scout: ScoutAgent, strategist: StrategistAgent
    ):
        """Clean up agent resources."""
        cleanup_tasks = [orchestrator.close(), scout.close(), strategist.close()]
        await asyncio.gather(*cleanup_tasks, return_exceptions=True)

    def _build_response(
        self,
        scenario_query: str,
        proposed_expense: float,
        expense_currency: str,
        sim: dict[str, object],
        metrics: dict[str, object],
        strat_report: dict[str, object],
        scout_intel: IntelligencePayload | None,
        execution_logs: list[dict[str, str]] | None = None,
    ) -> dict[str, object]:
        """Build the final API response structure."""
        avg_income = (
            metrics.get("avg_monthly_income", 0)
            if isinstance(metrics, dict)
            else getattr(metrics, "avg_monthly_income", 0)
        )
        avg_expense = (
            metrics.get("avg_monthly_expense", 0)
            if isinstance(metrics, dict)
            else getattr(metrics, "avg_monthly_expense", 0)
        )
        avg_net = (
            metrics.get("avg_monthly_net_flow", 0)
            if isinstance(metrics, dict)
            else getattr(metrics, "avg_monthly_net_flow", 0)
        )

        if scout_intel is not None:
            scout_section = {
                "summary": scout_intel.summary,
                "signals": [s.model_dump() for s in scout_intel.signals],
                "market_data": {
                    k: v.model_dump() for k, v in scout_intel.market_data.items()
                },
            }
        else:
            scout_section = {
                "summary": "Scout data unavailable",
                "signals": [],
                "market_data": {},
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
